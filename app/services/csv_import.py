"""CSV ingestion: parse -> validate structure -> clean rows -> detect duplicates -> (optionally) store.

`analyse_csv` never writes to the database, so it can power the preview step.
`commit_import` stores the rows that analysis marked as valid.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import ImportBatch, JobPosting
from ..utils.text import (clean_multiline, clean_text, dedupe_hash, parse_date, safe_http_url)
from .skill_store import SkillStore, extractor
from .taxonomy import classify_role, normalise_employment_type, normalise_experience

CANONICAL_COLUMNS = [
    "job_title", "company", "location", "job_description", "required_skills",
    "experience_level", "employment_type", "salary_range", "posting_date", "source_url",
]
REQUIRED_COLUMNS = ["job_title", "company"]

COLUMN_ALIASES = {
    "job_title": ["job_title", "title", "position", "role", "job_role", "jobtitle"],
    "company": ["company", "company_name", "employer", "organisation", "organization"],
    "location": ["location", "city", "job_location", "place"],
    "job_description": ["job_description", "description", "details", "summary", "jobdescription"],
    "required_skills": ["required_skills", "skills", "skills_required", "key_skills", "tech_stack"],
    "experience_level": ["experience_level", "experience", "level", "seniority"],
    "employment_type": ["employment_type", "job_type", "type", "contract_type"],
    "salary_range": ["salary_range", "salary", "compensation", "pay"],
    "posting_date": ["posting_date", "date_posted", "posted_date", "date", "posted_on"],
    "source_url": ["source_url", "url", "link", "job_url", "apply_url"],
}
_ALIAS_TO_CANONICAL = {alias: canon for canon, aliases in COLUMN_ALIASES.items() for alias in aliases}
STAGED_TOKEN = re.compile(r"^[0-9a-f]{32}$")


class CsvError(ValueError):
    """Raised for files that cannot be processed at all (wrong type, unreadable, no header...)."""


@dataclass
class RowResult:
    line: int
    status: str  # valid | duplicate | invalid
    data: dict | None = None
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    filename: str
    delimiter: str = ","
    headers: list[str] = field(default_factory=list)
    column_map: dict[str, str] = field(default_factory=dict)   # original header -> canonical column
    ignored_columns: list[str] = field(default_factory=list)
    missing_optional: list[str] = field(default_factory=list)
    rows: list[RowResult] = field(default_factory=list)
    truncated: bool = False
    blank_rows: int = 0
    over_limit_rows: int = 0

    def _count(self, status):
        return sum(1 for r in self.rows if r.status == status)

    @property
    def valid(self): return self._count("valid")
    @property
    def duplicates(self): return self._count("duplicate")
    @property
    def invalid(self): return self._count("invalid")
    @property
    def total(self): return len(self.rows)
    @property
    def skipped(self): return self.blank_rows + self.over_limit_rows
    @property
    def valid_rows(self): return [r for r in self.rows if r.status == "valid"]


# ---- file-level validation -------------------------------------------------------------------

def validate_filename(filename: str | None) -> str:
    name = (filename or "").strip()
    if not name:
        raise CsvError("No file was selected.")
    if not name.lower().endswith(".csv"):
        raise CsvError("Only .csv files are accepted.")
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name.replace("\\", "/").split("/")[-1])[:120]


def decode_bytes(raw: bytes) -> str:
    if not raw or not raw.strip():
        raise CsvError("The file is empty.")
    if b"\x00" in raw[:8192]:
        raise CsvError("This does not look like a text CSV file (binary content detected).")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvError("The file encoding is not supported. Save it as UTF-8 CSV and try again.")


def _sniff_delimiter(text: str) -> str:
    sample = text[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _header_key(header: str) -> str:
    return re.sub(r"[\s\-]+", "_", header.strip().lower().lstrip("\ufeff"))


# ---- analysis --------------------------------------------------------------------------------

def analyse_csv(raw: bytes, filename: str, user_id: int, *, max_rows: int | None = None) -> ImportReport:
    """Parse and validate CSV bytes for one user. Only reads the database (that user's existing hashes)."""
    max_rows = max_rows or current_app.config["MAX_IMPORT_ROWS"]
    text = decode_bytes(raw)
    delimiter = _sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        headers = next(reader)
    except StopIteration:
        raise CsvError("The file has no header row.")
    headers = [h.strip() for h in headers]
    if not any(headers):
        raise CsvError("The header row is empty.")

    report = ImportReport(filename=filename, delimiter=delimiter, headers=headers)
    index_of: dict[str, int] = {}
    for position, header in enumerate(headers):
        canon = _ALIAS_TO_CANONICAL.get(_header_key(header))
        if canon and canon not in index_of:
            index_of[canon] = position
            report.column_map[header] = canon
        else:
            report.ignored_columns.append(header)
    missing_required = [c for c in REQUIRED_COLUMNS if c not in index_of]
    if missing_required:
        raise CsvError(
            "Missing required column(s): " + ", ".join(missing_required)
            + ". Expected headers such as: " + ", ".join(CANONICAL_COLUMNS) + "."
        )
    report.missing_optional = [c for c in CANONICAL_COLUMNS if c not in index_of]

    existing_hashes = set(db.session.scalars(select(JobPosting.dedupe_hash).where(JobPosting.user_id == user_id)))
    seen_in_file: set[str] = set()
    ext = extractor()

    try:
        for line_no, cells in enumerate(reader, start=2):
            if not any(c.strip() for c in cells):
                report.blank_rows += 1
                continue
            if len(report.rows) >= max_rows:
                report.truncated = True
                report.over_limit_rows += 1
                continue
            report.rows.append(_process_row(line_no, cells, headers, index_of, existing_hashes, seen_in_file, ext))
    except csv.Error as exc:
        raise CsvError(f"The CSV could not be parsed (near line {reader.line_num}): {exc}")

    if not report.rows:
        raise CsvError("The file has a header but no data rows.")
    return report


def _process_row(line, cells, headers, index_of, existing_hashes, seen_in_file, ext) -> RowResult:
    if len(cells) > len(headers):
        return RowResult(line, "invalid", reasons=[f"Row has {len(cells)} values but the header has {len(headers)} columns."])

    def cell(column):
        pos = index_of.get(column)
        return cells[pos] if pos is not None and pos < len(cells) else None

    warnings: list[str] = []
    title = clean_text(cell("job_title"), 200)
    company = clean_text(cell("company"), 200)
    reasons = []
    if not title:
        reasons.append("Missing job title.")
    if not company:
        reasons.append("Missing company.")
    if reasons:
        return RowResult(line, "invalid", reasons=reasons)

    location = clean_text(cell("location"), 200)
    description = clean_multiline(cell("job_description"))
    skills_raw = clean_multiline(cell("required_skills"), 1000)
    if not description and not skills_raw:
        warnings.append("No description or skills: no skills can be extracted for this posting.")
    elif not description:
        warnings.append("No description: skills come only from the skills column.")

    experience, ok = normalise_experience(clean_text(cell("experience_level"), 60))
    if not ok:
        warnings.append(f"Unrecognised experience level {cell('experience_level')!r}; stored as 'Not specified'.")
    employment, ok = normalise_employment_type(clean_text(cell("employment_type"), 60))
    if not ok:
        warnings.append(f"Unrecognised employment type {cell('employment_type')!r}; stored as 'Not specified'.")

    raw_date = clean_text(cell("posting_date"))
    posting_date = parse_date(raw_date)
    if raw_date and posting_date is None:
        warnings.append(f"Posting date {raw_date!r} is not a valid date; left empty.")
    raw_url = clean_text(cell("source_url"))
    url = safe_http_url(raw_url)
    if raw_url and url is None:
        warnings.append("Source URL is not a valid http(s) link; left empty.")

    digest = dedupe_hash(title, company, location)
    data = {
        "title": title, "company": company, "location": location, "description": description,
        "required_skills_raw": skills_raw, "role_category": classify_role(title),
        "experience_level": experience, "employment_type": employment,
        "salary_text": clean_text(cell("salary_range"), 100), "posting_date": posting_date,
        "source_url": url, "dedupe_hash": digest,
    }
    extraction = ext.analyse("\n".join(p for p in (title, description) if p), skills_raw)
    data["_skills"], data["_negated"] = extraction.skills, extraction.negated

    if digest in existing_hashes:
        return RowResult(line, "duplicate", data, ["Already in the database."], warnings)
    if digest in seen_in_file:
        return RowResult(line, "duplicate", data, ["Repeated earlier in this file."], warnings)
    seen_in_file.add(digest)
    return RowResult(line, "valid", data, [], warnings)


# ---- commit ----------------------------------------------------------------------------------

def commit_import(report: ImportReport, user_id: int, *, is_demo: bool = False) -> ImportBatch:
    """Store the valid rows. Raises CsvError if a concurrent import caused a conflict."""
    batch = ImportBatch(
        user_id=user_id, filename=report.filename[:255], is_demo=is_demo, rows_read=report.total,
        rows_imported=report.valid, rows_duplicate=report.duplicates, rows_invalid=report.invalid,
        rows_skipped=report.skipped,
    )
    db.session.add(batch)
    db.session.flush()
    store = SkillStore()
    try:
        for row in report.valid_rows:
            fields = {k: v for k, v in row.data.items() if not k.startswith("_")}
            job = JobPosting(**fields, user_id=user_id, is_demo=is_demo, batch_id=batch.id)
            store.attach(job, row.data["_skills"])
            db.session.add(job)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise CsvError("Some rows were imported by another request at the same time. Please try again.")
    return batch
