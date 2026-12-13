"""Career matching.

Two deliberately SEPARATE scores are produced for every posting:

1. skill coverage  = matched REQUIRED skills / required skills of the posting. Fully transparent set maths.
   ("Nice to have" skills are shown separately and never change the coverage number.)
2. text similarity = cosine similarity between TF-IDF vectors of the candidate's profile text
   (skills + preferred roles) and the posting's title + description. Lexical, not semantic.

Neither is a hiring probability or a guarantee of compatibility.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..extensions import db
from ..models import CandidateProfile, CandidateSkill, JobPosting, JobSkill, Skill
from .skill_store import SkillStore, extractor

try:  # NLTK is used for tokenising/stemming; both work offline (no corpus download needed).
    from nltk.stem import PorterStemmer
    from nltk.tokenize import RegexpTokenizer
    _TOKENIZER = RegexpTokenizer(r"[A-Za-z][A-Za-z0-9+#]*")
    _STEMMER = PorterStemmer()
except Exception:  # pragma: no cover - NLTK missing: fall back to a plain regex
    _TOKENIZER = None
    _STEMMER = None


def preprocess(text: str | None) -> str:
    """Lowercase, tokenise and stem so 'analysing'/'analysis' share a TF-IDF term."""
    if not text:
        return ""
    if _TOKENIZER is None:
        return " ".join(re.findall(r"[a-z][a-z0-9+#]*", text.lower()))
    return " ".join(_STEMMER.stem(tok.lower()) for tok in _TOKENIZER.tokenize(text))


@dataclass
class MatchResult:
    job: JobPosting
    required: list[str]
    optional: list[str]
    matched: list[str]
    missing: list[str]
    optional_matched: list[str]
    coverage: float             # 0..1, over required skills only
    similarity: float | None    # 0..1, None when the posting has no description
    role_match: bool | None     # None = no preference given
    location_match: bool | None
    experience_match: bool | None
    explanation: str = ""

    @property
    def coverage_pct(self) -> float:
        return round(100 * self.coverage, 1)

    @property
    def similarity_pct(self) -> float | None:
        return None if self.similarity is None else round(100 * self.similarity, 1)


@dataclass
class MatchSummary:
    results: list[MatchResult] = field(default_factory=list)
    considered: int = 0           # postings with at least one required skill (scorable)
    skipped_no_skills: int = 0    # postings with no required skills: coverage is undefined
    filtered_out: int = 0         # removed by "only preferences"
    total_jobs: int = 0
    empty_profile: bool = False


# ---- profile handling ------------------------------------------------------------------------

def parse_skill_input(raw: str | None) -> tuple[list[str], list[str]]:
    """Split user text into (canonical skill names, tokens kept as custom/unknown skills)."""
    ext = extractor()
    known: list[str] = []
    custom: list[str] = []
    for token in re.split(r"[,;\n|]+", raw or ""):
        token = token.strip()
        if not token:
            continue
        name = ext.lookup(token)
        if name:
            if name not in known:
                known.append(name)
            continue
        cleaned = ext.clean_unknown(token)
        if cleaned and cleaned not in custom:
            custom.append(cleaned)
    return known, custom


def get_profile(user_id: int) -> CandidateProfile | None:
    return db.session.scalars(select(CandidateProfile).where(CandidateProfile.user_id == user_id)).first()


def save_profile(user_id: int, *, name: str | None, skills_raw: str, roles: list[str], location: str | None,
                 experience: str) -> tuple[CandidateProfile, list[str]]:
    """Create/update the user's profile. Returns (profile, custom skills not in the dictionary)."""
    profile = get_profile(user_id) or CandidateProfile(user_id=user_id)
    profile.name = name or None
    profile.preferred_roles = ";".join(roles)
    profile.preferred_location = location or None
    profile.experience_level = experience
    known, custom = parse_skill_input(skills_raw)
    skills = SkillStore().resolve_names(known + custom)
    db.session.add(profile)
    db.session.flush()
    profile.skill_links.clear()
    db.session.flush()
    for skill in skills:
        profile.skill_links.append(CandidateSkill(skill=skill))
    db.session.commit()
    return profile, custom


# ---- scoring ---------------------------------------------------------------------------------

def _similarities(profile_text: str, job_texts: list[str]) -> list[float]:
    prepared = [preprocess(t) for t in job_texts]
    if not profile_text.strip() or not any(prepared):
        return [0.0] * len(job_texts)
    vectoriser = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True, max_features=20000)
    try:
        matrix = vectoriser.fit_transform(prepared)
    except ValueError:  # empty vocabulary
        return [0.0] * len(job_texts)
    query = vectoriser.transform([preprocess(profile_text)])
    return [float(x) for x in cosine_similarity(query, matrix).ravel()]


