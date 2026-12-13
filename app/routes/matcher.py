from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..forms import ProfileForm
from ..services import analytics, matching
from ..services.skill_store import extractor

bp = Blueprint("matcher", __name__, url_prefix="/matcher")
RESULT_LIMIT = 25


@bp.route("", methods=["GET", "POST"])
def career_matcher():
    uid = current_user.id
    profile = matching.get_profile(uid)
    form = ProfileForm()
    only_pref = request.args.get("only_preferences") == "1"

    if request.method == "GET" and profile:
        form.name.data = profile.name
        form.skills.data = ", ".join(profile.skill_names)
        form.roles.data = profile.role_list
        form.location.data = profile.preferred_location
        form.experience.data = profile.experience_level
        form.only_preferences.data = only_pref

    status = 200
    if form.validate_on_submit():
        profile, custom = matching.save_profile(
            uid, name=(form.name.data or "").strip() or None, skills_raw=form.skills.data, roles=form.roles.data or [],
            location=(form.location.data or "").strip() or None, experience=form.experience.data)
        if custom:
            flash("Not in the skill dictionary, kept as custom skills: " + ", ".join(custom), "info")
        flash("Profile saved.", "success")
        return redirect(url_for("matcher.career_matcher", only_preferences="1" if form.only_preferences.data else "0"))
    if request.method == "POST":
        status = 400

    ctx = {}
    if profile and profile.skill_names:
        summary = matching.rank_jobs(profile, only_preferences=only_pref)
        ctx = {"summary": summary, "shown": summary.results[:RESULT_LIMIT], "gap": matching.skill_gap(profile)}
    return render_template("matcher/matcher.html", form=form, profile=profile, options=analytics.filter_options(uid),
                           dictionary_size=len(extractor().skill_names), only_preferences=only_pref, limit=RESULT_LIMIT, **ctx), status
