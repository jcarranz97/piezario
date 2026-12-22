"""What members note about a slice: that it was printed, and comments.

A slice somebody named, printed or commented on is one to come back to, so
it is kept past the expiry period, with the generated file it came from.
"""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.orm import Session

from app.printers.models import PrintJob
from app.slicing.models import SliceComment, SliceJob, SlicePrint
from app.slicing.schemas import SliceCommentOut
from app.users.models import User


def kept() -> ColumnElement[bool]:
    """Whether a slice has been named, printed or commented on."""
    return or_(
        SliceJob.name.is_not(None),
        exists().where(SlicePrint.job_id == SliceJob.id),
        exists().where(SliceComment.job_id == SliceJob.id),
        exists().where(PrintJob.slice_job_id == SliceJob.id),
    )


def runs_kept() -> Any:  # noqa: ANN401 — a select to use in an IN
    """The customizer files behind the slices worth keeping."""
    return select(SliceJob.run_file_id).where(
        SliceJob.run_file_id.is_not(None), SliceJob.expired_at.is_(None), kept()
    )


def times_printed() -> Any:  # noqa: ANN401 — a scalar subquery to sort by
    """How many times a slice was printed, to order slices by."""
    return (
        select(func.count(SlicePrint.id))
        .where(SlicePrint.job_id == SliceJob.id)
        .correlate(SliceJob)
        .scalar_subquery()
    )


def add_print(db: Session, job: SliceJob, user: User) -> None:
    """Note that it was printed once more."""
    db.add(SlicePrint(job_id=job.id, user_id=user.id))
    db.commit()


def undo_print(db: Session, job: SliceJob) -> None:
    """Take back the latest print noted, if there is one."""
    latest = db.scalar(
        select(SlicePrint)
        .where(SlicePrint.job_id == job.id)
        .order_by(SlicePrint.printed_at.desc())
        .limit(1)
    )
    if latest is not None:
        db.delete(latest)
        db.commit()


def add_comment(db: Session, job: SliceJob, user: User, body: str) -> None:
    """Say something about it."""
    db.add(SliceComment(job_id=job.id, user_id=user.id, body=body))
    db.commit()


def remove_comment(
    db: Session, job: SliceJob, user: User, comment_id: uuid.UUID
) -> bool:
    """Delete one's own comment. False when there is no such comment."""
    comment = db.get(SliceComment, comment_id)
    if comment is None or comment.job_id != job.id or comment.user_id != user.id:
        return False
    db.delete(comment)
    db.commit()
    return True


def of(db: Session, job: SliceJob, viewer: uuid.UUID | None) -> dict[str, Any]:
    """The print count and the comments, oldest first, for ``SliceOut``."""
    prints, last = db.execute(
        select(func.count(SlicePrint.id), func.max(SlicePrint.printed_at)).where(
            SlicePrint.job_id == job.id
        )
    ).one()
    rows = db.execute(
        select(SliceComment, User)
        .outerjoin(User, User.id == SliceComment.user_id)
        .where(SliceComment.job_id == job.id)
        .order_by(SliceComment.created_at)
    ).all()
    return {
        "prints": prints,
        "last_printed_at": last,
        "comments": [
            SliceCommentOut(
                id=c.id,
                body=c.body,
                author=(u.display_name or u.username) if u else None,
                mine=viewer is not None and c.user_id == viewer,
                created_at=c.created_at,
            )
            for c, u in rows
        ],
    }
