"""Project-scoped metadata only. Never load scripts, credentials or evidence bodies."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import models as m
from app import services

# Each type gets its own quota so frequent runs cannot hide historical snapshots.
CATALOG = (
    ("预检", m.PreflightRun, m.PreflightRun.status, m.PreflightRun.flow_id),
    ("任务", m.AgentTask, m.AgentTask.task_type, m.AgentTask.preflight_id),
    ("运行", m.ExecutionRun, m.ExecutionRun.status, m.ExecutionRun.task_id),
    ("环境快照", m.EnvironmentSnapshot, m.EnvironmentSnapshot.environment_id, None),
    ("页面资产", m.WebArtifact, m.WebArtifact.kind, m.WebArtifact.environment_snapshot_id),
    ("接口", m.ApiSpec, m.ApiSpec.title, None),
    ("流程", m.ApiBusinessFlow, m.ApiBusinessFlow.name, None),
    ("文档", m.ProjectDocument, m.ProjectDocument.source, None),
    ("用例", m.TestCaseVersion, m.TestCaseVersion.title, None),
    ("套件", m.TestSuite, m.TestSuite.name, None),
    ("计划", m.TestPlan, m.TestPlan.name, None),
    ("技能", m.SkillVersion, m.SkillVersion.title, None),
    ("知识源", m.KnowledgeSource, m.KnowledgeSource.kind, None),
    ("共享数据", m.SharedFixture, m.SharedFixture.name, None),
    ("兼容资产", m.CompatibilityAsset, m.CompatibilityAsset.kind, None),
)


def search(session: Session, project_id: str, keyword: str) -> list[dict]:
    services.get_project(session, project_id)
    results = []
    for kind, model, label, parent in CATALOG:
        fields = [model.id, label]
        if parent is not None:
            fields.append(parent)
        stmt = select(*fields, model.created_at).where(model.project_id == project_id)
        if keyword:
            matches = [c.icontains(keyword, autoescape=True) for c in fields]
            if model in (m.PreflightRun, m.AgentTask):
                matches.append(model.environment_snapshot_id == keyword)
            stmt = stmt.where(or_(*matches))
        stmt = stmt.order_by(model.created_at.desc(), model.id).limit(10)
        for row in session.execute(stmt):
            results.append(
                {
                    "kind": kind,
                    "id": row[0],
                    "label": row[1],
                    "parent": row[2] if parent is not None else None,
                    "created_at": row[-1],
                }
            )
    return results
