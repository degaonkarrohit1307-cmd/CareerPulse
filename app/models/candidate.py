from ..extensions import db
from ._common import utcnow


class CandidateProfile(db.Model):
    """One profile per user."""

    __tablename__ = "candidate_profiles"
    __table_args__ = (db.UniqueConstraint("user_id", name="uq_candidate_user"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = db.Column(db.String(120))
    preferred_roles = db.Column(db.String(500), nullable=False, default="")  # ';'-separated role categories
    preferred_location = db.Column(db.String(120))
    experience_level = db.Column(db.String(30), nullable=False, default="Not specified")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    skill_links = db.relationship(
        "CandidateSkill", back_populates="profile", cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def role_list(self) -> list[str]:
        return [r for r in (self.preferred_roles or "").split(";") if r]

    @property
    def skill_names(self) -> list[str]:
        return sorted(link.skill.name for link in self.skill_links)


class CandidateSkill(db.Model):
    __tablename__ = "candidate_skills"

    profile_id = db.Column(
        db.Integer, db.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id = db.Column(db.Integer, db.ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    profile = db.relationship("CandidateProfile", back_populates="skill_links")
    skill = db.relationship("Skill", lazy="joined")
