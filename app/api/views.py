from flask import g, jsonify, request, url_for
from werkzeug.datastructures import MultiDict

from ..extensions import db
from ..forms import ApplicationForm, ProfileForm
from ..models import JobApplication
from ..routes.jobs import get_owned_job, job_query
from ..services import analytics, matching
from ..services import applications as app_service
from . import bp, error, paging, page_payload, serializers, token_required


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _form_errors(form):
    return {name: msgs for name, msgs in form.errors.items()}


# ---- jobs ------------------------------------------------------------------------------------

@bp.get("/jobs")
@token_required
def list_jobs():
    page, per_page = paging()
    p = db.paginate(job_query(g.api_user.id, request.args), page=page, per_page=per_page, error_out=False)
    return jsonify(page_payload([serializers.job_summary(j) for j in p.items], page, per_page, p.total))


@bp.get("/jobs/<int:job_id>")
@token_required
def get_job(job_id):
    job = get_owned_job(g.api_user.id, job_id)
    return jsonify(serializers.job_detail(job)) if job else error(404, "not_found", "Job not found.")


# ---- analytics -------------------------------------------------------------------------------

@bp.get("/analytics/skills")
@token_required
def skill_analytics():
    filters = analytics.Filters.from_args(request.args, g.api_user.id)
    try:
        limit = min(50, max(1, int(request.args.get("limit", 15))))
    except ValueError:
        return error(400, "bad_request", "limit must be an integer.")
    data = analytics.top_skills(filters, limit=limit)
    data["filters"] = filters.as_args()
    if request.args.get("combinations") == "1":
        data["combinations"] = analytics.skill_combinations(filters)["items"]
    return jsonify(data)


# ---- candidate profile & matching ------------------------------------------------------------

@bp.get("/profile")
@token_required
def get_profile():
    profile = matching.get_profile(g.api_user.id)
    return jsonify(serializers.profile(profile)) if profile else error(404, "not_found", "No profile yet. PUT /api/v1/profile to create one.")


@bp.put("/profile")
@token_required
def put_profile():
    body = _json_body()
    if body is None:
        return error(400, "bad_request", "Send a JSON object.")
    skills = body.get("skills", "")
    data = MultiDict({"skills": ", ".join(skills) if isinstance(skills, list) else str(skills),
                      "name": body.get("name") or "", "location": body.get("preferred_location") or "",
                      "experience": body.get("experience_level") or "Not specified"})
    for role in body.get("preferred_roles") or []:
        data.add("roles", role)
    form = ProfileForm(formdata=data, meta={"csrf": False})
    if not form.validate():
        return error(422, "validation_error", "The profile is not valid.", _form_errors(form))
    profile, custom = matching.save_profile(
        g.api_user.id, name=(form.name.data or "").strip() or None, skills_raw=form.skills.data, roles=form.roles.data or [],
        location=(form.location.data or "").strip() or None, experience=form.experience.data)
    out = serializers.profile(profile)
    out["custom_skills"] = custom
    return jsonify(out)


@bp.get("/matches")
@token_required
def matches():
    profile = matching.get_profile(g.api_user.id)
    if profile is None or not profile.skill_names:
        return error(409, "profile_required", "Create a profile with at least one skill first (PUT /api/v1/profile).")
    page, per_page = paging()
    summary = matching.rank_jobs(profile, only_preferences=request.args.get("only_preferences") == "1")
    start = (page - 1) * per_page
    payload = page_payload([serializers.match(r) for r in summary.results[start:start + per_page]], page, per_page, len(summary.results))
    payload["meta"] = {"scored_postings": summary.considered, "postings_without_required_skills": summary.skipped_no_skills,
                       "note": "skill_coverage_pct and text_similarity_pct are separate scores; neither is a hiring probability."}
    return jsonify(payload)


# ---- applications ----------------------------------------------------------------------------

def _application_form(data: dict, existing: JobApplication | None = None):
    base = {}
    if existing is not None:   # PATCH/PUT semantics: unspecified fields keep their value
        base = serializers.application(existing)
    merged = {**{k: v for k, v in base.items() if v is not None}, **{k: v for k, v in data.items() if v is not None}}
    return ApplicationForm(formdata=MultiDict({k: str(v) for k, v in merged.items() if k in
                                               ("company", "job_title", "status", "application_date", "follow_up_date", "job_url", "notes")}),
                           meta={"csrf": False})


def _apply(form, application):
    form.populate_obj(application)
    application.company, application.job_title = form.company.data.strip(), form.job_title.data.strip()


@bp.get("/applications")
@token_required
def list_applications():
    page, per_page = paging()
    stmt = app_service.build_query(g.api_user.id, status=request.args.get("status", ""), q=request.args.get("q", ""),
                                   sort=request.args.get("sort", app_service.DEFAULT_SORT),
                                   direction="desc" if request.args.get("dir") == "desc" else "asc")
    p = db.paginate(stmt, page=page, per_page=per_page, error_out=False)
    return jsonify(page_payload([serializers.application(a) for a in p.items], page, per_page, p.total))


@bp.post("/applications")
@token_required
def create_application():
    body = _json_body()
    if body is None:
        return error(400, "bad_request", "Send a JSON object.")
    form = _application_form(body)
    if not form.validate():
        return error(422, "validation_error", "The application is not valid.", _form_errors(form))
    application = JobApplication(user_id=g.api_user.id)
    _apply(form, application)
    db.session.add(application)
    db.session.commit()
    return jsonify(serializers.application(application)), 201, {"Location": url_for("api.get_application", app_id=application.id)}


@bp.get("/applications/<int:app_id>")
@token_required
def get_application(app_id):
    application = app_service.get_owned(g.api_user.id, app_id)
    return jsonify(serializers.application(application)) if application else error(404, "not_found", "Application not found.")


@bp.route("/applications/<int:app_id>", methods=["PUT", "PATCH"])
@token_required
def update_application(app_id):
    application = app_service.get_owned(g.api_user.id, app_id)
    if application is None:
        return error(404, "not_found", "Application not found.")
    body = _json_body()
    if body is None:
        return error(400, "bad_request", "Send a JSON object.")
    form = _application_form(body, existing=application)
    if not form.validate():
        return error(422, "validation_error", "The application is not valid.", _form_errors(form))
    _apply(form, application)
    db.session.commit()
    return jsonify(serializers.application(application))


@bp.delete("/applications/<int:app_id>")
@token_required
def delete_application(app_id):
    application = app_service.get_owned(g.api_user.id, app_id)
    if application is None:
        return error(404, "not_found", "Application not found.")
    db.session.delete(application)
    db.session.commit()
    return "", 204
