import re

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import ImportBatch, JobPosting
from app.services.csv_import import CsvError, analyse_csv, commit_import
from .conftest import make_csv, upload

GOOD = "Data Analyst,Acme,Pune,We need Python and SQL.,,Senior,Full time,,2026-03-01,https://example.com/1"


def test_valid_row_is_cleaned_and_classified(ctx, uid):
    row = analyse_csv(make_csv(GOOD), "t.csv", uid).rows[0]
    assert row.status == "valid" and row.data["role_category"] == "Data Analyst" and row.data["experience_level"] == "Senior"
    assert {s.name for s in row.data["_skills"]} == {"Python", "SQL"}


def test_negated_and_optional_skills_in_import(ctx, uid):
    row = analyse_csv(make_csv('Dev,Co,,"Python needed. No Java required. Nice to have: Docker.",,,,,,'), "t.csv", uid).rows[0]
    assert {(s.name, s.is_optional) for s in row.data["_skills"]} == {("Python", False), ("Docker", True)}
    assert row.data["_negated"] == ["Java"]


def test_missing_required_column_is_rejected(ctx, uid):
    with pytest.raises(CsvError, match="Missing required"):
        analyse_csv(b"title,location\nX,Y\n", "t.csv", uid)


@pytest.mark.parametrize("raw,msg", [(b"", "empty"), (b"   \n", "empty"), (b"\x00\x01\x02binary", "binary"), (b"job_title,company\n", "no data rows"), (b",,\n1,2,3\n", "header row is empty")])
def test_unreadable_files_rejected(ctx, uid, raw, msg):
    with pytest.raises(CsvError, match=msg):
        analyse_csv(raw, "t.csv", uid)


def test_invalid_and_malformed_rows_flagged_not_fatal(ctx, uid):
    report = analyse_csv(make_csv(GOOD, ",NoTitleCo,,,,,,,,", "A,B,C,D,E,F,G,H,I,J,EXTRA,MORE"), "t.csv", uid)
    assert [r.status for r in report.rows] == ["valid", "invalid", "invalid"]
    assert "Missing job title" in report.rows[1].reasons[0] and "values but the header has" in report.rows[2].reasons[0]


def test_bad_values_are_cleaned_with_warnings(ctx, uid):
    row = analyse_csv(make_csv("Dev,Co,N/A,desc,,weird,???,,31/31/2026,javascript:alert(1)"), "t.csv", uid).rows[0]
    d = row.data
    assert row.status == "valid" and d["location"] is None and d["posting_date"] is None and d["source_url"] is None
    assert d["experience_level"] == "Not specified" and len(row.warnings) >= 3


def test_duplicates_inside_file_and_against_own_database(ctx, uid):
    csv = make_csv(GOOD, GOOD.replace("Pune", " pune "), "Other Role,Acme,Pune,x,,,,,,")
    report = analyse_csv(csv, "t.csv", uid)
    assert [r.status for r in report.rows] == ["valid", "duplicate", "valid"]
    commit_import(report, uid)
    again = analyse_csv(csv, "t.csv", uid)
    assert again.valid == 0 and again.duplicates == 3


def test_same_posting_allowed_for_a_different_user(ctx, uid, uid2):
    commit_import(analyse_csv(make_csv(GOOD), "t.csv", uid), uid)
    other = analyse_csv(make_csv(GOOD), "t.csv", uid2)
    assert other.valid == 1
    commit_import(other, uid2)
    assert db.session.query(JobPosting).count() == 2


def test_commit_stores_rows_skills_owner_and_summary(ctx, uid):
    batch = commit_import(analyse_csv(make_csv(GOOD, "", "   ,  "), "t.csv", uid), uid)
    job = db.session.scalars(select(JobPosting)).one()
    assert job.skill_names == ["Python", "SQL"] and job.user_id == uid and job.batch_id == batch.id and job.is_demo is False
    saved = db.session.get(ImportBatch, batch.id)
    assert (saved.rows_imported, saved.rows_skipped, saved.user_id) == (1, 2, uid)


def test_semicolon_delimiter_and_header_aliases(ctx, uid):
    report = analyse_csv(b"Title;Employer;Skills\nData Analyst;Acme;Python, Excel\n", "t.csv", uid)
    assert report.delimiter == ";" and {s.name for s in report.rows[0].data["_skills"]} == {"Python", "Excel"}


def test_row_limit_counts_skipped(ctx, uid):
    report = analyse_csv(make_csv(*[f"Role {i},Co{i},,,,,,,," for i in range(10)]), "t.csv", uid, max_rows=5)
    assert report.total == 5 and report.truncated and report.over_limit_rows == 5 and report.skipped == 5


# ---- HTTP ----
def test_upload_rejects_non_csv_extension(client):
    r = upload(client, b"a,b\n1,2\n", name="evil.exe")
    assert r.status_code == 400 and b"Only .csv" in r.data


def test_upload_without_file_binary_and_oversize(app, client):
    assert client.post("/settings/import/preview", data={}).status_code == 400
    r = upload(client, b"\x00\x00\x00PK", name="x.csv")
    assert r.status_code == 400 and b"binary" in r.data
    app.config["MAX_CONTENT_LENGTH"] = 100
    assert upload(client, b"a" * 1000).status_code == 413


def test_preview_then_confirm_flow_and_summary(client, app, uid):
    r = upload(client, make_csv(GOOD, GOOD, ",x,,,,,,,,"))
    assert r.status_code == 200 and b"Review before importing" in r.data and b"Blank / over-limit" in r.data
    token = re.search(rb'name="token" value="([0-9a-f]{32})"', r.data).group(1).decode()
    with app.app_context():
        assert db.session.query(JobPosting).count() == 0          # preview saves nothing
    c = client.post("/settings/import/confirm", data={"token": token, "filename": "jobs.csv"}, follow_redirects=True)
    assert c.status_code == 200 and b"Imported 1 posting" in c.data and b"1 duplicate" in c.data and b"1 invalid" in c.data
    with app.app_context():
        assert db.session.query(JobPosting).filter_by(user_id=uid).count() == 1


def test_confirm_rejects_path_traversal_token(client):
    assert client.post("/settings/import/confirm", data={"token": "../../etc/passwd"}).status_code == 400
