"""Index approved project materials and retrieve versioned citations."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Float, Integer, cast, func, select

from app import knowledge_materials, services
from app.core.errors import Conflict, ValidationFailed
from app.core.ids import new_id
from app.db import utcnow
from app.knowledge_embeddings import EmbeddingUnavailable, KnowledgeVector, vectors
from app.models import (
    ApiOperation,
    ApiSpec,
    KnowledgeChunk,
    KnowledgeMaterial,
    KnowledgeSource,
    ProjectDocument,
)
from app.prd import scoped

Kind = Literal["DOCUMENT", "OPENAPI", "DB_SCHEMA", "SCREENSHOT", "DEFECTS"]
Visibility = Literal["LOCAL", "PUBLIC"]
ProjectId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]

_MODELS = {"DOCUMENT": ProjectDocument, "OPENAPI": ApiSpec,
           **dict.fromkeys(knowledge_materials.MATERIAL_KINDS, KnowledgeMaterial)}
_CHUNK_SIZE = 260
_STOP = set(
    "请问 如何 怎么 什么 能否 是否 还是 可以 有吗 能不能 有哪些 在哪 多少 是多少 支持 查询 接口".split()
)
_WORD = re.compile(r"[a-z0-9]+(?:[_./-][a-z0-9]+)*|[\u3400-\u9fff]+")
_CREDENTIAL = re.compile(
    r"""(?i)\b(?:password|passwd|authorization|token|api[_ -]?key|cookie|secret)["']?"""
    r"""\s*(?:[:=]|：)\s*\S+|(?:Bearer|Basic)\s+[A-Za-z0-9+/._-]{12,}"""
)


class IndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: ProjectId
    kind: Kind
    asset_id: ProjectId


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["PUBLISH", "WITHDRAW"]
    visibility: Visibility = "LOCAL"
    confirm_public: bool = False


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: ProjectId
    query: Question
    limit: int = Field(default=3, ge=1, le=5)


def _audit(session, item, action, *, actor, request_id):
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        project_id=item.project_id,
        action=f"knowledge.{action}",
        resource_type="knowledge_source",
        resource_ref=item.id,
        revision=item.revision,
        publication_status=item.publication_status,
        visibility=item.visibility,
        index_status=item.index_status,
    )


def source_out(item):
    return {
        name: getattr(item, name)
        for name in (
            "id",
            "project_id",
            "kind",
            "asset_id",
            "source",
            "revision",
            "digest",
            "index_status",
            "publication_status",
            "visibility",
            "chunk_count",
            "index_error",
            "indexed_at",
        )
    }


def list_assets(session, project_id, kind, page, page_size=50):
    services.get_project(session, project_id)
    model = _MODELS[kind]
    scope = [model.project_id == project_id]
    if model is KnowledgeMaterial:
        scope.append(model.kind == kind)
    indexed = KnowledgeSource
    rows = (
        session.execute(
            select(model.id, model.source, model.revision, indexed.id.label("knowledge_id"))
            .outerjoin(
                indexed,
                (indexed.project_id == model.project_id)
                & (indexed.asset_id == model.id)
                & (indexed.kind == kind),
            )
            .where(*scope)
            .order_by(model.created_at.desc(), model.id)
            .offset((page - 1) * page_size)
            .limit(page_size + 1)
        )
        .mappings()
        .all()
    )
    return {"items": [dict(row) for row in rows[:page_size]], "has_more": len(rows) > page_size}


def list_sources(session, project_id, *, page=1, page_size=30):
    services.get_project(session, project_id)
    rows = session.scalars(
        select(KnowledgeSource)
        .where(KnowledgeSource.project_id == project_id)
        .order_by(KnowledgeSource.created_at.desc(), KnowledgeSource.id)
        .offset((page - 1) * page_size)
        .limit(page_size + 1)
    ).all()
    return {
        "items": [source_out(row) for row in rows[:page_size]],
        "has_more": len(rows) > page_size,
    }


def _asset_group(item):
    return (
        KnowledgeSource.project_id == item.project_id,
        KnowledgeSource.kind == item.kind,
        KnowledgeSource.source == item.source,
    )


def enrolled_assets(session, project_id, kind):
    return set(
        session.scalars(
            select(KnowledgeSource.asset_id).where(
                KnowledgeSource.project_id == project_id,
                KnowledgeSource.kind == kind,
            )
        )
    )


