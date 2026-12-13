from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import exists, or_, select

from ..extensions import db
from ..forms import CsrfOnlyForm
from ..models import JobApplication, JobPosting, JobSkill, Skill
from ..services import analytics
from ..utils.text import like_escape

bp = Blueprint("jobs", __name__, url_prefix="/jobs")
FILTER_KEYS = ("q", "role", "location", "experience", "employment", "skill", "source")


def page_arg() -> int:
    try:
        return max(1, int(request.args.get("page", 1)))
    except ValueError:
        return 1


def job_query(user_id: int, args):
    """Filtered SELECT of one user's postings; shared by the explorer page and the REST API."""
    g = lambda k, n=200: (args.get(k) or "").strip()[:n]
    stmt = select(JobPosting).where(JobPosting.user_id == user_id)
    if g("q", 100):
        pattern = f"%{like_escape(g('q', 100))}%"
        stmt = stmt.where(or_(*(c.ilike(pattern, escape="\\") for c in (JobPosting.title, JobPosting.company, JobPosting.description))))
    for key, column in (("role", JobPosting.role_category), ("location", JobPosting.location),
                        ("experience", JobPosting.experience_level), ("employment", JobPosting.employment_type)):
        if g(key):
            stmt = stmt.where(column == g(key))
    if g("source") in ("real", "demo"):
        stmt = stmt.where(JobPosting.is_demo.is_(g("source") == "demo"))
    if g("skill", 80):
        stmt = stmt.where(exists().where(JobSkill.job_id == JobPosting.id, JobSkill.skill_id == Skill.id, Skill.name == g("skill", 80)))
    return stmt.order_by(JobPosting.posting_date.desc().nulls_last(), JobPosting.id.desc())


def get_owned_job(user_id: int, job_id: int) -> JobPosting | None:
    return db.session.scalars(select(JobPosting).where(JobPosting.id == job_id, JobPosting.user_id == user_id)).first()


@bp.get("")
def explorer():
    filters = {k: (request.args.get(k) or "").strip()[:200] for k in FILTER_KEYS}
    pagination = db.paginate(job_query(current_user.id, request.args), page=page_arg(),
                             per_page=current_app.config["PAGE_SIZE"], error_out=False)
    skill_names = list(db.session.scalars(
        select(Skill.name).join(JobSkill, JobSkill.skill_id == Skill.id).join(JobPosting, JobPosting.id == JobSkill.job_id)
        .where(JobPosting.user_id == current_user.id).distinct().order_by(Skill.name)))
    return render_template("jobs/explorer.html", pagination=pagination, options=analytics.filter_options(current_user.id),
                           skill_names=skill_names, filters=filters)


@bp.get("/<int:job_id>")
def detail(job_id: int):
    job = get_owned_job(current_user.id, job_id)
    if job is None:
        abort(404)
    links = sorted(job.skill_links, key=lambda l: (l.is_optional, l.skill.category, l.skill.name))
    tracked = db.session.scalar(select(JobApplication.id).where(JobApplication.job_posting_id == job.id, JobApplication.user_id == current_user.id))
    return render_template("jobs/detail.html", job=job, links=links, tracked_id=tracked, form=CsrfOnlyForm())


@bp.post("/<int:job_id>/track")
def track(job_id: int):
    job = get_owned_job(current_user.id, job_id)
    if job is None:
        abort(404)
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    existing = db.session.scalar(select(JobApplication).where(JobApplication.job_posting_id == job.id, JobApplication.user_id == current_user.id))
    if existing:
        flash("This posting is already in your tracker.", "info")
        return redirect(url_for("applications.edit", app_id=existing.id))
    application = JobApplication(user_id=current_user.id, company=job.company, job_title=job.title,
                                 status="Wishlist", job_url=job.source_url, job_posting_id=job.id)
    db.session.add(application)
    db.session.commit()
    flash("Added to your tracker as Wishlist.", "success")
    return redirect(url_for("applications.edit", app_id=application.id))
