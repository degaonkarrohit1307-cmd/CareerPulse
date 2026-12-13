import pytest
from sqlalchemy import select

from app.extensions import db
from app.models import LEGACY_EMAIL, User
from app.routes import auth as auth_module
from .conftest import PASSWORD, login

REGISTER = {"name": "New", "email": "new@example.com", "password": "Abcdefghi1", "confirm": "Abcdefghi1"}


@pytest.fixture(autouse=True)
def reset_throttle():
    auth_module._FAILURES.clear()


@pytest.mark.parametrize("url", ["/", "/jobs", "/jobs/1", "/skills", "/matcher", "/applications", "/applications/new", "/reports",
                                 "/reports/skill-demand.csv", "/settings", "/account", "/settings/template.csv"])
def test_pages_require_login(anon, url):
    r = anon.get(url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.parametrize("url", ["/settings/demo/load", "/settings/clear", "/applications/1/delete", "/jobs/1/track", "/logout"])
def test_post_endpoints_require_login(anon, url):
    assert anon.post(url).status_code in (302, 400)
    assert anon.post(url).status_code != 200


def test_public_endpoints_open(anon):
    assert anon.get("/login").status_code == 200 and anon.get("/register").status_code == 200 and anon.get("/health").status_code == 200


def test_register_creates_user_hashes_password_and_logs_in(app, anon):
    r = anon.post("/register", data=REGISTER)
    assert r.status_code == 302
    with app.app_context():
        user = db.session.scalar(select(User).where(User.email == "new@example.com"))
        assert user and user.password_hash != REGISTER["password"] and user.check_password(REGISTER["password"])
    assert anon.get("/").status_code == 200


def test_register_email_is_case_insensitive_and_unique(app, anon, uid):
    r = anon.post("/register", data={**REGISTER, "email": "OWNER@example.com"})
    assert r.status_code == 400 and b"already exists" in r.data


@pytest.mark.parametrize("override,msg", [({"email": "not-an-email"}, b"valid email"), ({"password": "short1", "confirm": "short1"}, b"at least 10"),
                                          ({"password": "onlyletterspassword", "confirm": "onlyletterspassword"}, b"letter and one number"),
                                          ({"confirm": "different123"}, b"do not match"), ({"email": ""}, b"Email is required")])
def test_register_validation(anon, override, msg):
    r = anon.post("/register", data={**REGISTER, **override})
    assert r.status_code == 400 and msg in r.data


def test_registration_can_be_disabled(app, anon):
    app.config["ALLOW_REGISTRATION"] = False
    assert anon.post("/register", data=REGISTER).status_code == 403


def test_login_success_failure_and_generic_message(anon, uid):
    bad_pw = anon.post("/login", data={"email": "owner@example.com", "password": "wrong-password1"})
    bad_user = anon.post("/login", data={"email": "ghost@example.com", "password": PASSWORD})
    assert bad_pw.status_code == bad_user.status_code == 401
    assert b"Invalid email or password" in bad_pw.data and b"Invalid email or password" in bad_user.data   # no user enumeration
    assert login(anon, "Owner@Example.com").status_code == 302


def test_logout_requires_post_and_ends_session(client):
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 302
    assert client.get("/jobs").status_code == 302


def test_next_redirect_is_same_site_only(anon, uid):
    ok = anon.post("/login?next=/jobs", data={"email": "owner@example.com", "password": PASSWORD})
    assert ok.headers["Location"].endswith("/jobs")
    anon.post("/logout")
    for evil in ("https://evil.example/x", "//evil.example/x"):
        r = anon.post(f"/login?next={evil}", data={"email": "owner@example.com", "password": PASSWORD})
        assert "evil.example" not in r.headers["Location"]
        anon.post("/logout")


def test_brute_force_throttle(anon, uid):
    for _ in range(auth_module.MAX_FAILURES):
        assert anon.post("/login", data={"email": "owner@example.com", "password": "bad-password-1"}).status_code == 401
    assert anon.post("/login", data={"email": "owner@example.com", "password": PASSWORD}).status_code == 429


def test_legacy_placeholder_cannot_log_in(app, anon):
    with app.app_context():
        db.session.add(User(email=LEGACY_EMAIL, password_hash="!")); db.session.commit()
    assert anon.post("/login", data={"email": LEGACY_EMAIL, "password": "!"}).status_code == 401


def test_csrf_enforced_on_forms_when_enabled(app):
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    assert c.post("/login", data={"email": "a@b.co", "password": "x"}).status_code == 400
    assert c.post("/register", data=REGISTER).status_code == 400


def test_session_cookie_flags(app, anon, uid):
    r = login(anon)
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_private_pages_not_cacheable(client):
    assert client.get("/").headers["Cache-Control"] == "no-store"
