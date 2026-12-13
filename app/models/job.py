from sqlalchemy import CheckConstraint, UniqueConstraint

from ..extensions import db
from ._common import utcnow


class ImportBatch(db.Model):
    """One CSV import (or demo load). Lets us label demo data and audit imports."""

    __tablename__ = "import_batches"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    is_demo = db.Column(db.Boolean, nullable=False, default=False)
    rows_read = db.Column(db.Integer, nullable=False, default=0)
    rows_imported = db.Column(db.Integer, nullable=False, default=0)
    rows_duplicate = db.Column(db.Integer, nullable=False, default=0)
    rows_invalid = db.Column(db.Integer, nullable=False, default=0)
    rows_skipped = db.Column(db.Integer, nullable=False, default=0)  # blank lines + rows over the limit
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    jobs = db.relationship("JobPosting", back_populates="batch")


class Skill(db.Model):
    __tablename__ = "skills"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False, unique=True)
    category = db.Column(db.String(40), nullable=False, default="Other")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    job_links = db.relationship("JobSkill", back_populates="skill", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Skill {self.name}>"


class JobPosting(db.Model):
    __tablename__ = "job_postings"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_hash", name="uq_job_user_dedupe_hash"),
        db.Index("ix_jobs_user_role", "user_id", "role_category"),
        db.Index("ix_jobs_user_date", "user_id", "posting_date"),
        CheckConstraint("length(trim(title)) > 0", name="ck_job_title_not_blank"),
        CheckConstraint("length(trim(company)) > 0", name="ck_job_company_not_blank"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    company = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200))
    description = db.Column(db.Text)
    required_skills_raw = db.Column(db.Text)  # kept so skills can be re-extracted after dictionary edits
    role_category = db.Column(db.String(60), nullable=False, default="Other", index=True)
    experience_level = db.Column(db.String(30), nullable=False, default="Not specified", index=True)
    employment_type = db.Column(db.String(30), nullable=False, default="Not specified")
    salary_text = db.Column(db.String(100))
    posting_date = db.Column(db.Date, index=True)
    source_url = db.Column(db.String(500))
    dedupe_hash = db.Column(db.String(64), nullable=False)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    batch = db.relationship("ImportBatch", back_populates="jobs")
    skill_links = db.relationship(
        "JobSkill", back_populates="job", cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def skill_names(self) -> list[str]:
        return sorted(link.skill.name for link in self.skill_links)

    def __repr__(self):
        return f"<JobPosting {self.id} {self.title!r} @ {self.company!r}>"


class JobSkill(db.Model):
    """Association between a job and a skill, recording how the skill was found."""

    __tablename__ = "job_skills"

    job_id = db.Column(db.Integer, db.ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True)
    skill_id = db.Column(db.Integer, db.ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True)
    source = db.Column(db.String(12), nullable=False, default="description")  # description | listed | both
    matched_text = db.Column(db.String(80))
    is_optional = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())  # nice-to-have, not required
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    job = db.relationship("JobPosting", back_populates="skill_links")
    skill = db.relationship("Skill", back_populates="job_links", lazy="joined")
