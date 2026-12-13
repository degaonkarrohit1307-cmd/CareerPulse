"""Loading/removing demo data and clearing job data (shared by the UI, API and CLI). Always per user."""
from flask import current_app
from sqlalchemy import delete, select, update

from ..extensions import db
from ..models import ImportBatch, JobApplication, JobPosting, JobSkill
from .csv_import import analyse_csv, commit_import

DEMO_LABEL = "demo_jobs.csv (SYNTHETIC demonstration data)"


def load_demo_data(user_id: int) -> dict:
    with open(current_app.config["DEMO_CSV_PATH"], "rb") as handle:
        report = analyse_csv(handle.read(), DEMO_LABEL, user_id)
    if report.valid:
        commit_import(report, user_id, is_demo=True)
    return {"imported": report.valid, "duplicates": report.duplicates, "invalid": report.invalid}


def remove_demo_data(user_id: int) -> int:
    count = _delete_jobs(user_id, JobPosting.is_demo.is_(True))
    db.session.execute(delete(ImportBatch).where(ImportBatch.user_id == user_id, ImportBatch.is_demo.is_(True)))
    db.session.commit()
    return count


def clear_all_jobs(user_id: int) -> int:
    count = _delete_jobs(user_id, None)
    db.session.execute(delete(ImportBatch).where(ImportBatch.user_id == user_id))
    db.session.commit()
    return count


def _delete_jobs(user_id: int, condition) -> int:
    """Bulk delete in dependency order; tracked applications keep their data but lose the link."""
    scope = [JobPosting.user_id == user_id] + ([condition] if condition is not None else [])
    ids = select(JobPosting.id).where(*scope)
    count = db.session.scalar(select(db.func.count()).select_from(JobPosting).where(*scope)) or 0
    db.session.execute(update(JobApplication).where(JobApplication.job_posting_id.in_(ids)).values(job_posting_id=None))
    db.session.execute(delete(JobSkill).where(JobSkill.job_id.in_(ids)))
    db.session.execute(delete(JobPosting).where(*scope))
    return count
