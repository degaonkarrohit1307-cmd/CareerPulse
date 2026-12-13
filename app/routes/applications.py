from datetime import date

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..forms import ApplicationForm, CsrfOnlyForm
from ..models import APPLICATION_STATUSES, JobApplication
from ..services import applications as svc
from ..utils.charts import chart

bp = Blueprint("applications", __name__, url_prefix="/applications")


def _owned_or_404(app_id: int) -> JobApplication:
    application = svc.get_owned(current_user.id, app_id)
    if application is None:
        abort(404)
    return application


@bp.get("")
def tracker():
    status = (request.args.get("status") or "").strip()
    status = status if status in APPLICATION_STATUSES else ""
    q = (request.args.get("q") or "").strip()[:100]
    sort = request.args.get("sort") if request.args.get("sort") in svc.SORTS else svc.DEFAULT_SORT
    direction = "desc" if request.args.get("dir") == "desc" else "asc"
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    pagination = db.paginate(svc.build_query(current_user.id, status=status, q=q, sort=sort, direction=direction),
                             page=page, per_page=current_app.config["PAGE_SIZE"], error_out=False)
    summary = svc.summary(current_user.id)
    active = {k: v for k, v in (("status", status), ("q", q), ("sort", sort if sort != svc.DEFAULT_SORT else ""),
                                 ("dir", direction if direction == "desc" else "")) if v}
    return render_template("applications/tracker.html", pagination=pagination, summary=summary, status=status, q=q,
                           sort=sort, direction=direction, sorts=list(svc.SORTS), active=active, today=date.today(),
                           chart_cfg=chart("bar", summary["by_status"], "status", "count", "Applications"),
                           has_any=summary["total"] > 0, delete_form=CsrfOnlyForm())


def _save(form: ApplicationForm, application: JobApplication) -> None:
    form.populate_obj(application)
    application.company, application.job_title = form.company.data.strip(), form.job_title.data.strip()


@bp.route("/new", methods=["GET", "POST"])
def create():
    form = ApplicationForm()
    if form.validate_on_submit():
        application = JobApplication(user_id=current_user.id)
        _save(form, application)
        db.session.add(application)
        db.session.commit()
        flash("Application added.", "success")
        return redirect(url_for("applications.tracker"))
    return render_template("applications/form.html", form=form, mode="new"), (400 if form.errors else 200)


@bp.route("/<int:app_id>/edit", methods=["GET", "POST"])
def edit(app_id: int):
    application = _owned_or_404(app_id)
    form = ApplicationForm(obj=application)
    if form.validate_on_submit():
        _save(form, application)
        db.session.commit()
        flash("Application updated.", "success")
        return redirect(url_for("applications.tracker"))
    return render_template("applications/form.html", form=form, mode="edit", application=application,
                           delete_form=CsrfOnlyForm()), (400 if form.errors else 200)


@bp.post("/<int:app_id>/status")
def set_status(app_id: int):
    """Quick status change from the tracker table."""
    application = _owned_or_404(app_id)
    new_status = request.form.get("status", "")
    if not CsrfOnlyForm().validate_on_submit() or new_status not in APPLICATION_STATUSES:
        abort(400)
    application.status = new_status
    db.session.commit()
    flash(f"{application.job_title} at {application.company} marked {new_status}.", "success")
    return redirect(request.form.get("next") if (request.form.get("next") or "").startswith("/applications") else url_for("applications.tracker"))


@bp.post("/<int:app_id>/delete")
def delete(app_id: int):
    application = _owned_or_404(app_id)
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    db.session.delete(application)
    db.session.commit()
    flash("Application deleted.", "success")
    return redirect(url_for("applications.tracker"))
