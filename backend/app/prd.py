"""Local document import, source-anchored drafts and human case review."""

import base64
import hashlib
import json
import re
from io import BytesIO
from typing import Annotated, Literal
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import services
from app.core.errors import Conflict, DomainError, NotFound, ProjectScopeMismatch, ValidationFailed
from app.core.ids import new_id
from app.models import DocumentRequirement, ProjectDocument, TestCaseVersion
from app.schemas import AssetText

MAX_FILE = 512 * 1024
Scenario = Literal["CART", "LOGIN_REJECTED", "HTTP_READ"]
TextValue = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000, pattern=r"^[^\x00]+$"),
]
LABELS = re.compile(r"^(需求|规则|测试点|场景|步骤|预期|数据|角色|前置|状态|约束|待确认)\s*[:：]\s*(.*)$")


class DocumentImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    source: AssetText
    format: Literal["md", "txt", "pdf", "docx", "png"]
    content: str = Field(min_length=1, max_length=MAX_FILE * 2)


class CaseEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: TextValue
    scenario: Scenario
    expected: TextValue
    steps: list[TextValue] = Field(min_length=1, max_length=20)
    data: dict = Field(default_factory=dict, max_length=8)


class CaseReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    confirmation: TextValue | None = None


class RequirementReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation: TextValue | None = None


class CartData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: AssetText
    product: AssetText
    quantity: int = Field(ge=1, le=20, strict=True)


class LoginData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: AssetText


def scoped(asset, project_id):
    if asset is None:
        raise NotFound("test asset not found")
    if asset.project_id != project_id:
        raise ProjectScopeMismatch("test asset does not belong to project", project_id=project_id)
    return asset


def _pdf_lines(raw):
    reader = PdfReader(BytesIO(raw), strict=True)
    if reader.is_encrypted or len(reader.pages) > 40:
        raise ValidationFailed("only unencrypted text PDFs up to 40 pages are supported")
    for page_no, page in enumerate(reader.pages, 1):
        for line_no, line in enumerate((page.extract_text() or "").splitlines(), 1):
            yield f"page:{page_no}:line:{line_no}", line


def _docx_lines(raw):
    with ZipFile(BytesIO(raw)) as document:
        item = document.getinfo("word/document.xml")
        if item.file_size > MAX_FILE * 2 or item.flag_bits & 1:
            raise ValidationFailed("DOCX body exceeds the text limit or is encrypted")
        xml_text = document.read(item).decode("utf-8-sig")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", xml_text, re.I):
        raise ValidationFailed("DOCX declarations are not supported")
    root = ElementTree.fromstring(xml_text)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for index, paragraph in enumerate(root.iter(f"{namespace}p"), 1):
        yield (
            f"paragraph:{index}",
            "".join(node.text or "" for node in paragraph.iter(f"{namespace}t")),
        )


def parse_document(form: DocumentImport) -> tuple[bytes, list[dict]]:
    try:
        raw = (
            form.content.encode("utf-8")
            if form.format in {"md", "txt"}
            else base64.b64decode(form.content, validate=True)
        )
        if len(raw) > MAX_FILE:
            raise ValidationFailed("document exceeds the 512 KiB import limit")
        if form.format == "png":
            from app.knowledge_embeddings import EmbeddingUnavailable
            from app.knowledge_materials import _decode_image, scan_lines

            _decode_image(form.content)
            try:
                scanned = list(scan_lines(raw, document=True))
            except EmbeddingUnavailable as exc:
                raise Conflict("本地 OCR 不可用，请核对扫描文件后重试") from exc
            if not scanned or sum(len(s["text"]) for s in scanned) > 80_000:
                raise ValidationFailed("扫描页无识别内容或文本超过上限")
            return raw, scanned
        if form.format == "pdf":
            lines = _pdf_lines(raw)
        elif form.format == "docx":
            lines = _docx_lines(raw)
        else:
            lines = (
                (f"line:{index}", line) for index, line in enumerate(form.content.splitlines(), 1)
            )
        segments = []
        remaining = 80_000
        for location, text in lines:
            text = text.strip()
            if text:
                remaining -= len(text)
                if remaining < 0 or "\x00" in text:
                    raise ValidationFailed(
                        "document exceeds the text limit or contains invalid characters"
                    )
                segments.append({"location": location, "text": text})
        if not segments:
            raise ValidationFailed("document has no extractable text")
        return raw, segments
    except (
        ValueError,
        PdfReadError,
        BadZipFile,
        KeyError,
        ElementTree.ParseError,
        RecursionError,
    ) as exc:
        raise ValidationFailed("document cannot be decoded or parsed") from exc


