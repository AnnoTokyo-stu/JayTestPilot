"""Discover trusted runners and keep Docker container ownership on the initiating node."""

import logging
from datetime import timedelta
from re import fullmatch

from celery.signals import heartbeat_sent
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.errors import AuthenticationRequired
from app.db import get_sessionmaker, utcnow
from app.models import AgentTask, ExecutionRun, RunnerNode
from app.security.access import enterprise_identity, token_digest
from app.task_types import FINALIZING, QUEUED, RUNNING

logger = logging.getLogger(__name__)
TTL = timedelta(seconds=20)


def node_id():
    settings = get_settings()
    name = settings.runner_node_id
    if name and (settings.access_mode != "enterprise" or not fullmatch(r"[A-Za-z0-9_-]{1,48}", name)):
        raise RuntimeError("Named runner nodes require enterprise mode and a valid ID")
    return name or None


def queue(name):
    return f"jtp-node-{name}"


@heartbeat_sent.connect
def heartbeat(**_kwargs):
    name = node_id()
    if name is None:
        return
    from resource import RUSAGE_SELF, getrusage

    digest = token_digest(get_settings().runner_token.get_secret_value())
    if digest is None:
        return
    try:
        with get_sessionmaker()() as session:
            identity = enterprise_identity(session, digest, "runner")
            projects = sorted(project for project, role in identity.project_roles.items() if role == "operator")
            stmt = insert(RunnerNode).values(
                id=name, actor_id=identity.account_id, project_ids=projects, last_seen=utcnow(), draining=False,
                resources={
                    "worker_process_peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss,
                    "performance_only": get_settings().runner_performance_only,
                    "performance_enabled": get_settings().perf_enabled,
                },
            )
            session.execute(stmt.on_conflict_do_update(index_elements=[RunnerNode.id], set_={
                "project_ids": stmt.excluded.project_ids, "last_seen": stmt.excluded.last_seen,
                "resources": stmt.excluded.resources,
            }, where=RunnerNode.actor_id == identity.account_id))
            session.commit()
    except (AuthenticationRequired, SQLAlchemyError):
        logger.warning("runner_heartbeat_unavailable", extra={"runner_node": name})


def live(node):
    return bool(node and node.last_seen > utcnow() - TTL)


def load_by_node(session):
    return dict((name, count) for name, count in session.execute(
        select(ExecutionRun.runner_node_id, func.count()).where(
            ExecutionRun.status.in_((RUNNING, FINALIZING)), ExecutionRun.runner_node_id.is_not(None),
        ).group_by(ExecutionRun.runner_node_id)
    ))


def project_nodes(session, project_id):
    rows = session.scalars(select(RunnerNode).where(RunnerNode.last_seen > utcnow() - TTL)).all()
    return [row for row in rows if project_id in row.project_ids]


def delivery_queue(task):
    if get_settings().access_mode != "enterprise":
        return None
    with get_sessionmaker()() as session:
        candidates = [node for node in project_nodes(session, task.project_id)
                      if not node.resources.get("performance_only")]
        run = session.scalar(select(ExecutionRun).where(ExecutionRun.task_id == task.id)
                             .order_by(ExecutionRun.attempt.desc()).limit(1))
        if run and run.runner_node_id and task.status != QUEUED:
            if any(node.id == run.runner_node_id for node in candidates):
                return queue(run.runner_node_id)
            if task.status not in {RUNNING, FINALIZING}:
                return None
        candidates = [node for node in candidates if not node.draining]
        if not candidates:
            return None
        load = load_by_node(session)
        return queue(min(candidates, key=lambda node: (load.get(node.id, 0), node.id)).id)


def can_start(session, task, name):
    node = session.get(RunnerNode, name)
    if (not live(node) or node.draining or node.resources.get("performance_only")
            or task.project_id not in node.project_ids):
        return False
    running = session.scalar(select(func.count()).select_from(AgentTask).where(
        AgentTask.project_id == task.project_id, AgentTask.status.in_((RUNNING, FINALIZING)),
    ))
    return running < max(1, get_settings().runner_project_limit)
