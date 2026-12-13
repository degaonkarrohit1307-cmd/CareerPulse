import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import JobApplication
from .conftest import api_token, bearer


@pytest.fixture()
def tok(app, uid):
    return bearer(api_token(app, uid))


@pytest.fixture()
def tok2(app, uid2):
    return bearer(api_token(app, uid2))


def test_authentication_required_and_session_cookie_not_enough(client, anon):
    assert anon.get("/api/v1/jobs").status_code == 401
    r = client.get("/api/v1/jobs")                 # logged-in browser session, but no bearer token
    assert r.status_code == 401 and r.headers["WWW-Authenticate"] == "Bearer" and r.get_json()["error"] == "unauthorized"
    assert client.get("/api/v1/jobs", headers=bearer("cp_wrong")).status_code == 401
    assert client.get("/api/v1/jobs", headers={"Authorization": "Basic abc"}).status_code == 401


def test_token_lifecycle_via_account_page(app, client):
    r = client.post("/account/token")
    assert r.status_code == 200 and b"cp_" in r.data
    import re
    token = re.search(rb"cp_[A-Za-z0-9_\-]+", r.data).group(0).decode()
    assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 200
    client.post("/account/token/revoke")
    assert client.get("/api/v1/jobs", headers=bearer(token)).status_code == 401


def test_job_listing_filters_pagination_and_detail(client, tok, demo):
    r = client.get("/api/v1/jobs?per_page=5&page=2", headers=tok).get_json()
    assert r["total"] == 40 and r["pages"] == 8 and r["page"] == 2 and len(r["items"]) == 5
    assert client.get("/api/v1/jobs?per_page=9999", headers=tok).get_json()["per_page"] == 100
    assert client.get("/api/v1/jobs?per_page=abc&page=zz", headers=tok).status_code == 200
    da = client.get("/api/v1/jobs?role=Data+Analyst&skill=SQL", headers=tok).get_json()
    assert da["total"] > 0 and all(j["role_category"] == "Data Analyst" and "SQL" in j["skills"] for j in da["items"])
    one = client.get(f"/api/v1/jobs/{r['items'][0]['id']}", headers=tok)
    body = one.get_json()
    assert one.status_code == 200 and body["description"] and body["skill_details"] and body["is_demo"] is True
    assert client.get("/api/v1/jobs/999999", headers=tok).status_code == 404


def test_skill_analytics_endpoint(client, tok, demo):
    r = client.get("/api/v1/analytics/skills?limit=3&role=Data+Analyst&combinations=1", headers=tok)
    d = r.get_json()
    assert r.status_code == 200 and len(d["items"]) == 3 and d["n_jobs"] > 0 and d["filters"] == {"role": "Data Analyst"} and "combinations" in d
    assert client.get("/api/v1/analytics/skills?limit=x", headers=tok).status_code == 400


def test_profile_and_matches(client, tok, demo):
    assert client.get("/api/v1/profile", headers=tok).status_code == 404
    assert client.get("/api/v1/matches", headers=tok).status_code == 409
    assert client.put("/api/v1/profile", headers=tok, json={"skills": []}).status_code == 422
    assert client.put("/api/v1/profile", headers=tok, data="not json").status_code == 400
    r = client.put("/api/v1/profile", headers=tok, json={"skills": ["Python", "SQL", "kubeflow"], "preferred_roles": ["Data Analyst"], "experience_level": "Entry Level"})
    assert r.status_code == 200 and r.get_json()["custom_skills"] == ["Kubeflow"]
    assert client.get("/api/v1/profile", headers=tok).get_json()["skills"] == ["Kubeflow", "Python", "SQL"]
    m = client.get("/api/v1/matches?per_page=3", headers=tok).get_json()
    assert len(m["items"]) == 3 and m["items"][0]["skill_coverage_pct"] >= m["items"][1]["skill_coverage_pct"]
    first = m["items"][0]
    assert {"text_similarity_pct", "matched_skills", "missing_skills", "explanation"} <= set(first) and "hiring" in m["meta"]["note"]


def test_applications_crud_with_validation_and_codes(client, app, tok, uid):
    assert client.post("/api/v1/applications", headers=tok, json={"company": "Acme"}).status_code == 422
    bad = client.post("/api/v1/applications", headers=tok, json={"company": "A", "job_title": "B", "status": "Nope"})
    assert bad.status_code == 422 and "status" in bad.get_json()["details"]
    r = client.post("/api/v1/applications", headers=tok, json={"company": "Acme", "job_title": "Analyst", "status": "Applied", "follow_up_date": "2026-05-01"})
    assert r.status_code == 201 and r.headers["Location"].endswith(f"/api/v1/applications/{r.get_json()['id']}")
    aid = r.get_json()["id"]
    assert client.get(f"/api/v1/applications/{aid}", headers=tok).get_json()["follow_up_date"] == "2026-05-01"
    p = client.patch(f"/api/v1/applications/{aid}", headers=tok, json={"status": "Interview"})
    assert p.status_code == 200 and p.get_json()["status"] == "Interview" and p.get_json()["company"] == "Acme"
    assert client.patch(f"/api/v1/applications/{aid}", headers=tok, json={"job_url": "javascript:x"}).status_code == 422
    lst = client.get("/api/v1/applications?status=Interview&q=acme&sort=company", headers=tok).get_json()
    assert lst["total"] == 1 and lst["items"][0]["id"] == aid
    assert client.delete(f"/api/v1/applications/{aid}", headers=tok).status_code == 204
    assert client.get(f"/api/v1/applications/{aid}", headers=tok).status_code == 404
    assert client.post("/api/v1/applications", headers=tok, data="x").status_code == 400


def test_api_is_isolated_between_users(app, client, tok, tok2, uid, demo):
    created = client.post("/api/v1/applications", headers=tok, json={"company": "Mine", "job_title": "Role"}).get_json()
    job_id = client.get("/api/v1/jobs", headers=tok).get_json()["items"][0]["id"]
    assert client.get(f"/api/v1/jobs/{job_id}", headers=tok2).status_code == 404
    assert client.get("/api/v1/jobs", headers=tok2).get_json()["total"] == 0
    assert client.get("/api/v1/analytics/skills", headers=tok2).get_json()["n_jobs"] == 0
    assert client.get("/api/v1/applications", headers=tok2).get_json()["total"] == 0
    url = f"/api/v1/applications/{created['id']}"
    assert client.get(url, headers=tok2).status_code == 404
    assert client.patch(url, headers=tok2, json={"status": "Rejected"}).status_code == 404
    assert client.delete(url, headers=tok2).status_code == 404
    with app.app_context():
        assert db.session.get(JobApplication, created["id"]).status == "Wishlist"


def test_api_errors_are_json(client, tok):
    r = client.get("/api/v1/nope", headers=tok)
    assert r.status_code == 404 and r.is_json and r.get_json()["error"] == "not_found"
    assert client.post("/api/v1/jobs", headers=tok).status_code == 405 and client.post("/api/v1/jobs", headers=tok).is_json
