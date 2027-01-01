from celery import Celery

from app.core.config import Settings, get_settings


def create_celery_app(settings: Settings) -> Celery:
    celery_app = Celery(
        settings.app_name,
        broker=settings.effective_celery_broker_url,
        backend=settings.effective_celery_result_backend,
        include=["app.workers.tasks"],
    )
    celery_app.conf.update(
        task_time_limit=settings.celery_task_time_limit_seconds,
        task_soft_time_limit=settings.celery_task_soft_time_limit_seconds,
        worker_concurrency=settings.celery_worker_concurrency,
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        result_expires=3600,
        # Postgres owns job status; the sweeper only re-enqueues work whose
        # task was lost or whose worker died, and the atomic claim makes
        # duplicate delivery harmless.
        beat_schedule={
            "sweep-stale-analyses": {
                "task": "analyses.sweep_stale",
                "schedule": 300.0,
            },
            "evaluate-monitoring-rules": {
                "task": "monitoring.evaluate_rules",
                "schedule": float(settings.monitoring_evaluation_interval_minutes * 60),
            },
        },
    )
    return celery_app


def _default_celery_app() -> Celery:
    try:
        return create_celery_app(get_settings())
    except Exception:
        # Importing this module (the API composition root does, for the
        # factory) must not require a full worker environment. The worker
        # CLI runs with real settings and builds the configured app; an
        # unconfigured app here only fails if something tries to use it.
        return Celery("heatscope", include=["app.workers.tasks"])


celery_app = _default_celery_app()
