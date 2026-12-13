"""Small, reusable cleaning/parsing helpers shared by import, forms and services."""
import hashlib
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

_WS = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_NULL_TOKENS = {"", "nan", "none", "null", "n/a", "na", "-", "--", "#n/a", "nil", "undefined"}

DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y",
    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
)


def clean_text(value, max_len: int | None = None) -> str | None:
    """Single-line cleaning: strip control chars, collapse whitespace, map null-ish tokens to None."""
    if value is None:
        return None
    text = _WS.sub(" ", _CONTROL.sub("", str(value))).strip()
    if text.lower() in _NULL_TOKENS:
        return None
    return text[:max_len] if max_len else text


def clean_multiline(value, max_len: int = 20000) -> str | None:
    """Multi-line cleaning for descriptions: keep paragraph breaks, drop control characters."""
    if value is None:
        return None
    text = _CONTROL.sub("", str(value)).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if text.lower() in _NULL_TOKENS:
        return None
    return text[:max_len]


def safe_http_url(value, max_len: int = 500) -> str | None:
    """Only http(s) URLs survive; this blocks javascript:/data: links being rendered."""
    text = clean_text(value)
    if not text or len(text) > max_len:
        return None
    parsed = urlparse(text)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return text
    return None


def parse_date(value) -> date | None:
    """Parse common date formats. Returns None for blank, malformed or implausible dates."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        parsed = value
    else:
        text = clean_text(value)
        if not text:
            return None
        text = text.split("T")[0] if re.match(r"^\d{4}-\d{2}-\d{2}T", text) else text
        parsed = None
        for fmt in DATE_FORMATS:
            try:
                parsed = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.year < 2000 or parsed > date.today() + timedelta(days=366):
        return None
    return parsed


def dedupe_hash(title: str, company: str, location: str | None) -> str:
    """Identity of a posting = normalised title + company + location."""
    parts = [(_WS.sub(" ", (p or "")).strip().lower()) for p in (title, company, location)]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def like_escape(term: str) -> str:
    """Escape SQL LIKE wildcards so user search text is matched literally (use escape='\\\\')."""
    return term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


def csv_safe(value):
    """Neutralise spreadsheet formula injection in exported CSV cells."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
