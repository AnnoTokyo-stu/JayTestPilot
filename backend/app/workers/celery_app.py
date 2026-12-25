"""Celery 应用。Redis 负责投递，PostgreSQL 保存业务权威状态。"""

from celery import Celery

from app.core.config import get_settings
from app.workers.nodes import node_id, queue

settings = get_settings()

# 不配置 result backend：业务权威状态在 PostgreSQL，结果不从 Redis 读。
celery_app = Celery("JayTestPilot", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="JayTestPilot",
    timezone="UTC",
    enable_utc=True,
    # 投递不可用时快速失败，由调用方记录待重投，不阻塞请求。
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=None,
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2},
    beat_schedule={"reconcile-local-executions": {
        "task": "JayTestPilot.reconcile_execution", "schedule": 5.0,
        "options": {"queue": queue(name)} if (name := node_id()) else {},
    }},
)
celery_app.autodiscover_tasks(["app.workers"])
