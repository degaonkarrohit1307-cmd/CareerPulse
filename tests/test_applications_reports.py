from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import JobApplication, JobPosting
from app.services import applications as svc
from .conftest import make_csv


def new_app(client, **over):
    data = {"company": "Acme", "job_title": "Analyst", "status": "Applied", "application_date": "2026-01-05",
            "follow_up_date": "2026-01-12", "job_url": "https://example.com/j", "notes": "hello"}
    data.update(over)
    return client.post("/applications/new", data=data)


def test_create_edit_status_delete_application(client, app, uid):
    assert new_app(client).status_code == 302
    with app.app_context():
        a = db.session.scalars(select(JobApplication)).one()
        aid = a.id
        assert (a.company, a.status, a.follow_up_date, a.user_id) == ("Acme", "Applied", date(2026, 1, 12), uid)
    assert client.post(f"/applications/{aid}/edit", data={"company": "Acme", "job_title": "Analyst II", "status": "Interview"}).status_code == 302
    assert client.post(f"/applications/{aid}/status", data={"status": "Offered"}).status_code == 302
    assert client.post(f"/applications/{aid}/status", data={"status": "Nope"}).status_code == 400
    with app.app_context():
        a = db.session.get(JobApplication, aid)
        assert (a.job_title, a.status) == ("Analyst II", "Offered")
    assert client.post(f"/applications/{aid}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(JobApplication, aid) is None


@pytest.mark.parametrize("over,msg", [({"company": ""}, b"Company is required"), ({"job_title": ""}, b"Job title is required"),
                                       ({"status": "Nope"}, b"Not a valid choice"), ({"job_url": "javascript:alert(1)"}, b"http://"),
                                       ({"follow_up_date": "2025-12-01"}, b"earlier than the application date"), ({"application_date": "not-a-date"}, b"Not a valid date")])
def test_application_validation(client, over, msg):
    r = new_app(client, **over)
    assert r.status_code == 400 and msg in r.data


def test_search_filter_sort_and_pagination(client, app):
    for company, status, follow in (("Zeta", "Applied", "2026-03-01"), ("Alpha", "Rejected", "2026-01-01"), ("Mid", "Applied", "")):
        new_app(client, company=company, status=status, follow_up_date=follow, application_date="2025-12-01", notes=f"note-{company}")
    names = lambda html: [n for n in ("Zeta", "Alpha", "Mid") if f">{n}</div>".encode() in html]
    assert names(client.get("/applications?status=Rejected").data) == ["Alpha"]
    assert names(client.get("/applications?q=note-mid").data) == ["Mid"]
    html = client.get("/applications?sort=company&dir=asc").data
    assert html.index(b">Alpha</div>") < html.index(b">Mid</div>") < html.index(b">Zeta</div>")
    html = client.get("/applications?sort=company&dir=desc").data
    assert html.index(b">Zeta</div>") < html.index(b">Alpha</div>")
    assert client.get("/applications?sort=evil;drop&page=abc&status=bogus").status_code == 200
    app.config["PAGE_SIZE"] = 2
    assert b"Page 1 of 2" in client.get("/applications").data


def test_overdue_and_due_soon_counts_and_lists(ctx, uid):
    today = date(2026, 6, 10)
    db.session.add_all([JobApplication(user_id=uid, company=c, job_title="x", status=s, follow_up_date=today + timedelta(days=d))
                        for c, s, d in (("a", "Applied", -1), ("b", "Rejected", -1), ("c", "Interview", 3), ("d", "Wishlist", 30))])
    db.session.commit()
    s = svc.summary(uid, today)
    assert s["overdue"] == 1 and s["due_soon"] == 1 and [a.company for a in s["overdue_items"]] == ["a"] and [a.company for a in s["upcoming_items"]] == ["c"]
    assert s["total"] == 4


def test_summary_counts_regression_no_result_row_errors(ctx, uid):
    """Regression: summaries once failed with SQLAlchemy ChunkedIteratorResult errors (dict(result))."""
    assert svc.summary(uid)["total"] == 0
    from app.services import analytics
    assert analytics.filter_options(uid)["roles"] == []


def test_track_job_from_posting(client, app, uid, demo):
    assert client.post("/jobs/1/track").status_code == 302
    with app.app_context():
        a = db.session.scalars(select(JobApplication)).one()
        assert a.status == "Wishlist" and a.job_posting_id == 1 and a.user_id == uid
    assert client.post("/jobs/1/track").status_code == 302
    with app.app_context():
        assert db.session.query(JobApplication).count() == 1


# ---------- demo data, pages, reports ----------
def test_demo_data_is_labelled_loaded_once_and_removable(app, uid):
    from app.services.data_loader import load_demo_data, remove_demo_data
    with app.app_context():
        assert load_demo_data(uid) == {"imported": 40, "duplicates": 0, "invalid": 0}
        assert load_demo_data(uid)["imported"] == 0
        jobs = db.session.scalars(select(JobPosting)).all()
        assert all(j.is_demo and j.user_id == uid and "SYNTHETIC DEMO POSTING" in j.description for j in jobs)
        assert remove_demo_data(uid) == 40 and db.session.query(JobPosting).count() == 0


def test_demo_negation_and_optional_present(client, app, uid, demo):
    with app.app_context():
        jobs = db.session.scalars(select(JobPosting).where(JobPosting.description.like("%does not use JavaScript%"))).all()
        assert jobs and all("JavaScript" not in j.skill_names for j in jobs)
        assert db.session.query(db.func.count()).select_from(JobPosting).scalar() == 40


@pytest.mark.parametrize("url", ["/", "/jobs", "/jobs/1", "/skills", "/matcher", "/applications", "/applications/new", "/reports", "/settings", "/account",
                                 "/jobs?q=%25_&page=999", "/jobs?page=abc", "/?source=demo", "/?source=real", "/skills?employment=Contract&source=demo",
                                 "/reports/skill-demand?role=Data+Analyst", "/reports/applications?status=Applied"])
def test_pages_render_with_demo_data(client, demo, url):
    assert client.get(url).status_code == 200


def test_dashboard_labels_demo_data_and_empty_state(client, app, uid):
    assert b"No job postings yet" in client.get("/").data
    from app.services.data_loader import load_demo_data
    with app.app_context():
        load_demo_data(uid)
    html = client.get("/").data
    assert b"Demonstration data" in html and b"not real hiring trends" in html and b"Employment types" in html
    assert b"No postings match these filters" in client.get("/?source=real").data


def test_unknown_routes_and_methods(client):
    assert client.get("/nope").status_code == 404 and client.get("/jobs/424242").status_code == 404
    assert client.get("/reports/not-a-report").status_code == 404 and client.get("/settings/demo/load").status_code == 405


def test_user_content_is_escaped(client, app, uid):
    from app.services.csv_import import analyse_csv, commit_import
    with app.app_context():
        commit_import(analyse_csv(make_csv('<script>alert(1)</script>,<b>Co</b>,,"<img src=x onerror=alert(1)>",,,,,,'), "x.csv", uid), uid)
    for url in ("/jobs", "/jobs/1"):
        html = client.get(url).data
        assert b"<script>alert(1)" not in html and b"<img src=x" not in html and b"&lt;script&gt;" in html


def test_security_headers(client):
    h = client.get("/").headers
    assert h["X-Content-Type-Options"] == "nosniff" and "script-src 'self'" in h["Content-Security-Policy"] and h["X-Frame-Options"] == "DENY"


def test_reports_csv_downloads_respect_filters(client, demo):
    for slug in ("skill-demand", "job-roles", "locations", "skill-gap", "applications"):
        r = client.get(f"/reports/{slug}.csv")
        assert r.status_code == 200 and r.mimetype == "text/csv" and "attachment" in r.headers["Content-Disposition"]
    all_rows = client.get("/reports/skill-demand.csv").get_data(as_text=True).splitlines()
    filtered = client.get("/reports/skill-demand.csv?role=Data+Analyst").get_data(as_text=True).splitlines()
    assert all_rows[0].startswith("Skill,Category,Postings requiring skill") and filtered != all_rows
    roles = client.get("/reports/job-roles.csv?source=demo").get_data(as_text=True)
    assert "Data Analyst" in roles and client.get("/reports/job-roles.csv?source=real").get_data(as_text=True).count("\n") == 1


def test_report_numbers_match_analytics(client, app, uid, demo):
    from app.services import analytics
    with app.app_context():
        top = analytics.top_skills(analytics.Filters(uid), limit=500)["items"]
    rows = client.get("/reports/skill-demand.csv").get_data(as_text=True).splitlines()[1:]
    assert len(rows) == len(top) and rows[0].split(",")[0] == top[0]["skill"] and int(rows[0].split(",")[2]) == top[0]["count"]


def test_applications_report_respects_filters_and_formula_injection(client, app, uid):
    new_app(client, company='=HYPERLINK("x")', job_title="+cmd", status="Applied")
    new_app(client, company="Plain", job_title="Dev", status="Rejected")
    text = client.get("/reports/applications.csv").get_data(as_text=True)
    assert "'=HYPERLINK" in text and "'+cmd" in text
    only = client.get("/reports/applications.csv?status=Rejected").get_data(as_text=True)
    assert "Plain" in only and "HYPERLINK" not in only
    assert "Plain" not in client.get("/reports/applications.csv?q=cmd").get_data(as_text=True)


def test_skill_gap_report_needs_profile_then_works(client, demo):
    assert "Create a candidate profile" in client.get("/reports/skill-gap").get_data(as_text=True)
    client.post("/matcher", data={"skills": "Python", "experience": "Not specified"})
    csv = client.get("/reports/skill-gap.csv").get_data(as_text=True)
    assert "Python" in csv and ",Yes" in csv and ",No" in csv


def test_clear_all_requires_confirmation(client, app, uid, demo):
    assert client.post("/settings/clear", data={"confirm": "no"}).status_code == 400
    assert client.post("/settings/clear", data={"confirm": "DELETE"}).status_code == 302
    with app.app_context():
        assert db.session.query(JobPosting).count() == 0
