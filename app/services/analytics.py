"""Analytics computed with Pandas from the rows actually stored in the database, always for ONE user.

Every public function takes a `Filters` object (which carries the user id, so a query can never run
unscoped) and returns plain dicts/lists, including `n_jobs` (the sample size behind the numbers).
Skill statistics count REQUIRED mentions; "nice to have" mentions are reported separately.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

import pandas as pd
from sqlalchemy import func, select

from ..extensions import db
from ..models import JobPosting, JobSkill, Skill
from .taxonomy import EXPERIENCE_ORDER

NOT_SPECIFIED = "Not specified"
SMALL_SAMPLE = 5
SOURCES = ("real", "demo")


@dataclass(frozen=True)
class Filters:
    user_id: int
    role: str | None = None
    location: str | None = None
    experience: str | None = None
    employment: str | None = None
    source: str | None = None  # "real" | "demo" | None (all)

    @classmethod
    def from_args(cls, args, user_id: int) -> "Filters":
        def pick(key):
            return (args.get(key) or "").strip()[:200] or None
        source = pick("source")
        return cls(user_id, pick("role"), pick("location"), pick("experience"), pick("employment"),
                   source if source in SOURCES else None)

    def replace(self, **changes) -> "Filters":
        return Filters(**{**self.__dict__, **changes})

    @property
    def active(self) -> bool:
        return any((self.role, self.location, self.experience, self.employment, self.source))

    def conditions(self) -> list:
        conds = [JobPosting.user_id == self.user_id]
        if self.role:
            conds.append(JobPosting.role_category == self.role)
        if self.location:
            conds.append(JobPosting.location == self.location)
        if self.experience:
            conds.append(JobPosting.experience_level == self.experience)
        if self.employment:
            conds.append(JobPosting.employment_type == self.employment)
        if self.source:
            conds.append(JobPosting.is_demo.is_(self.source == "demo"))
        return conds

    def as_args(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "user_id" and v}

    def describe(self) -> str:
        parts = [p for p in (self.role, self.location, self.experience, self.employment,
                             f"{self.source} data" if self.source else None) if p]
        return ", ".join(parts) if parts else "all postings"


# ---- frames ----------------------------------------------------------------------------------

def jobs_frame(filters: Filters) -> pd.DataFrame:
    stmt = select(
        JobPosting.id, JobPosting.company, JobPosting.role_category, JobPosting.location,
        JobPosting.experience_level, JobPosting.employment_type, JobPosting.posting_date, JobPosting.is_demo,
    ).where(*filters.conditions())
    rows = [tuple(r) for r in db.session.execute(stmt)]
    df = pd.DataFrame(rows, columns=["job_id", "company", "role", "location", "experience", "employment", "posting_date", "is_demo"])
    df["location"] = df["location"].fillna(NOT_SPECIFIED)
    return df


def skills_frame(filters: Filters) -> pd.DataFrame:
    stmt = (
        select(JobSkill.job_id, Skill.name, Skill.category, JobSkill.is_optional)
        .join(Skill, Skill.id == JobSkill.skill_id)
        .join(JobPosting, JobPosting.id == JobSkill.job_id)
        .where(*filters.conditions())
    )
    rows = [tuple(r) for r in db.session.execute(stmt)]
    return pd.DataFrame(rows, columns=["job_id", "skill", "category", "is_optional"])


def _required(skills: pd.DataFrame) -> pd.DataFrame:
    return skills[~skills["is_optional"].astype(bool)] if not skills.empty else skills


def _pct(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0


def _sample_note(n: int) -> str | None:
    if 0 < n < SMALL_SAMPLE:
        return f"Only {n} posting(s) match: treat these percentages as anecdotal, not as a trend."
    return None


def _value_counts(series: pd.Series, total: int, limit: int | None = None, order: list[str] | None = None):
    counts = series.value_counts()
    if order:
        counts = counts.reindex([o for o in order if o in counts.index])
    else:
        counts = counts.sort_values(ascending=False, kind="stable")
    if limit:
        counts = counts.head(limit)
    return [{"name": str(k), "count": int(v), "pct": _pct(int(v), total)} for k, v in counts.items()]


# ---- building blocks -------------------------------------------------------------------------

def top_skills(filters: Filters, limit: int = 15) -> dict:
    jobs, skills = jobs_frame(filters), skills_frame(filters)
    n = len(jobs)
    required = _required(skills)
    items = []
    if not required.empty:
        optional = skills[skills["is_optional"].astype(bool)].groupby("skill").size() if len(skills) > len(required) else pd.Series(dtype=int)
        grouped = (required.groupby(["skill", "category"]).size().reset_index(name="count")
                   .sort_values(["count", "skill"], ascending=[False, True]).head(limit))
        items = [{"skill": r.skill, "category": r.category, "count": int(r.count), "pct": _pct(int(r.count), n),
                  "optional_count": int(optional.get(r.skill, 0))} for r in grouped.itertuples()]
    return {"n_jobs": n, "n_with_skills": int(required["job_id"].nunique()) if not required.empty else 0,
            "items": items, "note": _sample_note(n)}


def skills_by_dimension(dimension: str, filters: Filters, top_skills_n: int = 10, max_groups: int = 6) -> dict:
    """Matrix of required-skill share (% of postings in the group) for the largest groups of `dimension`."""
    column = {"role": "role", "location": "location", "experience": "experience", "employment": "employment"}[dimension]
    jobs, skills = jobs_frame(filters), _required(skills_frame(filters))
    n = len(jobs)
    empty = {"n_jobs": n, "groups": [], "rows": [], "dimension": dimension}
    if jobs.empty or skills.empty:
        return empty
    sizes = jobs.groupby(column).size()
    known = [g for g in sizes.index if g != NOT_SPECIFIED]
    if dimension == "experience":
        groups = [g for g in EXPERIENCE_ORDER if g in known][:max_groups]
    else:
        groups = sorted(known, key=lambda g: (-sizes[g], g))[:max_groups]
    merged = skills.merge(jobs[["job_id", column]], on="job_id")
    merged = merged[merged[column].isin(groups)]
    if merged.empty:
        return empty
    counts = merged.groupby(["skill", column]).size()
    top = merged.groupby("skill").size().sort_values(ascending=False, kind="stable").head(top_skills_n).index
    rows = []
    for skill in top:
        cells = []
        for g in groups:
            c = int(counts.get((skill, g), 0))
            pct = _pct(c, int(sizes[g]))
            cells.append({"count": c, "pct": pct, "level": min(4, int(pct // 20) + (1 if pct > 0 else 0))})
        rows.append({"skill": skill, "cells": cells})
    return {"n_jobs": n, "dimension": dimension, "rows": rows,
            "groups": [{"name": g, "n_jobs": int(sizes[g])} for g in groups]}


def skill_combinations(filters: Filters, limit: int = 15, min_count: int = 2) -> dict:
    jobs, skills = jobs_frame(filters), _required(skills_frame(filters))
    n = len(jobs)
    pair_counts: Counter = Counter()
    if not skills.empty:
        for names in skills.groupby("job_id")["skill"].apply(lambda s: sorted(set(s))):
            pair_counts.update(combinations(names, 2))
    items = [{"pair": f"{a} + {b}", "a": a, "b": b, "count": c, "pct": _pct(c, n)}
             for (a, b), c in pair_counts.most_common() if c >= min_count][:limit]
    return {"n_jobs": n, "items": items, "min_count": min_count}


def compare_roles(role_a: str, role_b: str, filters: Filters, limit: int = 12) -> dict:
    sides = {k: top_skills(filters.replace(role=r), limit=limit) for k, r in (("a", role_a), ("b", role_b))}
    cols = ["skill", "category", "count", "pct"]
    frame_a = pd.DataFrame([{c: i[c] for c in cols} for i in sides["a"]["items"]], columns=cols)
    frame_b = pd.DataFrame([{c: i[c] for c in cols} for i in sides["b"]["items"]], columns=cols)
    merged = frame_a.merge(frame_b, on=["skill", "category"], how="outer", suffixes=("_a", "_b")).fillna(0)
    rows = [{"skill": r.skill, "category": r.category, "pct_a": float(r.pct_a), "pct_b": float(r.pct_b),
             "diff": round(float(r.pct_a) - float(r.pct_b), 1)} for r in merged.itertuples()]
    rows.sort(key=lambda x: -(x["pct_a"] + x["pct_b"]))
    return {"role_a": role_a, "role_b": role_b, "n_a": sides["a"]["n_jobs"], "n_b": sides["b"]["n_jobs"], "rows": rows}


def monthly_trend(filters: Filters) -> dict:
    jobs = jobs_frame(filters)
    dated = jobs.dropna(subset=["posting_date"])
    if dated.empty:
        return {"n_jobs": len(jobs), "n_dated": 0, "labels": [], "values": []}
    counts = pd.to_datetime(dated["posting_date"]).dt.to_period("M").astype(str).value_counts().sort_index()
    return {"n_jobs": len(jobs), "n_dated": len(dated), "labels": list(counts.index), "values": [int(v) for v in counts.values]}


def distributions(filters: Filters) -> dict:
    jobs = jobs_frame(filters)
    n = len(jobs)
    known_loc = jobs[jobs["location"] != NOT_SPECIFIED]
    return {
        "n_jobs": n,
        "roles": _value_counts(jobs["role"], n, limit=10),
        "locations": _value_counts(known_loc["location"], n, limit=10),
        "locations_unknown": int(n - len(known_loc)),
        "experience": _value_counts(jobs["experience"], n, order=EXPERIENCE_ORDER),
        "employment": _value_counts(jobs["employment"], n),
    }


def overview(filters: Filters) -> dict:
    """Everything the dashboard needs for the (optionally filtered) dataset."""
    jobs = jobs_frame(filters)
    n = len(jobs)
    demo = int(jobs["is_demo"].sum()) if n else 0
    dist = distributions(filters)
    skills = top_skills(filters, limit=10)
    all_skills = _required(skills_frame(filters))
    return {
        "total_jobs": n,
        "unique_companies": int(jobs["company"].str.lower().nunique()) if n else 0,
        "distinct_skills": int(all_skills["skill"].nunique()) if not all_skills.empty else 0,
        "demo_jobs": demo, "real_jobs": n - demo, "is_all_demo": n > 0 and demo == n, "is_mixed": 0 < demo < n,
        "skills": skills, "with_skills": skills["n_with_skills"],
        "roles": dist["roles"], "locations": dist["locations"], "locations_unknown": dist["locations_unknown"],
        "experience": dist["experience"], "employment": dist["employment"], "trend": monthly_trend(filters),
    }


def filter_options(user_id: int) -> dict:
    """Distinct values (with counts) for filter dropdowns, for one user."""
    def counted(column):
        stmt = (select(column, func.count()).where(JobPosting.user_id == user_id, column.is_not(None))
                .group_by(column).order_by(func.count().desc(), column))
        return [(v, c) for v, c in db.session.execute(stmt) if v]
    levels = dict(counted(JobPosting.experience_level))
    return {
        "roles": counted(JobPosting.role_category),
        "locations": counted(JobPosting.location),
        "employment": counted(JobPosting.employment_type),
        "experience": [(lvl, levels[lvl]) for lvl in EXPERIENCE_ORDER if lvl in levels],
    }