def _document_spans(asset):
    lines = []
    start = end = None
    size = 0
    for segment in asset.segments:
        if asset.format == "png":
            for i in range(0, len(segment["text"]), _CHUNK_SIZE):
                yield segment["location"], segment["text"][i : i + _CHUNK_SIZE]
            continue
        text, location = segment["text"].strip(), segment["location"]
        for i in range(0, len(text), _CHUNK_SIZE):
            part = text[i : i + _CHUNK_SIZE]
            if lines and (size + len(part) > _CHUNK_SIZE or part.startswith(("需求：", "需求:"))):
                yield start if start == end else f"{start} — {end}", "\n".join(lines)
                lines, size = [], 0
                start = None
            start = start or location
            end = location
            lines.append(part)
            size += len(part) + 1
    if lines:
        yield start if start == end else f"{start} — {end}", "\n".join(lines)


def _openapi_spans(session, asset):
    operations = session.scalars(
        select(ApiOperation)
        .where(ApiOperation.project_id == asset.project_id, ApiOperation.api_spec_id == asset.id)
        .order_by(ApiOperation.path, ApiOperation.method)
    )
    for operation in operations:
        pointer = operation.path.replace("~", "~0").replace("/", "~1")
        location = f"/paths/{pointer}/{operation.method.lower()}"
        responses = []
        for code, response in operation.responses.items():
            description = response.get("description", "") if isinstance(response, dict) else ""
            responses.append(f"HTTP {code} {description}".strip())
        title = f"{operation.method.upper()} {operation.path} · {operation.operation_id}"
        content = "\n".join(filter(None, (operation.summary, *responses))) or title
        for i in range(0, len(content), _CHUNK_SIZE):
            yield location, f"{title}\n{content[i : i + _CHUNK_SIZE]}"


def _spans(session, item, asset):
    if item.kind == "DOCUMENT":
        yield from _document_spans(asset)
    elif item.kind == "OPENAPI":
        yield from _openapi_spans(session, asset)
    else:
        for location, content in knowledge_materials.spans(asset):
            yield location, content[:1200]


def _index(session, item, asset, *, actor, request_id):
    try:
        spans = list(_spans(session, item, asset))
        if not spans:
            raise EmbeddingUnavailable("资料没有可索引的正文或接口操作")
        embeddings = vectors([content for _, content in spans])
    except EmbeddingUnavailable as exc:
        item.index_status = "FAILED"
        item.index_error = str(exc)
    else:
        for ordinal, ((location, content), embedding) in enumerate(
            zip(spans, embeddings, strict=True)
        ):
            session.add(
                KnowledgeChunk(
                    id=new_id("kch"),
                    source_id=item.id,
                    ordinal=ordinal,
                    location=location,
                    content=content,
                    embedding=cast(embedding, KnowledgeVector()),
                )
            )
        item.index_status = "READY"
        item.chunk_count = len(spans)
        item.index_error = None
        item.indexed_at = utcnow()
    _audit(session, item, "index", actor=actor, request_id=request_id)
    session.commit()
    return source_out(item)


def index_asset(session, body, *, actor, request_id):
    services.lock_project(session, body.project_id)
    asset = scoped(session.get(_MODELS[body.kind], body.asset_id), body.project_id)
    if isinstance(asset, KnowledgeMaterial) and asset.kind != body.kind:
        raise ValidationFailed("资料类型与原件不符")
    item = session.scalar(
        select(KnowledgeSource).where(
            KnowledgeSource.project_id == body.project_id,
            KnowledgeSource.kind == body.kind,
            KnowledgeSource.asset_id == body.asset_id,
        )
    )
    if item is None:
        item = KnowledgeSource(
            id=new_id("knw"),
            project_id=body.project_id,
            kind=body.kind,
            asset_id=asset.id,
            source=asset.source,
            revision=asset.revision,
            digest=asset.sha256 if body.kind == "DOCUMENT" else asset.digest,
            index_status="PENDING",
            publication_status="DRAFT",
            visibility="LOCAL",
        )
        session.add(item)
        session.flush()
    if item.index_status == "READY":
        return source_out(item)
    return _index(session, item, asset, actor=actor, request_id=request_id)


def detail(session, project_id, source_id):
    item = scoped(session.get(KnowledgeSource, source_id), project_id)
    chunks = session.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.location, KnowledgeChunk.content)
        .where(KnowledgeChunk.source_id == item.id)
        .order_by(KnowledgeChunk.ordinal)
    ).mappings()
    return {**source_out(item), "chunks": [dict(chunk) for chunk in chunks]}


