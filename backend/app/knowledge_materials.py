"""Structured originals and local screenshot OCR."""

import csv
import re
import subprocess
from base64 import b64decode
from collections import defaultdict
from hashlib import sha256 as binary_sha256
from struct import unpack
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import select

from app import services
from app.core.errors import ValidationFailed
from app.core.ids import new_id
from app.flow_compile import canonical, sha256
from app.flow_contract import StrictModel
from app.knowledge_embeddings import EmbeddingUnavailable
from app.models import KnowledgeMaterial
from app.prd import scoped

MaterialKind = Literal["DB_SCHEMA", "SCREENSHOT", "DEFECTS"]
MATERIAL_KINDS = ("DB_SCHEMA", "SCREENSHOT", "DEFECTS")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
DefectId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Region = tuple[int, int, int, int]


class Column(StrictModel):
    name: Name
    type: Text
    description: Text | None = None


class Table(StrictModel):
    name: Name
    description: Text | None = None
    columns: list[Column] = Field(min_length=1, max_length=64)


class Schema(StrictModel):
    tables: list[Table] = Field(min_length=1, max_length=24)


class Defect(StrictModel):
    id: DefectId
    title: Text
    status: Text
    steps: list[Text] = Field(min_length=1, max_length=12)
    conclusion: Text


class Defects(StrictModel):
    defects: list[Defect] = Field(min_length=1, max_length=80)


class Note(StrictModel):
    text: Text
    # Accept a JSON array for this fixed-size region.
    region: Annotated[Region, Field(strict=False)]


class Screenshot(StrictModel):
    image_base64: str = Field(min_length=1, max_length=2_800_000)
    notes: list[Note] = Field(default_factory=list, max_length=30)


class Import(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: MaterialKind
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    payload: dict


def _decode_image(encoded):
    try:
        raw = b64decode(encoded, validate=True)
    except ValueError:
        raise ValidationFailed("截图需要有效的 PNG 文件") from None
    if (
        not 33 <= len(raw) <= 2_000_000
        or raw[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        or raw[-12:] != b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
    ):
        raise ValidationFailed("截图需要有效的 PNG 文件，大小须在 2 MB 内")
    width, height = unpack("!II", raw[16:24])
    if not (1 <= width <= 5000 and 1 <= height <= 5000 and width * height <= 8_000_000):
        raise ValidationFailed("截图尺寸超过索引上限")
    return raw, width, height


def _unique(items, label):
    if len(set(items)) != len(items):
        raise ValidationFailed(f"{label}重复")


def import_asset(session, project_id, body):
    services.lock_project(session, project_id)
    try:
        payload = (
            {"DB_SCHEMA": Schema, "DEFECTS": Defects, "SCREENSHOT": Screenshot}[body.kind]
            .model_validate(body.payload)
            .model_dump(mode="json", exclude_none=True)
        )
    except ValidationError as exc:
        fields = [
            {"field": ".".join(map(str, err["loc"])), "message": err["msg"]}
            for err in exc.errors(include_input=False)
        ]
        raise ValidationFailed("资料内容与所选类型不匹配", fields=fields) from None
    image = None
    image_digest = None
    if body.kind == "SCREENSHOT":
        image, width, height = _decode_image(payload.pop("image_base64"))
        payload.update(width=width, height=height)
        image_digest = binary_sha256(image).hexdigest()
        for note in payload["notes"]:
            x, y, w, h = note["region"]
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height:
                raise ValidationFailed("截图标注必须在图像尺寸内")
    elif body.kind == "DB_SCHEMA":
        _unique([table["name"] for table in payload["tables"]], "表名")
        for table in payload["tables"]:
            _unique([column["name"] for column in table["columns"]], f"{table['name']} 的字段名")
    else:
        _unique([item["id"] for item in payload["defects"]], "缺陷编号")
    digest = sha256(canonical([payload, image_digest]))
    latest = session.scalar(
        select(KnowledgeMaterial)
        .where(
            KnowledgeMaterial.project_id == project_id,
            KnowledgeMaterial.kind == body.kind,
            KnowledgeMaterial.source == body.source,
        )
        .order_by(KnowledgeMaterial.revision.desc())
        .limit(1)
    )
    if latest and latest.digest == digest:
        return latest
    asset = KnowledgeMaterial(
        id=new_id("kma"),
        project_id=project_id,
        kind=body.kind,
        source=body.source,
        revision=latest.revision + 1 if latest else 1,
        digest=digest,
        payload=payload,
        image=image,
    )
    session.add(asset)
    session.flush()
    return asset


def detail(session, project_id, material_id):
    return scoped(session.get(KnowledgeMaterial, material_id), project_id)


def _region_location(x, y, width, height):
    return f"region:{x},{y},{width},{height}"


def scan_lines(image, *, document=False):
    try:
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng+chi_sim", "--psm", "6" if document else "11", "tsv"],
            input=image,
            capture_output=True,
            timeout=22,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise EmbeddingUnavailable("本地截图 OCR 失败，可以重试") from exc
    lines = defaultdict(list)
    for word in csv.DictReader(
        proc.stdout.decode("utf-8", errors="replace").splitlines(), delimiter="\t"
    ):
        text = (word.get("text") or "").strip()
        if word["level"] == "5" and text and float(word["conf"]) >= (0 if document else 20):
            key = word["block_num"], word["par_num"], word["line_num"]
            x, y, w, h = (int(word[field]) for field in ("left", "top", "width", "height"))
            lines[key].append((x, y, x + w, y + h, text, float(word["conf"])))
    if document and len(lines) > 120:
        raise ValidationFailed("扫描页超过 120 行，请拆分")
    for items in list(lines.values())[:120]:
        x = min(word[0] for word in items)
        y = min(word[1] for word in items)
        width = max(word[2] for word in items) - x
        height = max(word[3] for word in items) - y
        yield {"location": _region_location(x, y, width, height),
               "text": " ".join(word[4] for word in items),
               "confidence": round(min(word[5] for word in items), 2)}


def _ocr(asset):
    for line in scan_lines(asset.image):
        yield line["location"], line["text"]


def spans(asset):
    if asset.kind == "DB_SCHEMA":
        for table in asset.payload["tables"]:
            name = table["name"]
            for column in table["columns"]:
                field = name + "." + column["name"]
                yield (
                    f"column:{field}",
                    f"{field} {column['type']} {column.get('description', '')} {table.get('description', '')}".strip(),
                )
    elif asset.kind == "DEFECTS":
        for item in asset.payload["defects"]:
            heading = f"{item['id']} {item['title']} · {item['status']}"
            location = f"defect:{item['id']}"
            yield location, f"{heading}\n结论：{item['conclusion']}"
            for number, step in enumerate(item["steps"], start=1):
                yield location, f"{heading}\n复现 {number}：{step}"
    else:
        yield from _ocr(asset)
        for note in asset.payload["notes"]:
            yield _region_location(*note["region"]), note["text"]


def explicit_term(term):
    return bool(re.fullmatch(r"[a-z0-9_]+[.-][a-z0-9_.-]+", term))
