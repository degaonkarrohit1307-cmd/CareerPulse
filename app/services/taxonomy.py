"""Rule-based normalisation of role, experience level and employment type.

These are transparent heuristics, not trained classifiers; see README (Limitations).
"""
import re

EXPERIENCE_LEVELS = ["Entry Level", "Mid Level", "Senior", "Lead / Principal"]
UNSPECIFIED = "Not specified"
EXPERIENCE_ORDER = EXPERIENCE_LEVELS + [UNSPECIFIED]

EMPLOYMENT_TYPES = ["Full-time", "Part-time", "Contract", "Internship", "Freelance"]

# Order matters: the first rule with a matching phrase wins, so specific roles come first.
ROLE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Machine Learning Engineer", ("machine learning engineer", "ml engineer", "mlops", "ai engineer",
                                   "ai/ml engineer", "deep learning engineer", "computer vision engineer")),
    ("NLP / GenAI Engineer", ("nlp", "llm", "genai", "gen ai", "generative ai", "prompt engineer",
                              "conversational ai")),
    ("Data Scientist", ("data scientist", "applied scientist", "research scientist", "data science")),
    ("Data Engineer", ("data engineer", "etl developer", "analytics engineer", "big data",
                       "data platform", "data pipeline")),
    ("BI Analyst", ("bi analyst", "bi developer", "business intelligence", "reporting analyst",
                    "power bi", "tableau", "dashboard")),
    ("Business Analyst", ("business analyst", "product analyst", "operations analyst")),
    ("Data Analyst", ("data analyst", "analytics", "analyst")),
    ("Full Stack Developer", ("full stack", "fullstack")),
    ("Frontend Developer", ("front end", "frontend", "ui developer", "react developer")),
    ("Backend Developer", ("back end", "backend", "python developer", "flask", "django", "fastapi",
                           "api developer", "java developer", "server side")),
    ("DevOps / Cloud Engineer", ("devops", "site reliability", "sre", "cloud engineer",
                                 "platform engineer", "infrastructure engineer")),
    ("Software Engineer", ("software engineer", "software developer", "developer", "programmer", "engineer")),
]
ROLE_CATEGORIES = [name for name, _ in ROLE_RULES] + ["Other"]


def _words(text: str) -> str:
    """Lowercase, punctuation -> spaces, padded so ' phrase ' containment is a whole-word test."""
    return " " + re.sub(r"[^a-z0-9+# ]+", " ", text.lower()).strip() + " "


_ROLE_RULES_NORMALISED = [
    (name, [f" {re.sub(r'[ ]+', ' ', _words(p).strip())} " for p in phrases]) for name, phrases in ROLE_RULES
]


def classify_role(title: str | None) -> str:
    if not title:
        return "Other"
    squashed = re.sub(r"\s+", " ", _words(title))
    for name, phrases in _ROLE_RULES_NORMALISED:
        if any(phrase in squashed for phrase in phrases):
            return name
    return "Other"


_LEVEL_KEYWORDS = [
    ("Lead / Principal", {"lead", "principal", "staff", "manager", "head", "director", "architect"}),
    ("Senior", {"senior", "sr", "experienced"}),
    ("Mid Level", {"mid", "middle", "intermediate", "associate", "midlevel"}),
    ("Entry Level", {"entry", "fresher", "freshers", "junior", "jr", "graduate", "intern", "trainee",
                     "beginner", "internship"}),
]
_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|-|–|to)?\s*(?:\d{1,2})?\s*\+?\s*(?:years?|yrs?)", re.I)


def normalise_experience(value: str | None) -> tuple[str, bool]:
    """Return (level, recognised). Blank input is 'Not specified' and counts as recognised.

    Years of experience map by the lower bound: <=1 Entry, 2-5 Mid, 6-9 Senior, 10+ Lead.
    """
    if not value or not value.strip():
        return UNSPECIFIED, True
    text = value.strip().lower()
    tokens = set(re.split(r"[^a-z]+", text))
    for level, words in _LEVEL_KEYWORDS:
        if tokens & words:
            return level, True
    for level in EXPERIENCE_LEVELS:
        if text == level.lower():
            return level, True
    match = _YEARS.search(text)
    if match:
        years = int(match.group(1))
        if years <= 1:
            return "Entry Level", True
        if years <= 5:
            return "Mid Level", True
        if years <= 9:
            return "Senior", True
        return "Lead / Principal", True
    return UNSPECIFIED, False


_EMPLOYMENT_KEYWORDS = [
    ("Internship", ("intern", "internship", "trainee")),
    ("Freelance", ("freelance", "freelancer")),
    ("Contract", ("contract", "contractor", "temporary", "temp", "c2h")),
    ("Part-time", ("part time", "parttime", "part-time")),
    ("Full-time", ("full time", "fulltime", "full-time", "permanent", "regular")),
]


def normalise_employment_type(value: str | None) -> tuple[str, bool]:
    if not value or not value.strip():
        return UNSPECIFIED, True
    text = " " + value.strip().lower().replace("_", " ") + " "
    for label, words in _EMPLOYMENT_KEYWORDS:
        if any(f" {w} " in text or w in text.replace("-", " ") for w in words):
            return label, True
    return UNSPECIFIED, False
