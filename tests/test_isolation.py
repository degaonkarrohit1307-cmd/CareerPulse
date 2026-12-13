"""Users must never see or change each other's data (HTML routes, exports, uploads)."""
import re

from sqlalchemy import select

from app.extensions import db
from app.models import CandidateProfile, JobApplication, JobPosting
from .conftest import make_csv, upload

ROW = "Secret Role,SecretCo,Pune,Python SQL,,,,,2026-01-01,"


def seed_owner(app, uid):
    from app.services.csv_import import analyse_csv, commit_import
    with app.app_context():
        commit_import(analyse_csv(make_csv(ROW), "t.csv", uid), uid)
        app_row = JobApplication(user_id=uid, company="OwnerCo", job_title="OwnerRole", status="Applied", notes="private-note")
        db.session.add(app_row); db.session.commit()
        job_id = db.session.scalar(select(JobPosting.id))
        return job_id, app_row.id


def test_other_user_cannot_view_job_or_application(app, uid, uid2, client, client2):
    job_id, app_id = seed_owner(app, uid)
    assert client.get(f"/jobs/{job_id}").status_code == 200
    assert client2.get(f"/jobs/{job_id}").status_code == 404
    assert client2.post(f"/jobs/{job_id}/track").status_code == 404
    for method, url in (("get", f"/applications/{app_id}/edit"), ("post", f"/applications/{app_id}/edit"),
                        ("post", f"/applications/{app_id}/delete"), ("post", f"/applications/{app_id}/status")):
        assert getattr(client2, method)(url, data={"company": "x", "job_title": "y", "status": "Applied"}).status_code == 404
    with app.app_context():
        assert db.session.get(JobApplication, app_id).company == "OwnerCo"


def test_lists_and_dashboards_show_only_own_records(app, uid, client, client2):
    seed_owner(app, uid)
    for url in ("/jobs", "/applications", "/", "/skills", "/matcher", "/reports/applications", "/reports/skill-demand", "/reports/locations"):
        html = client2.get(url).get_data(as_text=True)
        assert "SecretCo" not in html and "OwnerCo" not in html and "private-note" not in html
    assert b"SecretCo" in client.get("/jobs").data and b"OwnerCo" in client.get("/applications").data


def test_exports_only_contain_own_data(app, uid, client, client2):
    seed_owner(app, uid)
    assert "OwnerCo" in client.get("/reports/applications.csv").get_data(as_text=True)
    other = client2.get("/reports/applications.csv").get_data(as_text=True)
    assert "OwnerCo" not in other and other.count("\n") == 1
    assert client2.get("/reports/skill-demand.csv").get_data(as_text=True).count("\n") == 1
    assert client2.get("/reports/skill-demand.csv?source=demo&role=Other").get_data(as_text=True).count("\n") == 1


def test_destructive_actions_only_affect_own_data(app, uid, client, client2, demo):
    seed_owner(app, uid)
    client2.post("/settings/demo/load")                          # other user loads their own demo set
    client2.post("/settings/clear", data={"confirm": "DELETE"})   # ...and wipes it
    with app.app_context():
        assert db.session.query(JobPosting).filter_by(user_id=uid).count() == 41
    client.post("/settings/demo/remove")
    with app.app_context():
        assert db.session.query(JobPosting).filter_by(user_id=uid).count() == 1


def test_profiles_are_per_user(app, uid, uid2, client, client2):
    client.post("/matcher", data={"skills": "Python, SQL", "experience": "Senior"})
    assert b"Python, SQL" in client.get("/matcher").data or b"Python" in client.get("/matcher").data
    assert b"Python" not in client2.get("/matcher").data.split(b"Create your profile")[-1][:400]
    client2.post("/matcher", data={"skills": "Java", "experience": "Not specified"})
    with app.app_context():
        profiles = {p.user_id: p.skill_names for p in db.session.scalars(select(CandidateProfile))}
    assert profiles == {uid: ["Python", "SQL"], uid2: ["Java"]}


def test_staged_upload_cannot_be_confirmed_by_another_user(app, client, client2):
    r = upload(client, make_csv(ROW))
    token = re.search(rb'name="token" value="([0-9a-f]{32})"', r.data).group(1).decode()
    other = client2.post("/settings/import/confirm", data={"token": token, "filename": "x.csv"}, follow_redirects=True)
    assert b"expired" in other.data
    with app.app_context():
        assert db.session.query(JobPosting).count() == 0
    assert client.post("/settings/import/confirm", data={"token": token, "filename": "x.csv"}).status_code == 302


def test_same_csv_can_be_imported_by_two_users(app, client, client2):
    for c in (client, client2):
        token = re.search(rb'name="token" value="([0-9a-f]{32})"', upload(c, make_csv(ROW)).data).group(1).decode()
        assert c.post("/settings/import/confirm", data={"token": token, "filename": "x.csv"}).status_code == 302
    with app.app_context():
        assert db.session.query(JobPosting).count() == 2


def test_reextract_only_touches_own_postings(app, uid, uid2, client, client2):
    seed_owner(app, uid)
    from app.models import JobSkill
    with app.app_context():
        before = db.session.query(JobSkill).count()
    assert client2.post("/settings/reextract").status_code == 302
    with app.app_context():
        assert db.session.query(JobSkill).count() == before
