import hashlib
import secrets

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db
from ._common import utcnow

LEGACY_EMAIL = "legacy@careerpulse.invalid"  # placeholder owner for pre-2.0 data (cannot log in)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), nullable=False, unique=True)  # always stored lower-case
    name = db.Column(db.String(120))
    password_hash = db.Column(db.String(255), nullable=False)
    api_token_hash = db.Column(db.String(64), unique=True)          # SHA-256 of the bearer token
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_legacy_placeholder(self) -> bool:
        return self.email == LEGACY_EMAIL

    @property
    def display_name(self) -> str:
        return self.name or self.email.split("@")[0]

    def issue_api_token(self) -> str:
        """Create a new bearer token, store only its hash, and return the plaintext once."""
        token = "cp_" + secrets.token_urlsafe(32)
        self.api_token_hash = hash_token(token)
        return token


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
