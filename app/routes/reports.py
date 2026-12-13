from datetime import date

from flask import Blueprint, Response, abort, render_template, request
from flask_login import current_user

from ..models import APPLICATION_STATUSES
from ..services import analytics, reports

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.get("")
def index():
    return render_template("reports/index.html", slugs=reports.REPORT_SLUGS)


@bp.get("/<slug>")
def view(slug: str):
    report = reports.build(slug, current_user.id, request.args)
    if report is None:
        abort(404)
    return render_template("reports/view.html", report=report, slug=slug,
                           filters=analytics.Filters.from_args(request.args, current_user.id),
                           options=analytics.filter_options(current_user.id), statuses=APPLICATION_STATUSES,
                           job_filtered=slug in reports.JOB_FILTERED, app_report=slug == "applications",
                           q=(request.args.get("q") or "").strip(), status=(request.args.get("status") or "").strip(),
                           description=reports.REPORT_SLUGS[slug][1])


@bp.get("/<slug>.csv")
def download(slug: str):
    report = reports.build(slug, current_user.id, request.args)
    if report is None:
        abort(404)
    filename = f"careerpulse-{slug}-{date.today().isoformat()}.csv"
    return Response(reports.to_csv(report), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