def _draft_groups(segments):
    groups = []
    for line in segments:
        cleaned = line["text"].lstrip("#*- ")
        aliases = {"Requirement": "需求", "Rule": "规则", "Query": "场景", "Step": "步骤", "Expected": "预期"}
        key, sep, value = cleaned.partition(":")
        if sep and key.strip() in aliases:
            marker = "[HTTP_READ] " if key.strip() == "Query" else ""
            cleaned = aliases[key.strip()] + ":" + marker + value.strip()
        label = LABELS.fullmatch(cleaned)
        if not label or not label[2]:
            continue
        if label[1] == "需求":
            groups.append((label[2], line["location"], []))
        elif groups:
            groups[-1][2].append((label[1], label[2], line["location"]))
    return groups or [(segments[0]["text"], segments[0]["location"], [])]


def _case_drafts(fields, text, location):
    drafts = []
    for label, value, source in fields:
        if label == "场景":
            marker = re.fullmatch(r"\[(CART|LOGIN_REJECTED|HTTP_READ)\]\s*(.+)", value)
            drafts.append(
                {
                    "title": marker[2] if marker else value,
                    "scenario": marker[1] if marker else None,
                    "source_location": source,
                    "steps": [],
                    "expected": None,
                    "data": {},
                }
            )
        elif drafts and label in {"步骤", "预期", "数据"}:
            draft = drafts[-1]
            if label == "步骤":
                draft["steps"].append(value)
            elif label == "预期":
                draft["expected"] = value
            else:
                try:
                    parsed = json.loads(value)
                    json.dumps(parsed, allow_nan=False)
                    if isinstance(parsed, dict):
                        draft["data"] = parsed
                except ValueError:
                    pass
    return drafts or [
        {
            "title": text,
            "source_location": location,
            "steps": [],
            "expected": None,
            "data": {},
            "scenario": None,
        }
    ]


def import_document(session: Session, form: DocumentImport, *, actor, request_id):
    services.get_project(session, form.project_id)
    raw, segments = parse_document(form)
    digest = hashlib.sha256(raw).hexdigest()
    services.lock_project(session, form.project_id)
    group = (ProjectDocument.project_id == form.project_id, ProjectDocument.source == form.source)
    previous = session.scalar(
        select(ProjectDocument).where(
            *group, ProjectDocument.sha256 == digest, ProjectDocument.format == form.format
        )
    )
    if previous is not None:
        return previous, False
    rev = (session.scalar(select(func.max(ProjectDocument.revision)).where(*group)) or 0) + 1
    doc = ProjectDocument(
        id=new_id("doc"),
        project_id=form.project_id,
        source=form.source,
        format=form.format,
        revision=rev,
        sha256=digest,
        original=raw,
        segments=segments,
    )
    session.add(doc)
    session.flush()
    for text, location, fields in _draft_groups(segments):
        drafts = _case_drafts(fields, text, location)
        unresolved = [value for label, value, _ in fields if label == "待确认"]
        if form.format == "png":
            low = sum(s["confidence"] < 85 for s in segments)
            unresolved.append(f"扫描页含 {low} 行低置信度文本，请核对原图、步骤与断言")
        if not any(label == "规则" and value for label, value, _ in fields):
            unresolved.append("业务规则尚待人工确认")
        if any(not d["expected"] or not d["steps"] or not d["scenario"] for d in drafts):
            unresolved.append("测试步骤、预期结果或场景尚待确认")
        req = DocumentRequirement(
            id=new_id("req"),
            project_id=doc.project_id,
            document_id=doc.id,
            source_location=location,
            text=text,
            unresolved=unresolved,
            review_status="NEEDS_CONFIRMATION" if unresolved else "DRAFT",
            rules=[
                {"kind": label, "text": value, "location": loc}
                for label, value, loc in fields
                if label in {"规则", "角色", "前置", "状态", "约束", "测试点"}
            ],
        )
        session.add(req)
        session.flush()
        session.add_all(
            TestCaseVersion(
                id=new_id("casev"),
                case_id=new_id("case"),
                project_id=doc.project_id,
                requirement_id=req.id,
                revision=1,
                review_status="DRAFT",
                **draft,
            )
            for draft in drafts
        )
    _audit(session, actor, request_id, doc.project_id, "document.import", doc.id, revision=rev)
    session.commit()
    return doc, True


