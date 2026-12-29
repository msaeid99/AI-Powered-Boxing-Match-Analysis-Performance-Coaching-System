"""What the worker does when a message arrives."""

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.exc import OperationalError

import db
import storage
from models import ArtifactRow, JobRow, VideoRow
from repositories import jobs as repo
from services import jobs, uploads
from worker import dispatcher, stages
from worker.celery_app import app

logger = logging.getLogger("bas.worker")
HEARTBEAT_SECONDS = 30


class JobCanceled(Exception):
    pass


class JobTaken(Exception):
    """Another worker has this job now. Stop without touching it."""


def _mine(session, job_id: UUID, token: UUID) -> JobRow:
    job = repo.lock(session, job_id)
    if job is None or job.run_token != token:
        raise JobTaken
    return job


@dataclass
class Context:
    """What a stage can see and do."""

    job_id: UUID
    match_id: UUID
    video_key: str
    token: UUID
    render_video: bool
    finished: dict[str, str]  # stage -> where its output is
    stage: str = ""
    _shown: int = field(default=-1)

    def report(self, part: float) -> None:
        """Saves the progress, and stops the work if the user canceled."""
        with db.SessionLocal() as session:
            job = _mine(session, self.job_id, self.token)
            if job.cancel_requested:
                raise JobCanceled
            job.stage = self.stage
            shown = stages.percent(set(self.finished), self.stage, part)
            job.progress = max(job.progress, shown)
            job.heartbeat_at = jobs.now()
            session.commit()

    def output_of(self, stage: str) -> dict:
        """The saved result of an earlier stage."""
        return json.loads(storage.read(self.finished[stage]))


class Heartbeat(threading.Thread):
    """Keeps saying "I am alive" while a long stage runs."""

    def __init__(self, job_id: UUID, token: UUID):
        super().__init__(daemon=True)
        self.job_id, self.token, self.stopped = job_id, token, threading.Event()

    def run(self):
        while not self.stopped.wait(HEARTBEAT_SECONDS):
            try:
                with db.SessionLocal() as session:
                    _mine(session, self.job_id, self.token).heartbeat_at = jobs.now()
                    session.commit()
            except JobTaken:
                return
            except Exception:
                logger.warning("Heartbeat failed, will try again")

    def __enter__(self):
        self.start()

    def __exit__(self, *_):
        self.stopped.set()


def _take(job_id: UUID, token: UUID) -> Context | None:
    """Makes this worker the owner of the job, or returns None."""
    with db.SessionLocal() as session:
        job = repo.lock(session, job_id)
        if job is None or job.run_token != token or job.status not in repo.ACTIVE:
            logger.info("Job %s: old or repeated message, ignored", job_id)
            return None
        if job.cancel_requested:
            jobs.transition(session, job, "canceled")
            session.commit()
            return None
        if job.status != "running":
            jobs.transition(session, job, "running")
            job.attempts += 1
            job.started_at = job.started_at or jobs.now()
            job.error_code = job.error_detail = None
        job.run_token = uuid4()
        job.waiting_since = None
        job.heartbeat_at = jobs.now()
        context = Context(
            job_id=job.id,
            match_id=job.match_id,
            video_key=session.get(VideoRow, job.video_id).storage_key,
            token=job.run_token,
            render_video=job.render_video,
            finished=repo.finished_stages(session, job.id),
        )
        session.commit()
        return context


def _run_stage(ctx: Context, stage: str) -> None:
    ctx.stage = stage
    ctx.report(0)
    started = time.monotonic()
    if stage == "S14" and not ctx.render_video:
        result = {"skipped": True}
    else:
        result = stages.STAGES[stage](ctx)
    document = {
        "schema_version": "1.0.0",
        "job_id": str(ctx.job_id),
        "match_id": str(ctx.match_id),
        "stage": stage,
        **result,
    }
    data = json.dumps(document, ensure_ascii=False).encode()
    path = f"matches/{ctx.match_id}/jobs/{ctx.job_id}/{stage}/result.json"
    storage.write(path, data, "application/json")
    with db.SessionLocal() as session:
        job = _mine(session, ctx.job_id, ctx.token)
        session.add(
            ArtifactRow(
                job_id=ctx.job_id,
                stage=stage,
                storage_key=path,
                sha256=hashlib.sha256(data).hexdigest(),
                schema_version=document["schema_version"],
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        )
        ctx.finished[stage] = path
        job.progress = max(job.progress, stages.percent(set(ctx.finished)))
        session.commit()


def _end(ctx: Context, change) -> None:
    """Applies the last change of this run, then sends the next message, if any."""
    with db.SessionLocal() as session:
        try:
            job = _mine(session, ctx.job_id, ctx.token)
        except JobTaken:
            return
        message = change(session, job)
        session.commit()
    if message:
        dispatcher.send(*message)


def _next_step(session, job: JobRow):
    if job.cancel_requested:
        return jobs.transition(session, job, "canceled")
    if len(repo.finished_stages(session, job.id)) == len(stages.STAGES):
        return jobs.transition(session, job, "succeeded")
    return jobs.wait_in_queue(session, job)


@app.task(name="run_group")
def run_group(job_id: str, group: str, token: str) -> None:
    ctx = _take(UUID(job_id), UUID(token))
    if ctx is None:
        return

    def fail(code: str, detail: str, temporary: bool) -> None:
        logger.warning("Job %s: %s at %s", job_id, code, ctx.stage)
        _end(
            ctx, lambda s, job: jobs.problem(s, job, code, detail, temporary=temporary)
        )

    with Heartbeat(ctx.job_id, ctx.token):
        try:
            for stage in stages.GROUPS[group]:
                if stage not in ctx.finished:
                    _run_stage(ctx, stage)
            _end(ctx, _next_step)
        except JobTaken:
            logger.info("Job %s was given to another worker", job_id)
        except JobCanceled:
            _end(ctx, lambda s, job: jobs.transition(s, job, "canceled"))
        except stages.StageError as exc:
            fail(exc.code, exc.detail, exc.temporary)
        except SoftTimeLimitExceeded:
            fail("TIMEOUT", "The analysis took too long", True)
        except (BotoCoreError, ClientError, OperationalError):
            logger.exception("Job %s: storage or database problem", job_id)
            fail("SERVICE_UNAVAILABLE", "Storage or database was not reachable", True)
        except Exception:
            # The full error goes to the log. The user sees no internal details.
            logger.exception("Job %s: unexpected error", job_id)
            fail("INTERNAL_ERROR", "Something went wrong in the analysis", False)


@app.task(name="rescue_stuck_jobs")
def rescue_stuck_jobs() -> None:
    with db.SessionLocal() as session:
        count = jobs.rescue_stuck(session)
    if count:
        logger.warning("Rescued %s stuck jobs", count)


@app.task(name="cancel_old_uploads")
def cancel_old_uploads() -> None:
    with db.SessionLocal() as session:
        uploads.cancel_expired(session)
