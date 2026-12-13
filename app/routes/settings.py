import time
import uuid
from pathlib import Path

from flask import (Blueprint, abort, current_app, flash, redirect, render_template, request, send_file,
                   url_for)
from flask_login import current_user
from sqlalchemy import select

from ..extensions import db
from ..forms import ClearDataForm, CsrfOnlyForm, UploadForm
from ..models import ImportBatch
from ..services import data_loader
from ..services.csv_import import (CANONICAL_COLUMNS, COLUMN_ALIASES, REQUIRED_COLUMNS, STAGED_TOKEN, CsvError,
                                   analyse_csv, commit_import, decode_bytes, validate_filename)
from ..services.skill_store import extractor, reextract_all_jobs

bp = Blueprint("settings", __name__, url_prefix="/settings")
STAGED_MAX_AGE = 3600


def _staging_dir() -> Path:
    return Path(current_app.config["UPLOAD_FOLDER"])


def _staged_path(token: str) -> Path:
    """Staged uploads are named <user id>_<random token>.csv, so users can only ever reach their own."""
    if not STAGED_TOKEN.match(token or ""):
        abort(400)
    return _staging_dir() / f"{current_user.id}_{token}.csv"


def _cleanup_staged():
    cutoff = time.time() - STAGED_MAX_AGE
    for path in _staging_dir().glob(f"{current_user.id}_*.csv"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def _page_context(**extra):
    ext = extractor()
    batches = db.session.scalars(select(ImportBatch).where(ImportBatch.user_id == current_user.id).order_by(ImportBatch.created_at.desc()).limit(10)).all()
    ctx = dict(upload_form=UploadForm(), action_form=CsrfOnlyForm(), clear_form=ClearDataForm(), batches=batches,
               columns=CANONICAL_COLUMNS, required=REQUIRED_COLUMNS, aliases=COLUMN_ALIASES,
               dictionary_size=len(ext.skill_names), max_mb=current_app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
               max_rows=current_app.config["MAX_IMPORT_ROWS"])
    ctx.update(extra)
    return ctx


@bp.get("")
def index():
    return render_template("settings/index.html", **_page_context())


@bp.get("/template.csv")
def template_csv():
    return send_file(current_app.config["TEMPLATE_CSV_PATH"], mimetype="text/csv", as_attachment=True,
                     download_name="careerpulse_jobs_template.csv")


@bp.post("/import/preview")
def import_preview():
    form = UploadForm()
    if not form.validate_on_submit():
        for errors in form.errors.values():
            for message in errors:
                flash(message, "error")
        return render_template("settings/index.html", **_page_context()), 400
    upload = form.file.data
    try:
        filename = validate_filename(upload.filename)
        raw = upload.read()
        decode_bytes(raw)                       # cheap sanity check before staging
        report = analyse_csv(raw, filename, current_user.id)
    except CsvError as exc:
        flash(str(exc), "error")
        return render_template("settings/index.html", **_page_context()), 400

    _cleanup_staged()
    token = uuid.uuid4().hex
    _staged_path(token).write_bytes(raw)        # server-generated name: user input never touches the path
    return render_template("settings/preview.html", report=report, token=token, preview_rows=report.rows[:25],
                           problem_rows=[r for r in report.rows if r.status != "valid"][:30],
                           form=CsrfOnlyForm())


@bp.post("/import/confirm")
def import_confirm():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    path = _staged_path(request.form.get("token", ""))
    if not path.exists():
        flash("That upload expired. Please upload the file again.", "warning")
        return redirect(url_for("settings.index"))
    filename = validate_filename(request.form.get("filename") or "upload.csv")
    try:
        report = analyse_csv(path.read_bytes(), filename, current_user.id)   # re-check duplicates against the current database
        if not report.valid:
            flash("Nothing to import: every row was a duplicate or invalid.", "warning")
            return redirect(url_for("settings.index"))
        batch = commit_import(report, current_user.id, is_demo=False)
    except CsvError as exc:
        flash(str(exc), "error")
        return redirect(url_for("settings.index"))
    finally:
        path.unlink(missing_ok=True)
    flash(f"Imported {batch.rows_imported} posting(s). Skipped: {batch.rows_duplicate} duplicate(s), "
          f"{batch.rows_invalid} invalid row(s), {batch.rows_skipped} blank/over-limit row(s).", "success")
    return redirect(url_for("jobs.explorer"))


@bp.post("/import/cancel")
def import_cancel():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    _staged_path(request.form.get("token", "")).unlink(missing_ok=True)
    flash("Import cancelled. Nothing was saved.", "info")
    return redirect(url_for("settings.index"))


@bp.post("/demo/load")
def load_demo():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    result = data_loader.load_demo_data(current_user.id)
    if result["imported"]:
        flash(f"Loaded {result['imported']} SYNTHETIC demonstration postings. They are labelled as demo data throughout the app.", "success")
    else:
        flash("The demonstration data is already loaded.", "info")
    return redirect(url_for("dashboard.index"))


@bp.post("/demo/remove")
def remove_demo():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    flash(f"Removed {data_loader.remove_demo_data(current_user.id)} demonstration posting(s).", "success")
    return redirect(url_for("settings.index"))


@bp.post("/reextract")
def reextract():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    flash(f"Skills re-extracted for {reextract_all_jobs(current_user.id)} posting(s) using the current dictionary.", "success")
    return redirect(url_for("settings.index"))


@bp.post("/clear")
def clear_jobs():
    form = ClearDataForm()
    if not form.validate_on_submit():
        for errors in form.errors.values():
            for message in errors:
                flash(message, "error")
        return render_template("settings/index.html", **_page_context(clear_form=form)), 400
    flash(f"Deleted {data_loader.clear_all_jobs(current_user.id)} posting(s). Applications and your profile were kept.", "success")
    return redirect(url_for("settings.index"))
