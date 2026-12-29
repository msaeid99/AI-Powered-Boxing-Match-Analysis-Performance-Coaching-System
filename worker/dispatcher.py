"""Puts a job in the queue."""

from uuid import UUID

from worker.celery_app import app

QUEUES = {"ingest": "cpu", "analyze": "gpu", "post": "cpu"}


def send(job_id: UUID, group: str, token: UUID, countdown: int = 0) -> None:
    app.send_task(
        "run_group",
        args=[str(job_id), group, str(token)],
        queue=QUEUES[group],
        countdown=countdown or None,
    )
