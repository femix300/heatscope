from app.core.config import Settings
from app.workers.celery_app import create_celery_app


def test_celery_app_is_configured_from_settings(settings: Settings) -> None:
    celery_app = create_celery_app(settings)
    assert celery_app.conf.broker_url == settings.redis_url
    assert celery_app.conf.task_time_limit == settings.celery_task_time_limit_seconds
    assert celery_app.conf.task_soft_time_limit == (settings.celery_task_soft_time_limit_seconds)
    assert celery_app.conf.worker_concurrency == settings.celery_worker_concurrency
    assert celery_app.conf.timezone == "UTC"


def test_beat_schedules_monitoring_evaluation(settings: Settings) -> None:
    celery_app = create_celery_app(settings)
    entry = celery_app.conf.beat_schedule["evaluate-monitoring-rules"]
    assert entry["task"] == "monitoring.evaluate_rules"
    assert entry["schedule"] == settings.monitoring_evaluation_interval_minutes * 60
