"""Durable background jobs on PostgreSQL (no Redis needed).

* A job row is created in the same transaction as its run; a worker claims it with
  ``SELECT ... FOR UPDATE SKIP LOCKED``, so several worker threads/processes never take the same job and a
  restart loses nothing.
* A heartbeat thread refreshes ``heartbeat_at``. A job whose heartbeat stops (worker crash, deploy, OOM) is
  queued again after JOB_STALE_MINUTES, up to JOB_MAX_ATTEMPTS, then its run is marked as an error.
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import threading
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import session_scope
from app.models import Job, JobStatus, Run, RunStatus, utcnow
from app.runner import executor
from app.services.redaction import redact_text

log = logging.getLogger("testpilot.worker")

HANDLERS: dict[str, Callable[[uuid.UUID], None]] = {"run": executor.execute_run}
RETRY_SECONDS = 15


def enqueue(db: Session, workspace_id: uuid.UUID, kind: str, target_id: uuid.UUID) -> Job:
    job = Job(
        workspace_id=workspace_id,
        kind=kind,
        target_id=target_id,
        max_attempts=get_settings().job_max_attempts,
    )
    db.add(job)
    return job


def requeue_stale(db: Session) -> int:
    cutoff = utcnow() - timedelta(minutes=get_settings().job_stale_minutes)
    stale = db.scalars(
        select(Job)
        .where(Job.status == JobStatus.RUNNING.value, Job.heartbeat_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all()
    for job in stale:
        run = db.get(Run, job.target_id)
        if job.attempts < job.max_attempts and not (run and run.cancel_requested):
            job.status, job.run_after, job.locked_by = JobStatus.QUEUED.value, utcnow(), ""
            job.last_error = "Worker stopped responding; queued again."
            if run is not None and run.status == RunStatus.RUNNING.value:
                run.status, run.stage = RunStatus.QUEUED.value, "Queued again after a worker interruption"
        else:
            job.status, job.finished_at = JobStatus.FAILED.value, utcnow()
            job.last_error = "Worker stopped responding too many times."
            if run is not None and run.status in (RunStatus.QUEUED.value, RunStatus.RUNNING.value):
                run.status, run.stage, run.finished_at = RunStatus.ERROR.value, "Error", utcnow()
                run.error = "The worker running this test stopped repeatedly (crash or out of memory)."
    db.flush()
    return len(stale)


def claim(worker_id: str) -> tuple[uuid.UUID, str, uuid.UUID, int, int] | None:
    with session_scope() as db:
        requeue_stale(db)
        job = db.scalar(
            select(Job)
            .where(Job.status == JobStatus.QUEUED.value, Job.run_after <= utcnow())
            .order_by(Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        job.status = JobStatus.RUNNING.value
        job.attempts += 1
        job.locked_by = worker_id[:120]
        job.heartbeat_at = utcnow()
        return job.id, job.kind, job.target_id, job.attempts, job.max_attempts


def _heartbeat(job_id: uuid.UUID, stop: threading.Event) -> None:
    while not stop.wait(15.0):
        try:
            with session_scope() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.heartbeat_at = utcnow()
        except Exception:
            log.warning("heartbeat update failed for job %s", job_id)


def execute(job_id: uuid.UUID, kind: str, target_id: uuid.UUID, attempts: int, max_attempts: int) -> None:
    stop = threading.Event()
    beat = threading.Thread(target=_heartbeat, args=(job_id, stop), daemon=True)
    beat.start()
    error = ""
    retry = False
    try:
        HANDLERS[kind](target_id)
    except executor.TargetGone:
        log.info("job %s: its run was deleted", job_id)
    except OperationalError:
        log.exception("job %s (%s) lost the database", job_id, kind)
        error = "The database was not available. Please try again."
        retry = attempts < max_attempts
    except Exception:
        log.exception("job %s (%s) crashed", job_id, kind)
        error = "Internal error in the test worker. The details were logged on the server."
    finally:
        stop.set()
        beat.join(timeout=5)
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            job.last_error = redact_text(error)[:2000]
            job.locked_by = ""
            if retry:
                job.status, job.run_after = (
                    JobStatus.QUEUED.value,
                    utcnow() + timedelta(seconds=RETRY_SECONDS),
                )
            else:
                job.status = JobStatus.FAILED.value if error else JobStatus.COMPLETED.value
                job.finished_at = utcnow()
    if error and not retry:
        executor.mark_failed(target_id, error)


def run_once(worker_id: str = "inline") -> bool:
    """Claim and run one job. Returns False when the queue is empty (used by tests)."""
    claimed = claim(worker_id)
    if claimed is None:
        return False
    execute(*claimed)
    return True


def clean_scratch() -> None:
    """Remove leftover run directories (browser profiles, screenshots) from a previous crash."""
    root = Path(get_settings().work_dir)
    if root.is_dir():
        for child in root.glob("run-*"):
            shutil.rmtree(child, ignore_errors=True)


class Worker:
    def __init__(self, concurrency: int | None = None) -> None:
        self.concurrency = max(1, concurrency or get_settings().worker_concurrency)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}"

    def start(self) -> None:
        clean_scratch()
        for i in range(self.concurrency):
            t = threading.Thread(
                target=self._loop, args=(f"{self.worker_id}-{i}",), name=f"worker-{i}", daemon=True
            )
            t.start()
            self._threads.append(t)
        log.info("worker started (%d thread(s))", self.concurrency)

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=10)

    def _loop(self, worker_id: str) -> None:
        poll = get_settings().worker_poll_seconds
        while not self._stop.is_set():
            try:
                claimed = claim(worker_id)
            except Exception:
                log.warning("could not poll the job queue; retrying")
                self._stop.wait(10)
                continue
            if claimed is None:
                self._stop.wait(poll)
                continue
            try:
                execute(*claimed)
            except Exception:
                log.exception("could not record the outcome of a job")
                self._stop.wait(5)
