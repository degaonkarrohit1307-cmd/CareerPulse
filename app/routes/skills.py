from flask import Blueprint, render_template, request
from flask_login import current_user

from ..services import analytics
from ..services.analytics import Filters
from ..services.taxonomy import ROLE_CATEGORIES
from ..utils.charts import chart

bp = Blueprint("skills", __name__, url_prefix="/skills")


@bp.get("")
def intelligence():
    uid = current_user.id
    filters = Filters.from_args(request.args, uid)
    top = analytics.top_skills(filters, limit=15)
    compare = None
    role_a, role_b = (request.args.get("compare_a") or "").strip(), (request.args.get("compare_b") or "").strip()
    if role_a in ROLE_CATEGORIES and role_b in ROLE_CATEGORIES:
        compare = analytics.compare_roles(role_a, role_b, filters)
    return render_template(
        "skills/intelligence.html", filters=filters, top=top, options=analytics.filter_options(uid),
        combos=analytics.skill_combinations(filters), by_role=analytics.skills_by_dimension("role", filters),
        by_location=analytics.skills_by_dimension("location", filters),
        by_experience=analytics.skills_by_dimension("experience", filters),
        by_employment=analytics.skills_by_dimension("employment", filters),
        compare=compare, compare_a=role_a, compare_b=role_b,
        chart_cfg=chart("hbar", top["items"], "skill", "count", "Postings requiring the skill", "/jobs", "skill"),
    )
