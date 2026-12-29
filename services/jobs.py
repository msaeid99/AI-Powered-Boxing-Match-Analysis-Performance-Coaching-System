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
from models import ArtifactRow, JobRow, MatchRow
from repositories import jobs as repo
from repositories import uploads as uploads_repo
from schemas import JobCreate
from worker import dispatcher
from worker.stages import GROUPS, first_unfinished_group

logger = logging.getLogger("bas")

MAX_ATTEMPTS = 3
SILENT_AFTER = timedelta(minutes=5)
MESSAGE_LOST_AFTER = timedelta(hours=1)

ALLOWED: dict[str, set[str]] = {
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
        match = db.get_one(MatchRow, job.match_id)
        match.status = MATCH_STATUS[to]
        if to in ("failed", "canceled") and repo.latest_with_results(db, match.id):
            match.status = "analyzed"  # the earlier results are still there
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
    return AppError(409, "job_already_active", "This match is already being analyzed")


def _send_or_fail(db: Session, job: JobRow, message: tuple) -> JobRow:
    try:
        dispatcher.send(*message)
    except Exception:
        logger.exception("The job queue did not accept a job")
        job = repo.lock_job(db, job.id) or job
        if job.status == "queued":
            transition(db, job, "failed")
            job.error_code = "QUEUE_UNAVAILABLE"
            job.error_detail = "The job queue is not running"
        db.commit()
        raise AppError(503, "queue_unavailable", "Try again in a few minutes") from None
    return job


def create(
    db: Session, match_id: UUID, owner_id: UUID, key: str, data: JobCreate
) -> JobRow:
    video = uploads_repo.find_video(db, data.video_id, owner_id)
    if video is None or video.match_id != match_id:
        raise AppError(404, "video_not_found", "This match has no such video")
    repo.lock_match(db, match_id)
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
            db.get_one(MatchRow, match_id).status = MATCH_STATUS["queued"]
            message = wait_in_queue(db, job)
            db.commit()
        except IntegrityError:
            # Another active job exists, or this same request arrived twice.
            db.rollback()
            earlier = repo.find_by_key(db, match_id, key)
            if earlier is None:
                raise _already_active() from None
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


def _held_by_worker(job: JobRow) -> bool:
    return job.status == "running" and job.waiting_since is None


def cancel(db: Session, job_id: UUID, owner_id: UUID) -> JobRow:
    job = get(db, job_id, owner_id, lock=True)
    if job.status not in repo.ACTIVE:
        raise AppError(409, "job_not_cancelable", f"This job is already {job.status}")
    message = None
    if _held_by_worker(job):
        job.cancel_requested = True  # the worker stops at its next step
    else:
        message = finish(db, job, "canceled")
    db.commit()
    send_later(message)
    return job


def stop_active(db: Session, match_id: UUID) -> None:
    job = repo.lock_active(db, match_id)
    if job and _held_by_worker(job):
        job.cancel_requested = True
    elif job:
        transition(db, job, "canceled")


# ---------- repeating only the last stages ----------


def send_later(message: tuple | None) -> None:
    """If the queue is down, rescue_stuck sends the message again later."""
    if message:
        try:
            dispatcher.send(*message)
        except Exception:
            logger.exception("The job queue did not accept a job")


def _start_rerun(db: Session, source: JobRow) -> tuple[JobRow, tuple]:
    """A new job that already has the stages S0 to S9 and S14 of the source job."""
    job = JobRow(
        match_id=source.match_id,
        video_id=source.video_id,
        kind="post_rerun",
        source_job_id=source.id,
        idempotency_key=f"rerun-{uuid4()}",
        pipeline_release=source.pipeline_release,
        render_video=source.render_video,
        status="queued",
    )
    db.flush()  # the previous job must have ended before a new one may be active
    db.add(job)
    db.flush()
    for old in repo.artifacts(db, source.id):
        if old.stage not in GROUPS["post"]:
            db.add(
                ArtifactRow(
                    job_id=job.id,
                    stage=old.stage,
                    storage_key=old.storage_key,
                    sha256=old.sha256,
                    schema_version=old.schema_version,
                    duration_ms=old.duration_ms,
                )
            )
    db.flush()
    db.get_one(MatchRow, job.match_id).status = MATCH_STATUS["queued"]
    return job, wait_in_queue(db, job)


def inputs_changed(db: Session, match: MatchRow) -> tuple[UUID | None, tuple | None]:
    """Call this after editing rounds or referee events, with the match locked.

    Returns the job that will include the change, and the message to send after
    the commit."""
    match.inputs_version += 1
    active = repo.lock_active(db, match.id)
    if active:
        # It includes the change, or, if it already read the rounds, finish()
        # starts another job after it.
        return active.id, None
    source = repo.latest_with_results(db, match.id)
    if source is None:
        return None, None
    job, message = _start_rerun(db, source)
    return job.id, message


def finish(db: Session, job: JobRow, to: str) -> tuple | None:
    """Ends a job. If something was edited meanwhile, starts a rerun."""
    transition(db, job, to)
    if to != "succeeded" and job.kind == "post_rerun":
        return None  # do not repeat a rerun that fails or that the user stopped
    db.flush()
    match = db.get_one(MatchRow, job.match_id)
    source = repo.latest_with_results(db, match.id)
    if match.deleted_at or not source or source.inputs_version == match.inputs_version:
        return None
    return _start_rerun(db, source)[1]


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
        raise _already_active() from None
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
    return finish(db, job, "failed")


def rescue_stuck(db: Session) -> int:
    """Finds jobs whose worker died or whose message was lost. Runs every minute."""
    limits = now() - SILENT_AFTER, now() - MESSAGE_LOST_AFTER
    count = 0
    for job_id in repo.stuck(db, *limits):
        job = repo.lock_job(db, job_id)
        if job is None or job_id not in repo.stuck(db, *limits):
            db.rollback()  # it moved on while we were waiting for the lock
            continue
        count += 1
        if job.cancel_requested:
            message = finish(db, job, "canceled")
        elif job.waiting_since is not None:
            message = wait_in_queue(db, job, again=True)
        else:
            message = problem(
                db, job, "WORKER_LOST", "The worker stopped working", temporary=True
            )
        db.commit()
        send_later(message)
    return count
