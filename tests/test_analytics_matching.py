import pytest

from app.services import analytics, matching
from app.services.analytics import Filters
from app.services.csv_import import analyse_csv, commit_import
from .conftest import make_csv

ROWS = [
    "Data Analyst,Alpha,Pune,Python SQL and Tableau needed.,,Entry Level,Full-time,,2026-01-10,",
    "Senior Data Analyst,Beta,Pune,Python SQL and Power BI. Nice to have: Docker.,,Senior,Contract,,2026-01-20,",
    "Data Scientist,Gamma,Mumbai,Python scikit-learn and SQL for machine learning.,,Mid Level,Full-time,,2026-02-05,",
    "Backend Developer,Delta,Remote,Flask Python and Docker.,,Mid Level,Full-time,,not-a-date,",
    "Mystery Role,Eps,,No skills mentioned at all.,,,,,,",
]


@pytest.fixture()
def data(ctx, uid):
    commit_import(analyse_csv(make_csv(*ROWS), "t.csv", uid), uid)
    return uid


def F(uid, **kw):
    return Filters(uid, **kw)


def test_overview_counts_come_from_database(data):
    o = analytics.overview(F(data))
    assert (o["total_jobs"], o["unique_companies"], o["real_jobs"], o["demo_jobs"]) == (5, 5, 5, 0)
    assert o["trend"]["labels"] == ["2026-01", "2026-02"] and o["trend"]["n_dated"] == 3 and o["locations_unknown"] == 1
    assert {e["name"]: e["count"] for e in o["employment"]}["Full-time"] == 3


def test_empty_database_is_safe(ctx, uid):
    o = analytics.overview(F(uid))
    assert o["total_jobs"] == 0 and o["skills"]["items"] == [] and o["trend"]["labels"] == [] and o["employment"] == []
    assert analytics.skills_by_dimension("role", F(uid))["rows"] == [] and analytics.skill_combinations(F(uid))["items"] == []


def test_top_skills_required_only_with_optional_counts(data):
    top = analytics.top_skills(F(data))
    by = {i["skill"]: i for i in top["items"]}
    assert top["n_jobs"] == 5 and top["n_with_skills"] == 4
    assert by["Python"]["count"] == 4 and by["Python"]["pct"] == 80.0 and by["SQL"]["count"] == 3
    assert by["Docker"]["count"] == 1 and by["Docker"]["optional_count"] == 1       # Delta requires it, Beta lists it as nice-to-have


def test_filters_change_sample_size(data):
    top = analytics.top_skills(F(data, role="Data Analyst"))
    assert top["n_jobs"] == 2 and top["note"] and "anecdotal" in top["note"]
    assert analytics.top_skills(F(data, location="Pune"))["n_jobs"] == 2
    assert analytics.top_skills(F(data, experience="Senior"))["n_jobs"] == 1
    assert analytics.top_skills(F(data, employment="Contract"))["n_jobs"] == 1
    assert analytics.top_skills(F(data, source="demo"))["n_jobs"] == 0 and analytics.top_skills(F(data, source="real"))["n_jobs"] == 5


def test_data_of_other_users_is_never_counted(data, uid2):
    assert analytics.overview(F(uid2))["total_jobs"] == 0
    assert analytics.filter_options(uid2) == {"roles": [], "locations": [], "employment": [], "experience": []}


def test_skills_by_dimension_and_combinations_and_compare(data):
    m = analytics.skills_by_dimension("role", F(data))
    sql = next(r for r in m["rows"] if r["skill"] == "SQL")
    cell = dict(zip([g["name"] for g in m["groups"]], sql["cells"]))
    assert cell["Data Analyst"]["pct"] == 100.0 and cell["Backend Developer"]["pct"] == 0.0
    assert analytics.skills_by_dimension("employment", F(data))["groups"]
    pairs = {c["pair"]: c["count"] for c in analytics.skill_combinations(F(data))["items"]}
    assert pairs["Python + SQL"] == 3 and all(c >= 2 for c in pairs.values())
    row = {r["skill"]: r for r in analytics.compare_roles("Data Analyst", "Backend Developer", F(data))["rows"]}["SQL"]
    assert (row["pct_a"], row["pct_b"], row["diff"]) == (100.0, 0.0, 100.0)


# ---------- matching ----------
def profile(uid, skills, roles=(), location=None, level="Not specified"):
    return matching.save_profile(uid, name="T", skills_raw=skills, roles=list(roles), location=location, experience=level)[0]


def test_parse_skill_input_aliases_and_custom(ctx):
    assert matching.parse_skill_input("sklearn, python, Python, Kubeflow ,, power bi") == (["Scikit-learn", "Python", "Power BI"], ["Kubeflow"])


