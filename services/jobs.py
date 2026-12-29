"""The rules for analysis jobs: which state may follow which, and who decides.

    queued -> running -> succeeded
                      -> failed           (retry by the user -> queued)
                      -> retry_scheduled  (temporary problem -> running)
    queued, running, retry_scheduled -> canceled
"""

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from errors import AppError
from models import JobRow, MatchRow
from repositories import jobs as repo
from repositories import uploads as uploads_repo
from schemas import JobCreate
from worker import dispatcher
from worker.stages import first_unfinished_group

logger = logging.getLogger("bas")

MAX_ATTEMPTS = 3
SILENT_AFTER = timedelta(minutes=5)
MESSAGE_LOST_AFTER = timedelta(hours=1)

ALLOWED = {
    "queued": {"running", "canceled", "failed"},
    "running": {"succeeded", "failed", "retry_scheduled", "canceled"},
    "retry_scheduled": {"running", "canceled", "failed"},
    "failed": {"queued"},
    "succeeded": set(),
    "canceled": set(),
}
MATCH_STATUS = {
    "queued": "processing",
    "succeeded": "analyzed",
    "failed": "failed",
    "canceled": "uploaded",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def transition(db: Session, job: JobRow, to: str) -> None:
    """The only place where a job changes state. The row must be locked."""
    if to not in ALLOWED[job.status]:
        raise ValueError(f"A job cannot go from {job.status} to {to}")
    job.status = to
    if to in MATCH_STATUS:
        db.get(MatchRow, job.match_id).status = MATCH_STATUS[to]
    if to in ("succeeded", "failed", "canceled"):
        job.finished_at = now()
        job.waiting_since = None
        job.run_token = uuid4()  # nobody may continue this job
    if to == "succeeded":
        job.progress = 100


def wait_in_queue(
    db: Session, job: JobRow, countdown: int = 0, *, again: bool = False
) -> tuple:
    """Prepares the message for the next worker. Send it only after the commit."""
    if not again:  # a repeated message must not cancel the first one
        job.run_token = uuid4()
    job.waiting_since = now()
    group = first_unfinished_group(set(repo.finished_stages(db, job.id)))
    return job.id, group, job.run_token, countdown


def _already_active() -> AppError:
    return AppError(
        409, "job_already_active", "This match is already being analyzed"
    )


def _send_or_fail(db: Session, job: JobRow, message: tuple) -> JobRow:
    try:
        dispatcher.send(*message)
    except Exception:
        logger.exception("The job queue did not accept a job")
        job = repo.lock(db, job.id)
        if job.status == "queued":
            transition(db, job, "failed")
            job.error_code = "QUEUE_UNAVAILABLE"
            job.error_detail = "The job queue is not running"
        db.commit()
        raise AppError(503, "queue_unavailable", "Try again in a few minutes")
    return job


def create(
    db: Session, match_id: UUID, owner_id: UUID, key: str, data: JobCreate
) -> JobRow:
    video = uploads_repo.find_video(db, data.video_id, owner_id)
    if video is None or video.match_id != match_id:
        raise AppError(404, "video_not_found", "This match has no such video")
    release = data.pipeline_release or config.PIPELINE_RELEASE
    if release != config.PIPELINE_RELEASE:
        raise AppError(422, "unknown_pipeline_release", "This release does not exist")

    wanted = {
        "video_id": data.video_id,
        "pipeline_release": release,
        "render_video": data.options.render_video,
    }
    earlier = repo.find_by_key(db, match_id, key)
    if earlier is None:
        job = JobRow(match_id=match_id, idempotency_key=key, status="queued", **wanted)
        try:
            db.add(job)
            db.flush()
            db.get(MatchRow, match_id).status = MATCH_STATUS["queued"]
            message = wait_in_queue(db, job)
            db.commit()
        except IntegrityError:
            # Another active job exists, or this same request arrived twice.
            db.rollback()
            earlier = repo.find_by_key(db, match_id, key)
            if earlier is None:
                raise _already_active()
        else:
            return _send_or_fail(db, job, message)
    if any(getattr(earlier, k) != v for k, v in wanted.items()):
        raise AppError(
            409,
            "idempotency_key_reused",
            "This Idempotency-Key was already used for a different request",
        )
    return earlier


def get(db: Session, job_id: UUID, owner_id: UUID, *, lock: bool = False) -> JobRow:
    job = repo.find_owned(db, job_id, owner_id, lock=lock)
    if job is None:
        raise AppError(404, "job_not_found", "Job not found")
    return job


def _stop(db: Session, job: JobRow) -> None:
    if job.status == "running" and job.waiting_since is None:
        job.cancel_requested = True  # the worker stops at its next step
    else:
        transition(db, job, "canceled")


def cancel(db: Session, job_id: UUID, owner_id: UUID) -> JobRow:
    job = get(db, job_id, owner_id, lock=True)
    if job.status not in repo.ACTIVE:
        raise AppError(409, "job_not_cancelable", f"This job is already {job.status}")
    _stop(db, job)
    db.commit()
    return job


def stop_active(db: Session, match_id: UUID) -> None:
    job = repo.lock_active(db, match_id)
    if job:
        _stop(db, job)


def retry(db: Session, job_id: UUID, owner_id: UUID) -> JobRow:
    """Continues a failed job after its last finished stage."""
    job = get(db, job_id, owner_id, lock=True)
    if job.status != "failed":
        raise AppError(409, "job_not_retryable", "Only a failed job can be retried")
    try:
        transition(db, job, "queued")
        job.attempts = 0
        job.error_code = job.error_detail = job.finished_at = None
        job.cancel_requested = False
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _already_active()
    message = wait_in_queue(db, job)
    db.commit()
    return _send_or_fail(db, job, message)


# ---------- used by the worker ----------


def problem(
    db: Session, job: JobRow, code: str, detail: str, *, temporary: bool
) -> tuple | None:
    """After an error: plan another try, or fail. Returns the message to send."""
    job.error_code, job.error_detail = code, detail
    if temporary and job.attempts < MAX_ATTEMPTS:
        transition(db, job, "retry_scheduled")
        return wait_in_queue(db, job, countdown=min(600, 30 * 2 ** (job.attempts - 1)))
    transition(db, job, "failed")
    return None


def rescue_stuck(db: Session) -> int:
    """Finds jobs whose worker died or whose message was lost. Runs every minute."""
    stuck = repo.stuck(db, now() - SILENT_AFTER, now() - MESSAGE_LOST_AFTER)
    messages = []
    for job in stuck:
        if job.cancel_requested:
            transition(db, job, "canceled")
        elif job.waiting_since is not None:
            messages.append(wait_in_queue(db, job, again=True))
        else:
            messages.append(
                problem(
                    db, job, "WORKER_LOST", "The worker stopped working", temporary=True
                )
            )
    db.commit()
    for message in filter(None, messages):
        dispatcher.send(*message)
    return len(stuck)
