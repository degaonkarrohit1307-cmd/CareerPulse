"""Registration, login, logout and the account page (API token management)."""
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db, login_manager
from ..forms import CsrfOnlyForm, LoginForm, RegisterForm
from ..models import User

bp = Blueprint("auth", __name__)

_DUMMY_HASH = generate_password_hash("not-a-real-password")   # equalises timing for unknown emails
_FAILURES: dict[str, deque] = defaultdict(deque)               # per-process throttle (see README)
MAX_FAILURES, WINDOW_SECONDS = 5, 300


@login_manager.user_loader
def load_user(user_id: str):
    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None
    return None if user is None or user.is_legacy_placeholder else user


def _safe_next(target: str | None) -> str | None:
    """Only follow same-site relative redirects (blocks open-redirect attacks)."""
    if not target:
        return None
    ref, test = urlparse(request.host_url), urlparse(urljoin(request.host_url, target))
    return target if test.scheme in ("http", "https") and ref.netloc == test.netloc and target.startswith("/") and not target.startswith("//") else None


def _throttle_key(email: str) -> str:
    return f"{request.remote_addr}|{email}"


def _throttled(key: str) -> bool:
    attempts = _FAILURES[key]
    while attempts and attempts[0] < time.time() - WINDOW_SECONDS:
        attempts.popleft()
    return len(attempts) >= MAX_FAILURES


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if not current_app.config["ALLOW_REGISTRATION"]:
        abort(403)
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if db.session.scalar(select(User.id).where(User.email == email)):
            form.email.errors.append("An account with this email already exists.")
        else:
            user = User(email=email, name=(form.name.data or "").strip() or None)
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("Welcome to CareerPulse! Load the demo data or import your own CSV to get started.", "success")
            return redirect(url_for("dashboard.index"))
    return render_template("auth/register.html", form=form), (400 if form.errors else 200)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        key = _throttle_key(email)
        if _throttled(key):
            flash("Too many failed attempts. Please wait a few minutes and try again.", "error")
            return render_template("auth/login.html", form=form, allow_registration=current_app.config["ALLOW_REGISTRATION"]), 429
        user = db.session.scalar(select(User).where(User.email == email))
        valid = check_password_hash(user.password_hash if user else _DUMMY_HASH, form.password.data)
        if user and valid and not user.is_legacy_placeholder:
            _FAILURES.pop(key, None)
            login_user(user)
            user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.session.commit()
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard.index"))
        _FAILURES[key].append(time.time())
        flash("Invalid email or password.", "error")
        return render_template("auth/login.html", form=form, allow_registration=current_app.config["ALLOW_REGISTRATION"]), 401
    return render_template("auth/login.html", form=form, allow_registration=current_app.config["ALLOW_REGISTRATION"]), (400 if form.errors else 200)


@bp.post("/logout")
def logout():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@bp.get("/account")
@login_required
def account():
    return render_template("account/account.html", form=CsrfOnlyForm(), has_token=bool(current_user.api_token_hash), new_token=None)


@bp.post("/account/token")
@login_required
def create_token():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    token = current_user.issue_api_token()
    db.session.commit()
    # Rendered directly (not redirected) so the plaintext token is shown exactly once.
    return render_template("account/account.html", form=CsrfOnlyForm(), has_token=True, new_token=token)


@bp.post("/account/token/revoke")
@login_required
def revoke_token():
    if not CsrfOnlyForm().validate_on_submit():
        abort(400)
    current_user.api_token_hash = None
    db.session.commit()
    flash("API token revoked.", "success")
    return redirect(url_for("auth.account"))