def test_coverage_matched_and_missing(data):
    summary = matching.rank_jobs(profile(data, "Python, SQL, Tableau"))
    assert summary.considered == 4 and summary.skipped_no_skills == 1
    top = summary.results[0]
    assert top.coverage == 1.0 and top.missing == [] and top.job.company == "Alpha"
    delta = {r.job.company: r for r in summary.results}["Delta"]
    assert delta.matched == ["Python"] and set(delta.missing) == {"Docker", "Flask"} and delta.coverage == pytest.approx(1 / 3)
    assert "Missing:" in delta.explanation and "Skill coverage 33.3%" in delta.explanation


def test_optional_skills_do_not_change_coverage(data):
    beta = {r.job.company: r for r in matching.rank_jobs(profile(data, "Python, SQL, Power BI")).results}["Beta"]
    assert beta.coverage == 1.0 and beta.optional == ["Docker"] and beta.optional_matched == []
    assert "Nice-to-have" in beta.explanation
    beta2 = {r.job.company: r for r in matching.rank_jobs(profile(data, "Python, SQL, Power BI, Docker")).results}["Beta"]
    assert beta2.coverage == 1.0 and beta2.optional_matched == ["Docker"]


def test_scores_are_separate_and_ranked_by_coverage(data):
    results = matching.rank_jobs(profile(data, "Python, SQL, Tableau")).results
    cov = [r.coverage for r in results]
    assert cov == sorted(cov, reverse=True) and all(0.0 <= r.similarity <= 1.0 for r in results)


def test_empty_profile_and_no_postings_are_handled(ctx, uid, data):
    from app.models import CandidateProfile
    from app.extensions import db
    empty = CandidateProfile(user_id=uid); db.session.add(empty); db.session.commit()
    s = matching.rank_jobs(empty)
    assert s.empty_profile and s.results == []


def test_no_postings_and_postings_without_description_or_skills(ctx, uid):
    assert matching.rank_jobs(profile(uid, "Python")).results == []
    commit_import(analyse_csv(make_csv("Dev,Co,,,Python,,,,,", "Writer,Co2,,Just prose here.,,,,,,"), "t.csv", uid), uid)
    s = matching.rank_jobs(profile(uid, "Python"))
    assert s.skipped_no_skills == 1 and len(s.results) == 1
    r = s.results[0]
    assert r.similarity is None and r.similarity_pct is None and "no description" in r.explanation


def test_preference_flags_and_filter(data):
    p = profile(data, "Python", roles=["Data Scientist"], location="mumbai", level="Mid Level")
    gamma = next(r for r in matching.rank_jobs(p).results if r.job.company == "Gamma")
    assert gamma.role_match and gamma.location_match and gamma.experience_match
    filtered = matching.rank_jobs(p, only_preferences=True)
    assert [r.job.company for r in filtered.results] == ["Gamma"] and filtered.filtered_out == 3


def test_skill_gap_scopes_to_preferred_roles_and_required_only(data):
    gap = matching.skill_gap(profile(data, "Python", roles=["Data Analyst"]))
    missing = {i["skill"] for i in gap["missing"]}
    assert gap["n_jobs"] == 2 and "SQL" in missing and "Python" not in missing and "Docker" not in missing   # Docker is optional there


def test_matching_never_uses_other_users_postings(data, uid2):
    p2 = profile(uid2, "Python, SQL")
    s = matching.rank_jobs(p2)
    assert s.total_jobs == 0 and s.results == [] and matching.skill_gap(p2)["n_jobs"] == 0


def test_unknown_skill_matches_unknown_listed_skill(ctx, uid):
    commit_import(analyse_csv(make_csv("Platform Dev,Co,,desc,Kubeflow; Python,,,,,"), "t.csv", uid), uid)
    r = matching.rank_jobs(profile(uid, "kubeflow")).results[0]
    assert "Kubeflow" in r.matched and "Python" in r.missing


def test_matcher_route_flow(client, app, uid):
    with app.app_context():
        commit_import(analyse_csv(make_csv(*ROWS), "t.csv", uid), uid)
    assert b"Create your profile" in client.get("/matcher").data
    bad = client.post("/matcher", data={"skills": "", "experience": "Not specified"})
    assert bad.status_code == 400 and b"Enter at least one skill" in bad.data
    ok = client.post("/matcher", data={"skills": "Python, SQL", "roles": ["Data Analyst"], "experience": "Not specified"}, follow_redirects=True)
    assert ok.status_code == 200 and b"Skill coverage" in ok.data and b"Why this score?" in ok.data and b"hiring probability" in ok.data
