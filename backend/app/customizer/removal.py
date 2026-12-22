"""Deleting a customizer run for good, with what was made from it.

Apart from ``runs`` because it reaches into slicing, which itself builds
on the customizer's runner.
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.customizer import runs
from app.customizer.exceptions import RunBusyError
from app.customizer.models import CustomizerRunFile
from app.dependencies import CallerInfo
from app.jobs.models import JobStatus
from app.projects.models import Project
from app.slicing import service as slicing
from app.slicing.models import SliceJob


def delete_run(db: Session, caller: CallerInfo, run_id: uuid.UUID) -> None:
    """Delete a run, its files and the slices of them. Member.

    What was saved into the project from it stays: it is the project's.
    """
    run = runs.member_run(db, caller, run_id)
    files = db.scalars(
        select(CustomizerRunFile).where(CustomizerRunFile.run_id == run.id)
    ).all()
    slices = db.scalars(
        select(SliceJob).where(SliceJob.run_file_id.in_([f.id for f in files]))
    ).all()
    busy = {JobStatus.QUEUED, JobStatus.RUNNING}
    if run.status in busy or any(s.status in busy for s in slices):
        raise RunBusyError
    keys = {f.storage_key for f in files}
    for job in slices:
        keys |= slicing.remove_rows(db, caller, job)
    db.flush()
    project = db.get(Project, run.project_id)
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="customizer.delete",
        target_type="customizer_run",
        target_id=run.id,
        catalog_id=project.catalog_id if project else None,
        details={"argv": run.argv, "slices": len(slices)},
    )
    db.execute(delete(CustomizerRunFile).where(CustomizerRunFile.run_id == run.id))
    db.delete(run)
    db.commit()
    for key in keys:
        if not slicing.referenced(db, key):
            storage.delete(key)