def _audit(session, actor, request_id, project_id, action, asset_id, **details):
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        project_id=project_id,
        action=action,
        resource_type="test_asset",
        resource_ref=asset_id,
        **details,
    )


def document_out(session: Session, doc) -> dict:
    requirements = session.scalars(
        select(DocumentRequirement)
        .where(DocumentRequirement.document_id == doc.id)
        .order_by(DocumentRequirement.created_at, DocumentRequirement.id)
    )
    return {
        "id": doc.id,
        "source": doc.source,
        "format": doc.format,
        "project_id": doc.project_id,
        "revision": doc.revision,
        "sha256": doc.sha256,
        "segments": doc.segments,
        "requirements": [
            {
                "id": req.id,
                "text": req.text,
                "source_location": req.source_location,
                "unresolved": req.unresolved,
                "rules": [item for item in req.rules if item["kind"] != "测试点"],
                "test_points": [item for item in req.rules if item["kind"] == "测试点"],
                "review_status": req.review_status,
                "cases": [
                    case_out(c)
                    for c in session.scalars(
                        select(TestCaseVersion)
                        .where(TestCaseVersion.requirement_id == req.id)
                        .order_by(TestCaseVersion.case_id, TestCaseVersion.revision)
                    )
                ],
            }
            for req in requirements
        ],
    }


def case_out(case) -> dict:
    return {
        k: getattr(case, k)
        for k in (
            "id",
            "case_id",
            "project_id",
            "requirement_id",
            "revision",
            "title",
            "source_location",
            "scenario",
            "steps",
            "expected",
            "data",
            "review_status",
            "reviewed_by",
        )
    }


def current_case(session: Session, project_id: str, version_id: str):
    case = scoped(session.get(TestCaseVersion, version_id), project_id)
    current = session.scalar(
        select(func.max(TestCaseVersion.revision)).where(TestCaseVersion.case_id == case.case_id)
    )
    if case.revision != current:
        raise Conflict("test case version has been superseded")
    return case


def edit_case(session: Session, project_id, version_id, body: CaseEdit, *, actor, request_id):
    services.lock_project(session, project_id)
    case = current_case(session, project_id, version_id)
    version = TestCaseVersion(
        id=new_id("casev"),
        case_id=case.case_id,
        project_id=project_id,
        requirement_id=case.requirement_id,
        revision=case.revision + 1,
        source_location=case.source_location,
        review_status="DRAFT",
        **body.model_dump(),
    )
    session.add(version)
    _audit(
        session,
        actor,
        request_id,
        project_id,
        "test_case.revise",
        version.id,
        revision=version.revision,
    )
    session.commit()
    return version


def scenario_data(case) -> dict:
    if not case.scenario or not case.expected or not case.steps:
        raise ValidationFailed("case requires explicit scenario, steps and expected result")
    if case.scenario == "HTTP_READ":
        return read_query(case)
    model = CartData if case.scenario == "CART" else LoginData
    try:
        return model.model_validate(case.data).model_dump()
    except ValueError as exc:
        raise ValidationFailed("case requires valid synthetic scenario data") from exc


def review_case(session: Session, project_id, version_id, body: CaseReview, *, actor, request_id):
    services.lock_project(session, project_id)
    case = _apply_review(session, project_id, version_id, body, actor=actor, request_id=request_id)
    session.commit()
    return case


