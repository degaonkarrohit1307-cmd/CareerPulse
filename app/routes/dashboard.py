from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user
from sqlalchemy import text

from ..extensions import db
from ..services import analytics, matching
from ..services.analytics import Filters
from ..utils.charts import chart

bp = Blueprint("dashboard", __name__)


@bp.get("/")
def index():
    filters = Filters.from_args(request.args, current_user.id)
    data = analytics.overview(filters)
    profile = matching.get_profile(current_user.id)
    gap = matching.skill_gap(profile) if profile and profile.skill_names else None
    charts = {
        "skills": chart("hbar", data["skills"]["items"], "skill", "count", "Postings requiring the skill", "/jobs", "skill"),
        "experience": chart("doughnut", data["experience"], href="/jobs", param="experience"),
        "employment": chart("doughnut", data["employment"], href="/jobs", param="employment"),
        "roles": chart("hbar", data["roles"], href="/jobs", param="role"),
        "locations": chart("hbar", data["locations"], href="/jobs", param="location"),
        "trend": chart("line", [{"name": l, "count": v} for l, v in zip(data["trend"]["labels"], data["trend"]["values"])]),
    }
    return render_template("dashboard.html", d=data, filters=filters, options=analytics.filter_options(current_user.id), gap=gap, charts=charts)


@bp.get("/health")
def health():
    """Liveness + database check for the hosting platform (public, reveals nothing private)."""
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok"), 200
    except Exception:  # pragma: no cover
        return jsonify(status="database unavailable"), 503
