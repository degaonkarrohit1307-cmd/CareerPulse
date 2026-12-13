import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (CandidateProfile, CandidateSkill, JobApplication, JobPosting, JobSkill, Skill, User)


def _job(uid, **kw):
    base = dict(user_id=uid, title="Data Analyst", company="Acme", dedupe_hash="h1")
    base.update(kw)
    return JobPosting(**base)


def test_job_defaults_and_timestamps(ctx, uid):
    job = _job(uid)
    db.session.add(job); db.session.commit()
    assert job.experience_level == "Not specified" and job.is_demo is False and job.created_at and job.updated_at


def test_dedupe_hash_unique_per_user_only(ctx, uid, uid2):
    db.session.add_all([_job(uid), _job(uid2)])      # same hash, different owners: allowed
    db.session.commit()
    db.session.add(_job(uid, title="Other"))          # same owner + hash: rejected
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_job_requires_owner_and_title(ctx, uid):
    db.session.add(JobPosting(title="x", company="y", dedupe_hash="z"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
    db.session.add(_job(uid, title="   "))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_job_skill_relationship_cascade_and_optional_flag(ctx, uid):
    skill = Skill(name="TestSkill", category="Other")
    job = _job(uid)
    job.skill_links.append(JobSkill(skill=skill, source="listed", is_optional=True))
    db.session.add(job); db.session.commit()
    assert job.skill_names == ["TestSkill"] and job.skill_links[0].is_optional is True
    db.session.delete(job); db.session.commit()
    assert db.session.get(Skill, skill.id) is not None and db.session.query(JobSkill).count() == 0


def test_deleting_user_cascades_to_their_data(ctx, uid):
    db.session.add_all([_job(uid), JobApplication(user_id=uid, company="A", job_title="B")])
    db.session.commit()
    db.session.delete(db.session.get(User, uid)); db.session.commit()
    assert db.session.query(JobPosting).count() == 0 and db.session.query(JobApplication).count() == 0


def test_application_status_constraint(ctx, uid):
    db.session.add(JobApplication(user_id=uid, company="A", job_title="B", status="Bogus"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_one_profile_per_user(ctx, uid):
    db.session.add(CandidateProfile(user_id=uid)); db.session.commit()
    db.session.add(CandidateProfile(user_id=uid))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_candidate_profile_roles_and_skills(ctx, uid):
    profile = CandidateProfile(user_id=uid, preferred_roles="Data Analyst;Data Scientist")
    profile.skill_links.append(CandidateSkill(skill=Skill(name="Python2", category="Programming")))
    db.session.add(profile); db.session.commit()
    assert profile.role_list == ["Data Analyst", "Data Scientist"] and profile.skill_names == ["Python2"]


def test_password_hashing_and_token_hash(ctx, uid):
    user = db.session.get(User, uid)
    assert user.password_hash != "Sup3rSecret!pw" and user.check_password("Sup3rSecret!pw") and not user.check_password("nope")
    token = user.issue_api_token()
    assert token.startswith("cp_") and user.api_token_hash != token and len(user.api_token_hash) == 64


def test_email_unique(ctx, uid):
    db.session.add(User(email="owner@example.com", password_hash="x"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