def _apply_review(session, project_id, version_id, body, *, actor, request_id):
    case = current_case(session, project_id, version_id)
    if case.review_status == body.decision:
        return case
    if case.review_status != "DRAFT":
        raise Conflict("case version already reviewed")
    if body.decision == "APPROVED":
        scenario_data(case)
        requirement = session.get(DocumentRequirement, case.requirement_id)
        if requirement.unresolved and not body.confirmation:
            raise ValidationFailed("record human confirmation of the unresolved source items")
        requirement.review_status = "REVIEWED"
    case.review_status, case.reviewed_by = body.decision, actor
    _audit(
        session,
        actor,
        request_id,
        project_id,
        "test_case.review",
        case.id,
        decision=body.decision,
        confirmation=body.confirmation,
    )
    return case


class ReviewItem(CaseReview):
    version_id: AssetText


class BatchReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReviewItem] = Field(min_length=1, max_length=50)


def review_batch(session, project_id, body, *, actor, request_id):
    if len({item.version_id for item in body.items}) != len(body.items):
        raise ValidationFailed("同一批次不能重复审核同一版本")
    services.lock_project(session, project_id)
    batch_id = new_id("batch")
    results = []
    for item in body.items:
        result = {"version_id": item.version_id, "decision": item.decision}
        try:
            case = _apply_review(session, project_id, item.version_id, item, actor=actor, request_id=request_id)
            result.update(ok=True, revision=case.revision, status=case.review_status)
        except DomainError as exc:
            result.update(ok=False, code=exc.code, message=exc.message)
        results.append(result)
    _audit(session, actor, request_id, project_id, "test_case.batch_review", batch_id,
           results=[{k: v for k, v in r.items() if k != "message"} for r in results])
    session.commit()
    return {"batch_id": batch_id, "results": results}


def read_query(case):
    if len(case.steps) != 1 or case.data:
        raise ValidationFailed("查询草稿需要一个 GET 步骤，且不接受额外数据")
    path = re.fullmatch(r"GET (/[-a-zA-Z0-9_]+(?:/[-a-zA-Z0-9_]+)*)", case.steps[0])
    check = re.fullmatch(r"([a-zA-Z][a-zA-Z0-9_]{0,63})\s*=\s*([a-zA-Z0-9_.-]{1,80})", case.expected or "")
    if not path or not check:
        raise ValidationFailed("请明确填写 GET 相对路径及 字段=预期字符串")
    return {"path": path[1], "field": check[1], "value": check[2]}


def collection_draft(session, project_id, version_id):
    case = current_case(session, project_id, version_id)
    if case.review_status != "APPROVED" or case.scenario != "HTTP_READ":
        raise ValidationFailed("仅已批准的只读查询用例可生成集合草稿")
    query = read_query(case)
    req = session.get(DocumentRequirement, case.requirement_id)
    doc = scoped(session.get(ProjectDocument, req.document_id), project_id)
    assertion = ("pm.test('value', () => pm.expect(pm.response.json()."
                 + query["field"] + ").to.eql(pm.iterationData.get('expected')));")
    source = {
        "info": {"name": case.id, "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "item": [{"name": case.id, "request": {"method": "GET", "url": "{{base}}" + query["path"]},
                  "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": [assertion]}}]}],
    }
    return {"document_id": doc.id, "document_sha256": doc.sha256, "document_revision": doc.revision,
            "requirement_id": req.id, "source_location": case.source_location, "version_id": case.id,
            "revision": case.revision, "expected": case.expected, "kind": "postman",
            "source": json.dumps(source), "csv": "expected\n" + query["value"] + "\n"}


def review_requirement(session: Session, project_id, requirement_id, body: RequirementReview, *, actor, request_id):
    services.lock_project(session, project_id)
    req = scoped(session.get(DocumentRequirement, requirement_id), project_id)
    if req.review_status != "REVIEWED":
        if req.unresolved and not body.confirmation:
            raise ValidationFailed("record human confirmation of the unresolved source items")
        req.review_status = "REVIEWED"
        _audit(session, actor, request_id, project_id, "requirement.review", req.id,
               confirmation=body.confirmation)
        session.commit()
    return {"id": req.id, "document_id": req.document_id, "review_status": req.review_status}
