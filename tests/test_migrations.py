"""Alembic migrations: fresh install, no drift from the models, and the v1 -> v2 data-safe upgrade."""
import sqlite3
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import upgrade
from sqlalchemy import select

from app import create_app
from app.extensions import db
from app.models import LEGACY_EMAIL, User

MIGRATIONS = str(Path(__file__).resolve().parent.parent / "migrations")


def make_app(tmp_path, name="m.db"):
    return create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / name}", "AUTO_CREATE_TABLES": False,
                                  "UPLOAD_FOLDER": str(tmp_path / "up")})


def test_fresh_upgrade_matches_models(tmp_path):
    app = make_app(tmp_path)
    with app.app_context():
        upgrade(directory=MIGRATIONS)
        with db.engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
        assert diff == [], diff
        assert db.session.query(User).count() == 0       # no legacy placeholder on a fresh install


def test_v1_data_survives_upgrade_and_can_be_transferred(tmp_path):
    app = make_app(tmp_path)
    with app.app_context():
        upgrade(directory=MIGRATIONS, revision="0001")
    con = sqlite3.connect(tmp_path / "m.db")
    con.execute("INSERT INTO job_postings(title,company,dedupe_hash,role_category,experience_level,employment_type,is_demo,created_at,updated_at)"
                " VALUES('Old job','OldCo','h1','Other','Not specified','Not specified',0,'2026-01-01','2026-01-01')")
    con.execute("INSERT INTO job_applications(company,job_title,status,created_at,updated_at) VALUES('A','B','Applied','2026-01-01','2026-01-01')")
    con.commit(); con.close()
    with app.app_context():
        upgrade(directory=MIGRATIONS)
        legacy = db.session.scalar(select(User).where(User.email == LEGACY_EMAIL))
        assert legacy is not None and legacy.password_hash == "!"
        from app.models import JobApplication, JobPosting
        assert [j.title for j in db.session.scalars(select(JobPosting))] == ["Old job"]
        assert db.session.scalars(select(JobApplication)).one().user_id == legacy.id
        real = User(email="me@example.com"); real.set_password("Sup3rSecret!pw"); db.session.add(real); db.session.commit()
    runner = app.test_cli_runner()
    result = runner.invoke(args=["transfer-legacy", "--to", "me@example.com"])
    assert result.exit_code == 0 and "Moved 1 posting" in result.output
    with app.app_context():
        me = db.session.scalar(select(User).where(User.email == "me@example.com"))
        assert db.session.scalar(select(JobPosting.user_id)) == me.id
        assert db.session.scalars(select(JobApplication)).one().user_id == me.id


def test_cli_create_user_and_seed_demo(tmp_path):
    app = make_app(tmp_path)
    with app.app_context():
        upgrade(directory=MIGRATIONS)
    runner = app.test_cli_runner()
    assert runner.invoke(args=["create-user", "cli@example.com", "--password", "Sup3rSecret!pw"]).exit_code == 0
    assert runner.invoke(args=["create-user", "cli@example.com", "--password", "Sup3rSecret!pw"]).exit_code != 0
    out = runner.invoke(args=["seed-demo", "--email", "cli@example.com"])
    assert out.exit_code == 0 and "40 imported" in out.output
    assert runner.invoke(args=["seed-demo", "--email", "ghost@example.com"]).exit_code != 0
