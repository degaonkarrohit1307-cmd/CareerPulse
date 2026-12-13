from sqlalchemy import CheckConstraint

from ..extensions import db
from ._common import utcnow

APPLICATION_STATUSES = ["Wishlist", "Applied", "Shortlisted", "Interview", "Offered", "Rejected"]
# Statuses where a follow-up date still makes sense (used for the "overdue" count).
ACTIVE_STATUSES = ["Wishlist", "Applied", "Shortlisted", "Interview"]


class JobApplication(db.Model):
    __tablename__ = "job_applications"
    __table_args__ = (
        db.Index("ix_applications_user_status", "user_id", "status"),
        db.Index("ix_applications_user_followup", "user_id", "follow_up_date"),
        CheckConstraint(
            "status IN ('Wishlist','Applied','Shortlisted','Interview','Offered','Rejected')",
            name="ck_application_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    company = db.Column(db.String(200), nullable=False)
    job_title = db.Column(db.String(200), nullable=False)
    application_date = db.Column(db.Date)
    status = db.Column(db.String(20), nullable=False, default="Wishlist", index=True)
    job_url = db.Column(db.String(500))
    notes = db.Column(db.Text)
    follow_up_date = db.Column(db.Date)
    job_posting_id = db.Column(db.Integer, db.ForeignKey("job_postings.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    job_posting = db.relationship("JobPosting")
