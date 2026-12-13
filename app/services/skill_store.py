"""Persistence helpers that connect the extractor to the Skill / JobSkill tables."""
from flask import current_app
from sqlalchemy import delete, select

from ..extensions import db
from ..models import JobPosting, JobSkill, Skill
from .skill_extractor import ExtractedSkill, get_extractor, reload_extractor


def extractor():
    return get_extractor(current_app.config.get("SKILL_DICTIONARY_EXTRA"))


class SkillStore:
    """Caches Skill rows for the lifetime of one import so we don't query per skill."""

    def __init__(self):
        self._by_key = {s.name.lower(): s for s in db.session.scalars(select(Skill))}

    def get_or_create(self, name: str, category: str) -> Skill:
        skill = self._by_key.get(name.lower())
        if skill is None:
            skill = Skill(name=name, category=category)
            db.session.add(skill)
            self._by_key[name.lower()] = skill
        return skill

    def attach(self, job: JobPosting, extracted: list[ExtractedSkill]) -> None:
        job.skill_links.clear()
        for item in extracted:
            skill = self.get_or_create(item.name, item.category)
            job.skill_links.append(JobSkill(skill=skill, source=item.source, matched_text=item.matched_text,
                                            is_optional=item.is_optional))

    def resolve_names(self, names: list[str]) -> list[Skill]:
        """Skill rows for canonical names, creating unknown ones as category 'Other'."""
        ext = extractor()
        return [self.get_or_create(n, ext.categories.get(n, "Other")) for n in names]


def sync_dictionary_skills() -> int:
    """Make sure every dictionary skill has a row in the skills table. Returns rows added."""
    ext = extractor()
    store = SkillStore()
    before = len(store._by_key)
    for name in ext.skill_names:
        skill = store.get_or_create(name, ext.categories[name])
        if skill.category != ext.categories[name]:   # dictionary categories may change between versions
            skill.category = ext.categories[name]
    db.session.commit()
    return len(store._by_key) - before


def extract_for_job(job: JobPosting):
    text = "\n".join(part for part in (job.title, job.description) if part)
    return extractor().extract(text, job.required_skills_raw)


def reextract_all_jobs(user_id: int | None = None) -> int:
    """Re-run extraction for one user's jobs (or everyone's when user_id is None, CLI only)."""
    reload_extractor()
    store = SkillStore()
    scope = [JobPosting.user_id == user_id] if user_id is not None else []
    db.session.execute(delete(JobSkill).where(JobSkill.job_id.in_(select(JobPosting.id).where(*scope))))
    db.session.expire_all()
    count = 0
    for job in db.session.scalars(select(JobPosting).where(*scope)):
        store.attach(job, extract_for_job(job))
        count += 1
    db.session.commit()
    return count
