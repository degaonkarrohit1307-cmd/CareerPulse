import io

import pytest

from app import create_app
from app.extensions import db
from werkzeug.security import generate_password_hash

from app.models import User

PASSWORD = "Sup3rSecret!pw"
CSV_HEADER = "job_title,company,location,job_description,required_skills,experience_level,employment_type,salary_range,posting_date,source_url\n"


def make_csv(*rows: str) -> bytes:
    return (CSV_HEADER + "\n".join(rows) + "\n").encode()


@pytest.fixture()
def app(tmp_path):
    return create_app("testing", {"UPLOAD_FOLDER": str(tmp_path), "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


@pytest.fixture()
def ctx(app):
    """App context for SERVICE-level tests. Do not combine with HTTP requests (Flask-Login caches on g)."""
    with app.app_context():
        yield


def _make_user(app, email):
    with app.app_context():
        user = User(email=email, name=email.split("@")[0])
        user.password_hash = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")  # fast hash for tests only
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture()
def uid(app):
    return _make_user(app, "owner@example.com")


@pytest.fixture()
def uid2(app):
    return _make_user(app, "other@example.com")


def login(client, email="owner@example.com", password=PASSWORD):
    return client.post("/login", data={"email": email, "password": password})


@pytest.fixture()
def client(app, uid):
    """Test client logged in as owner@example.com."""
    c = app.test_client()
    assert login(c).status_code == 302
    return c


@pytest.fixture()
def client2(app, uid2):
    c = app.test_client()
    assert login(c, "other@example.com").status_code == 302
    return c


@pytest.fixture()
def anon(app):
    return app.test_client()


@pytest.fixture()
def demo(app, uid):
    """40 synthetic postings loaded for the owner (own short-lived context)."""
    from app.services.data_loader import load_demo_data
    with app.app_context():
        return load_demo_data(uid)


def upload(client, content: bytes, name="jobs.csv"):
    return client.post("/settings/import/preview", data={"file": (io.BytesIO(content), name)}, content_type="multipart/form-data")


def api_token(app, uid):
    with app.app_context():
        user = db.session.get(User, uid)
        token = user.issue_api_token()
        db.session.commit()
        return token


def bearer(token):
    return {"Authorization": f"Bearer {token}"}
