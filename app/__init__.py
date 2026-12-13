"""CareerPulse application factory."""
import logging
import secrets
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import case, func, inspect, select

from .config import get_config
from .extensions import csrf, db, login_manager, migrate

PUBLIC_ENDPOINTS = {"auth.login", "auth.register", "dashboard.health", "static"}
log = logging.getLogger(__name__)


def create_app(config_name: str | None = None, test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(get_config(config_name))
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    # Secrets and database location come from the environment; nothing is hardcoded.
    if not app.config.get("SECRET_KEY"):
        if app.config["APP_ENV"] == "production":
            raise RuntimeError("SECRET_KEY must be set in production (see .env.example).")
        app.config["SECRET_KEY"] = secrets.token_hex(32)  # dev only: sessions reset on restart
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + str(Path(app.instance_path, "careerpulse.db"))
    app.config.setdefault("UPLOAD_FOLDER", str(Path(app.instance_path, "uploads")))
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)

    from . import models  # noqa: F401  (register tables)
    from .api import bp as api_bp
    from .cli import register_cli
    from .routes import register_blueprints

    register_blueprints(app)
    app.register_blueprint(api_bp)
    csrf.exempt(api_bp)   # the API accepts bearer tokens only (never cookies), so CSRF does not apply
    register_cli(app)
    _register_hooks(app)

    with app.app_context():
        _prepare_database(app)
    return app


def _prepare_database(app: Flask) -> None:
    """Tests create tables directly; real databases are managed by `flask db upgrade`."""
    from .services.skill_store import sync_dictionary_skills

    if app.config["AUTO_CREATE_TABLES"]:
        db.create_all()
    tables = set(inspect(db.engine).get_table_names())
    if {"users", "skills"} <= tables:
        sync_dictionary_skills()
    else:
        log.warning("Database tables are missing. Run: flask --app run db upgrade")


def _register_hooks(app: Flask) -> None:
    from .models import JobPosting
    from .models.application import APPLICATION_STATUSES

    @app.before_request
    def require_login():
        endpoint = request.endpoint
        if endpoint is None or endpoint in PUBLIC_ENDPOINTS or endpoint.startswith("api."):
            return None
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        return None

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "font-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'",
        )
        if not request.path.startswith("/static/") and not request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")  # pages contain private data
        return response

    @app.context_processor
    def inject_globals():
        demo_count = total = 0
        if current_user.is_authenticated:
            row = db.session.execute(
                select(func.count(), func.coalesce(func.sum(case((JobPosting.is_demo.is_(True), 1), else_=0)), 0))
                .where(JobPosting.user_id == current_user.id)).one()
            total, demo_count = int(row[0]), int(row[1])
        return {"demo_job_count": demo_count, "total_job_count": total, "APPLICATION_STATUSES": APPLICATION_STATUSES}

    def fail(code, title, message, error_key):
        if request.path.startswith("/api/"):
            return jsonify(error=error_key, message=message), code
        return render_template("errors/error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(_e):
        return fail(400, "Bad request", "The request could not be processed.", "bad_request")

    @app.errorhandler(403)
    def forbidden(_e):
        return fail(403, "Not allowed", "You do not have permission to do that.", "forbidden")

    @app.errorhandler(404)
    def not_found(_e):
        return fail(404, "Page not found", "That page or record does not exist.", "not_found")

    @app.errorhandler(405)
    def method_not_allowed(_e):
        return fail(405, "Method not allowed", "This address does not accept that kind of request.", "method_not_allowed")

    @app.errorhandler(413)
    def too_large(_e):
        limit = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return fail(413, "File too large", f"Uploads are limited to {limit} MB.", "payload_too_large")

    @app.errorhandler(CSRFError)
    def csrf_error(_e):
        return fail(400, "Session expired", "The form expired or was submitted from another site. Reload the page and try again.", "csrf_failed")

    @app.errorhandler(500)
    def server_error(_e):
        db.session.rollback()
        return fail(500, "Something went wrong", "An unexpected error occurred. Please try again.", "server_error")
