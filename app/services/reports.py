"""Report builders. Each returns a Report used by the HTML view, the CSV download and (indirectly) the API.

All reports are scoped to one user and honour the same filters as the pages they mirror.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from ..extensions import db
from ..utils.text import csv_safe
from . import analytics
from . import applications as app_service
from .matching import get_profile, skill_gap

REPORT_SLUGS = {
    "skill-demand": ("Skill demand", "How often each skill is required across your imported postings."),
    "job-roles": ("Job roles", "Posting counts and top skills for each job category."),
    "locations": ("Locations", "Where your imported postings are located."),
    "skill-gap": ("Candidate skill gap", "Your skills versus demand in your preferred roles."),
    "applications": ("Application tracking", "Your tracked applications with status and follow-up dates."),
}
JOB_FILTERED = ("skill-demand", "job-roles", "locations")


@dataclass
class Report:
    slug: str
    title: str
    columns: list[str]
    rows: list[list]
    notes: list[str] = field(default_factory=list)


def build(slug: str, user_id: int, args) -> Report | None:
    """`args` is a mapping (request.args or a dict) holding the active filters."""
    filters = analytics.Filters.from_args(args, user_id)
    builder = {"skill-demand": _skill_demand, "job-roles": _job_roles, "locations": _locations,
               "skill-gap": _skill_gap, "applications": _applications}.get(slug)
    return builder(filters, args) if builder else None


def _skill_demand(filters, _args):
    data = analytics.top_skills(filters, limit=500)
    n = data["n_jobs"]
    rows = [[i["skill"], i["category"], i["count"], i["pct"], i["optional_count"], n] for i in data["items"]]
    return Report("skill-demand", "Skill demand report",
                  ["Skill", "Category", "Postings requiring skill", "% of postings", "Postings listing it as nice-to-have", "Postings analysed"],
                  rows, [f"Calculated from {n} posting(s): {filters.describe()}."])


def _job_roles(filters, _args):
    jobs, skills = analytics.jobs_frame(filters), analytics._required(analytics.skills_frame(filters))
    n = len(jobs)
    rows = []
    if n:
        merged = skills.merge(jobs[["job_id", "role"]], on="job_id") if not skills.empty else None
        for role, count in jobs.groupby("role").size().sort_values(ascending=False, kind="stable").items():
            top = ""
            if merged is not None:
                best = merged[merged["role"] == role].groupby("skill").size().sort_values(ascending=False, kind="stable").head(5)
                top = ", ".join(best.index)
            rows.append([role, int(count), round(100 * count / n, 1), top])
    return Report("job-roles", "Job role report", ["Role category", "Postings", "% of postings", "Top 5 required skills"], rows,
                  [f"Calculated from {n} posting(s): {filters.describe()}. Roles are assigned from job titles by keyword rules."])


def _locations(filters, _args):
    jobs = analytics.jobs_frame(filters)
    n = len(jobs)
    rows = []
    if n:
        for loc, count in jobs.groupby("location").size().sort_values(ascending=False, kind="stable").items():
            rows.append([loc, int(count), round(100 * count / n, 1)])
    return Report("locations", "Location report", ["Location", "Postings", "% of postings"], rows,
                  [f"Calculated from {n} posting(s): {filters.describe()}. 'Not specified' means the CSV had no location."])


def _skill_gap(filters, _args):
    cols = ["Skill", "Category", "Postings requiring skill", "% of postings", "You have it"]
    profile = get_profile(filters.user_id)
    if profile is None or not profile.skill_names:
        return Report("skill-gap", "Candidate skill-gap report", cols, [], ["Create a candidate profile with at least one skill in Career Matcher first."])
    gap = skill_gap(profile)
    rows = [[i["skill"], i["category"], i["count"], i["pct"], "Yes" if i["has"] else "No"] for i in gap["items"]]
    scope = ", ".join(gap["roles"]) if gap["roles"] else "all roles"
    return Report("skill-gap", "Candidate skill-gap report", cols, rows,
                  [f"Pool: {gap['n_jobs']} posting(s) in {scope}. This is a demand comparison, not a hiring prediction."])


def _applications(filters, args):
    status, q = (args.get("status") or "").strip(), (args.get("q") or "").strip()
    sort, direction = args.get("sort") or app_service.DEFAULT_SORT, args.get("dir") or "asc"
    apps = db.session.scalars(app_service.build_query(filters.user_id, status=status, q=q, sort=sort, direction=direction)).all()
    rows = [[a.company, a.job_title, a.status, a.application_date or "", a.follow_up_date or "", a.job_url or "", a.notes or ""] for a in apps]
    desc = ", ".join(p for p in (status, f"search '{q}'" if q else "") if p) or "all applications"
    return Report("applications", "Application tracking report",
                  ["Company", "Job title", "Status", "Application date", "Next follow-up", "Job URL", "Notes"], rows,
                  [f"{len(apps)} application(s): {desc}."])


def to_csv(report: Report) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(report.columns)
    for row in report.rows:
        writer.writerow([csv_safe(cell) for cell in row])
    return buffer.getvalue()
