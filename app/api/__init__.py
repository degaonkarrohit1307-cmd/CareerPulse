"""REST API (/api/v1). Authenticated with personal bearer tokens only (never session cookies),
which is why it is exempt from CSRF. All business logic lives in app/services and is reused here."""
from functools import wraps

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..extensions import db
from ..models import User, hash_token

bp = Blueprint("api", __name__, url_prefix="/api/v1")
MAX_PER_PAGE = 100


def error(status: int, key: str, message: str, details=None, headers=None):
    body = {"error": key, "message": message}
    if details:
        body["details"] = details
    return jsonify(body), status, headers or {}


def token_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return error(401, "unauthorized", "Send an 'Authorization: Bearer <token>' header.", headers={"WWW-Authenticate": "Bearer"})
        user = db.session.scalar(select(User).where(User.api_token_hash == hash_token(token.strip())))
        if user is None or user.is_legacy_placeholder:
            return error(401, "unauthorized", "Invalid or revoked API token.", headers={"WWW-Authenticate": "Bearer"})
        g.api_user = user
        return view(*args, **kwargs)
    return wrapper


def paging() -> tuple[int, int]:
    def num(key, default, low, high):
        try:
            return min(high, max(low, int(request.args.get(key, default))))
        except ValueError:
            return default
    return num("page", 1, 1, 10**6), num("per_page", 20, 1, MAX_PER_PAGE)


def page_payload(items, page: int, per_page: int, total: int) -> dict:
    return {"items": items, "page": page, "per_page": per_page, "total": total,
            "pages": (total + per_page - 1) // per_page if total else 0}


from . import views  # noqa: E402,F401  (registers routes on bp)