def _explain(r: MatchResult) -> str:
    n = len(r.required)
    parts = [f"Skill coverage {r.coverage_pct}%: you have {len(r.matched)} of the {n} required skill(s) extracted from this posting"
             + (f" ({', '.join(r.matched)})." if r.matched else ".")]
    if r.missing:
        parts.append(f"Missing: {', '.join(r.missing)}.")
    if r.optional:
        parts.append(f"Nice-to-have skills (not counted): {', '.join(r.optional)}; you have "
                     + (", ".join(r.optional_matched) if r.optional_matched else "none of them") + ".")
    if r.similarity is None:
        parts.append("Text similarity: not available because this posting has no description.")
    else:
        parts.append(f"Text similarity {r.similarity_pct}%: TF-IDF cosine similarity between your skills/roles and the "
                     "posting text (word overlap, not meaning).")
    flags = [f"{label} {'matches' if value else 'does not match'} your preference"
             for label, value in (("role", r.role_match), ("location", r.location_match), ("experience level", r.experience_match))
             if value is not None]
    if flags:
        parts.append("Preferences: " + "; ".join(flags) + ".")
    return " ".join(parts)


def rank_jobs(profile: CandidateProfile, *, only_preferences: bool = False) -> MatchSummary:
    """Rank ALL of the profile owner's postings (callers slice/paginate)."""
    jobs = list(db.session.scalars(select(JobPosting).where(JobPosting.user_id == profile.user_id)))
    summary = MatchSummary(total_jobs=len(jobs))
    candidate = set(profile.skill_names)
    if not candidate:
        summary.empty_profile = True
        return summary
    roles = set(profile.role_list)
    location = (profile.preferred_location or "").strip().lower()
    level = profile.experience_level if profile.experience_level != "Not specified" else None

    scorable = []
    for job in jobs:
        required = sorted(l.skill.name for l in job.skill_links if not l.is_optional)
        optional = sorted(l.skill.name for l in job.skill_links if l.is_optional)
        if required:
            scorable.append((job, required, optional))
    summary.skipped_no_skills = len(jobs) - len(scorable)
    summary.considered = len(scorable)
    if not scorable:
        return summary

    with_text = [i for i, (job, _, _) in enumerate(scorable) if (job.description or "").strip()]
    sims_list = _similarities(" ".join(sorted(candidate) + sorted(roles)),
                              [f"{scorable[i][0].title}\n{scorable[i][0].description}" for i in with_text])
    sims = dict(zip(with_text, sims_list))

    results: list[MatchResult] = []
    for i, (job, required, optional) in enumerate(scorable):
        matched = [s for s in required if s in candidate]
        result = MatchResult(
            job=job, required=required, optional=optional, matched=matched,
            missing=[s for s in required if s not in candidate],
            optional_matched=[s for s in optional if s in candidate],
            coverage=len(matched) / len(required), similarity=sims.get(i),
            role_match=(job.role_category in roles) if roles else None,
            location_match=(location in (job.location or "").lower()) if location else None,
            experience_match=(job.experience_level == level) if level else None,
        )
        if only_preferences and any(v is False for v in (result.role_match, result.location_match, result.experience_match)):
            summary.filtered_out += 1
            continue
        result.explanation = _explain(result)
        results.append(result)
    results.sort(key=lambda r: (-r.coverage, -(r.similarity or 0.0), r.job.title.lower(), r.job.id))
    summary.results = results
    return summary


def skill_gap(profile: CandidateProfile, role_scope: bool = True) -> dict:
    """Demand for each REQUIRED skill in the profile owner's relevant postings versus what they have.

    The pool is the postings in the preferred roles (or all postings if none are chosen).
    """
    roles = profile.role_list if role_scope else []
    scope = [JobPosting.user_id == profile.user_id] + ([JobPosting.role_category.in_(roles)] if roles else [])
    n = db.session.scalar(select(db.func.count()).select_from(JobPosting).where(*scope)) or 0
    candidate = set(profile.skill_names)
    items = []
    if n:
        rows = db.session.execute(
            select(Skill.name, Skill.category, db.func.count(JobSkill.job_id))
            .join(JobSkill, JobSkill.skill_id == Skill.id)
            .join(JobPosting, JobPosting.id == JobSkill.job_id)
            .where(*scope, JobSkill.is_optional.is_(False))
            .group_by(Skill.name, Skill.category)
            .order_by(db.func.count(JobSkill.job_id).desc(), Skill.name)
        )
        items = [{"skill": name, "category": category, "count": int(count), "pct": round(100 * count / n, 1),
                  "has": name in candidate} for name, category, count in rows]
    return {"n_jobs": n, "roles": roles, "items": items,
            "missing": [i for i in items if not i["has"]], "strengths": [i for i in items if i["has"]]}
