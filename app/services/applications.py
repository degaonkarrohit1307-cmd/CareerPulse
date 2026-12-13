"""Application tracker queries. Every function is scoped to one user."""
from datetime import date, timedelta

from sqlalchemy import func, or_, select

from ..extensions import db
from ..models import ACTIVE_STATUSES, APPLICATION_STATUSES, JobApplication
from ..utils.text import like_escape

SORTS = {
    "follow_up": JobApplication.follow_up_date,
    "applied": JobApplication.application_date,
    "company": func.lower(JobApplication.company),
    "title": func.lower(JobApplication.job_title),
    "status": JobApplication.status,
    "created": JobApplication.created_at,
}
DEFAULT_SORT = "follow_up"


def build_query(user_id: int, *, status: str = "", q: str = "", sort: str = DEFAULT_SORT, direction: str = "asc"):
    """Filtered + sorted SELECT, shared by the tracker page, the API and the CSV report."""
    stmt = select(JobApplication).where(JobApplication.user_id == user_id)
    if status in APPLICATION_STATUSES:
        stmt = stmt.where(JobApplication.status == status)
    q = (q or "").strip()[:100]
    if q:
        pattern = f"%{like_escape(q)}%"
        stmt = stmt.where(or_(*(col.ilike(pattern, escape="\\") for col in
                                (JobApplication.company, JobApplication.job_title, JobApplication.notes))))
    column = SORTS.get(sort, SORTS[DEFAULT_SORT])
    ordered = column.desc() if direction == "desc" else column.asc()
    return stmt.order_by(ordered.nulls_last(), JobApplication.id.desc())


def get_owned(user_id: int, app_id: int) -> JobApplication | None:
    """The application only if it belongs to the user (otherwise None, i.e. a 404 for others' records)."""
    return db.session.scalars(select(JobApplication).where(JobApplication.id == app_id, JobApplication.user_id == user_id)).first()


def summary(user_id: int, today: date | None = None) -> dict:
    today = today or date.today()
    counts = {status: count for status, count in db.session.execute(
        select(JobApplication.status, func.count()).where(JobApplication.user_id == user_id).group_by(JobApplication.status))}
    active = [JobApplication.user_id == user_id, JobApplication.status.in_(ACTIVE_STATUSES)]
    overdue = db.session.scalars(select(JobApplication).where(*active, JobApplication.follow_up_date < today)
                                 .order_by(JobApplication.follow_up_date).limit(10)).all()
    upcoming = db.session.scalars(select(JobApplication).where(
        *active, JobApplication.follow_up_date >= today, JobApplication.follow_up_date <= today + timedelta(days=7))
        .order_by(JobApplication.follow_up_date).limit(10)).all()
    overdue_n = db.session.scalar(select(func.count()).where(*active, JobApplication.follow_up_date < today)) or 0
    upcoming_n = db.session.scalar(select(func.count()).where(
        *active, JobApplication.follow_up_date >= today, JobApplication.follow_up_date <= today + timedelta(days=7))) or 0
    return {
        "total": sum(counts.values()),
        "by_status": [{"status": s, "count": int(counts.get(s, 0))} for s in APPLICATION_STATUSES],
        "overdue": int(overdue_n), "due_soon": int(upcoming_n),
        "overdue_items": overdue, "upcoming_items": upcoming,
    }