def review(session, project_id, source_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    item = scoped(session.get(KnowledgeSource, source_id), project_id)
    if body.action == "WITHDRAW":
        if item.publication_status == "WITHDRAWN":
            return source_out(item)
        item.publication_status = "WITHDRAWN"
        item.visibility = "LOCAL"
    else:
        if item.index_status != "READY" or item.publication_status in {"WITHDRAWN", "SUPERSEDED"}:
            raise Conflict("只有已索引的待审资料或当前发布版可以发布")
        if body.visibility == "PUBLIC" and not body.confirm_public:
            raise ValidationFailed("发布到 Harness 前必须确认该资料可公开")
        if body.visibility == "PUBLIC" and (
            _CREDENTIAL.search(item.source)
            or any(
                _CREDENTIAL.search(content)
                for content in session.scalars(
                    select(KnowledgeChunk.content).where(KnowledgeChunk.source_id == item.id)
                )
            )
        ):
            raise ValidationFailed("疑似明文凭证，资料仅可本地使用")
        versions = session.scalars(
            select(KnowledgeSource).where(
                *_asset_group(item),
                KnowledgeSource.publication_status.in_(("PUBLISHED", "SUPERSEDED", "WITHDRAWN")),
                KnowledgeSource.id != item.id,
            )
        ).all()
        if any(version.revision > item.revision for version in versions):
            raise Conflict("不能发布低于已处理版本的历史资料")
        for version in versions:
            if version.publication_status == "PUBLISHED":
                version.publication_status = "SUPERSEDED"
                version.visibility = "LOCAL"
        item.publication_status = "PUBLISHED"
        item.visibility = body.visibility
    _audit(session, item, body.action.lower(), actor=actor, request_id=request_id)
    session.commit()
    return source_out(item)


def _terms(query):
    terms = set()
    for word in _WORD.findall(query.lower()):
        if word.isascii():
            if len(word) >= 2:
                terms.add(word)
        else:
            terms.update(word[i : i + 2] for i in range(len(word) - 1))
    return sorted(terms - _STOP)


def search(session, body, *, cloud=False):
    services.get_project(session, body.project_id)
    filters = [
        KnowledgeSource.project_id == body.project_id,
        KnowledgeSource.index_status == "READY",
        KnowledgeSource.publication_status == "PUBLISHED",
    ]
    if cloud:
        filters.append(KnowledgeSource.visibility == "PUBLIC")
    empty = {"status": "NO_EVIDENCE", "message": "未找到依据", "items": []}
    terms = _terms(body.query)
    if not terms or not session.scalar(select(KnowledgeSource.id).where(*filters).limit(1)):
        return empty
    try:
        (embedding,) = vectors([body.query], query=True)
    except EmbeddingUnavailable as exc:
        raise Conflict(str(exc)) from exc
    distance = KnowledgeChunk.embedding.op("<=>", return_type=Float)(
        cast(embedding, KnowledgeVector())
    )
    lower = func.lower(KnowledgeChunk.content)
    matching = [cast(func.strpos(lower, term) > 0, Integer) for term in terms]
    hits = sum(matching)
    numeric = [term for term in terms if re.fullmatch(r"[1-5]\d{2}", term)]
    keywords = [func.strpos(lower, term) > 0 for term in numeric]
    explicit = [func.strpos(lower, term) > 0 for term in terms if term in numeric or "_" in term]
    relevant = (distance <= 0.24) | ((distance <= 0.50) & (hits >= 2))
    explicit.extend(
        (KnowledgeSource.kind.in_(knowledge_materials.MATERIAL_KINDS)
         & (func.strpos(lower, term) > 0))
        for term in terms if knowledge_materials.explicit_term(term)
    )
    for term_match in explicit:
        relevant |= term_match
    score = 1 - distance + 0.25 * hits / len(terms)
    candidates = session.execute(
        select(
            KnowledgeChunk.id,
            KnowledgeChunk.location,
            KnowledgeChunk.content,
            KnowledgeSource,
            score.label("score"),
        )
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(*filters, *keywords, relevant)
        .order_by(score.desc(), KnowledgeChunk.id)
        .limit(body.limit)
    ).all()
    items = [
        {
            "id": chunk_id,
            "knowledge_id": item.id,
            "asset_id": item.asset_id,
            "kind": item.kind,
            "source": item.source,
            "revision": item.revision,
            "location": location,
            "excerpt": content,
            "score": round(rank, 4),
        }
        for chunk_id, location, content, item, rank in candidates
    ]
    return {"status": "FOUND", "items": items} if items else empty
