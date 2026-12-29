"""Celery settings. Valkey carries the messages; job states live in the database."""

from celery import Celery

import config

LIMIT = 4 * 60 * 60  # seconds, until the real stages are measured

app = Celery("bas", broker=config.VALKEY_URL, include=["worker.tasks"])
app.conf.update(
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_default_queue="cpu",
    # A message is removed only after its work is done.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Longer than the longest task, or Valkey would give the message out twice.
    broker_transport_options={
        "visibility_timeout": 21600,
        "socket_connect_timeout": 3,
        "socket_timeout": 10,
    },
    broker_connection_retry_on_startup=True,
    task_publish_retry_policy={"max_retries": 1, "interval_start": 0},
    # Linux only; Windows cannot stop a task from outside.
    task_soft_time_limit=LIMIT,
    task_time_limit=LIMIT + 300,
    beat_schedule={
        "rescue-stuck-jobs": {"task": "rescue_stuck_jobs", "schedule": 60},
        "cancel-old-uploads": {"task": "cancel_old_uploads", "schedule": 86_400},
    },
)
