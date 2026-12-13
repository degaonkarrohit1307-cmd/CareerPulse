# CareerPulse v2.0 — Job Market Intelligence & Career Analytics

A multi-user Flask application that turns **job-posting CSV files you provide** into skill-demand analytics, a transparent
career-matching tool, an application tracker and a small REST API. Portfolio project: Python, Flask, SQLAlchemy + Alembic,
Pandas/NumPy, rule-based NLP, scikit-learn (TF-IDF + cosine similarity), Flask-Login, pytest.

> **Data honesty.** `data/demo_jobs.csv` is **40 synthetic postings** with invented companies. They are not real vacancies and
> any "trend" in them is an artefact of a seeded generator. Demo data is labelled in the UI and can be filtered out
> ("Data source"). Nothing is scraped from job sites; no external APIs or paid services are used.

## What's new in 2.0

* **Accounts** (register / login / logout, Flask-Login, hashed passwords). Every posting, import, profile and application belongs to one user and
  is invisible to others; other users' records answer 404.
* **Alembic migrations** (Flask-Migrate) with a data-safe v1 → v2 path (see *Upgrading from v1*).
* **NLP**: negation ("no Java", "(not JavaScript)") and optional/"nice to have" handling, finer categories, dictionary conflict checks.
* **Matching**: coverage counts *required* skills only; nice-to-have shown separately; safe handling of empty profiles, missing descriptions, postings without skills.
* **Analytics**: employment-type distribution, data-source filter (real vs demo), clickable charts, skill-gap panel on the dashboard.
* **Tracker**: search, filter, sort, pagination, inline status change, overdue/upcoming follow-ups; CSV report honours the same filters.
* **REST API** under `/api/v1` with bearer tokens, pagination and validation.
* **Security**: CSRF everywhere, strict CSP, secure upload handling, formula-injection-safe CSV, open-redirect-safe login, login throttling.

## Architecture

```
app/  __init__.py (factory, login guard, error handlers)  config.py  extensions.py  forms.py  cli.py
      models/    User, JobPosting, JobSkill, Skill, ImportBatch, CandidateProfile/Skill, JobApplication
      routes/    auth, dashboard, jobs, skills, matcher, applications, reports, settings  (thin; HTML)
      api/       token auth, serializers, views                                          (thin; JSON)
      services/  csv_import, skill_extractor (+skill_dictionary.json), skill_store, analytics, matching,
                 applications, reports, data_loader, taxonomy          <- all business logic, shared by HTML + API
migrations/  0001 (v1 baseline)  0002 (users, ownership, optional skills)
data/  demo_jobs.csv (synthetic)  jobs_template.csv     tests/  pytest suite     scripts/generate_demo_data.py
```

## Windows setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# edit .env and set SECRET_KEY, e.g.  python -c "import secrets;print(secrets.token_hex(32))"
flask --app run db upgrade
python run.py
```
Open http://127.0.0.1:5000, **Create an account**, then *Settings / Data Import → Load demo data* (or import your own CSV).
Optional: `flask --app run create-user you@example.com` and `python seed_demo.py you@example.com`.
macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate`, `cp .env.example .env`, same remaining commands.

Tests: `python -m pytest -q`

## Configuration (`.env` / environment)

`APP_ENV`, `SECRET_KEY` (required in production), `DATABASE_URL` (empty → SQLite `instance/careerpulse.db`; `postgresql://…` supported, `postgres://…` is rewritten),
`ALLOW_REGISTRATION` (set `0` to close sign-ups), `MAX_UPLOAD_MB`, `MAX_IMPORT_ROWS`, `SKILL_DICTIONARY_EXTRA`, `SESSION_COOKIE_SECURE`.
No secret or credential is hardcoded.

## Database migrations

```powershell
flask --app run db upgrade                 # create/upgrade the schema (SQLite or PostgreSQL)
flask --app run db migrate -m "message"    # after changing models; review the generated file!
```
### Upgrading from v1 (existing data, no data loss)
1. Back up `instance/careerpulse.db`.
2. If your v1 database was created by `create_all` (no `alembic_version` table): `flask --app run db stamp 0001`.
3. `flask --app run db upgrade`. All v1 rows are kept and assigned to a placeholder owner (`legacy@careerpulse.invalid`, cannot log in).
4. Register your account, then `flask --app run transfer-legacy --to you@example.com` moves that data to you
   (postings that would duplicate ones you already own stay under the placeholder instead of being overwritten).

## CSV import

Download the template in *Settings / Data Import*. Only `job_title` and `company` are required; common header variants are recognised.
Upload → **preview** (valid / duplicate / invalid / blank-or-over-limit counts, per-row reasons, detected and ignored skills) → confirm.
Handled: empty or binary files, missing required columns, wrong delimiters, malformed rows, bad dates/URLs/levels (cleaned with warnings), duplicates
(title + company + location, per user), size cap (`MAX_UPLOAD_MB`) and row cap (`MAX_IMPORT_ROWS`). Staged files get server-generated, user-prefixed names.

## How skill extraction works (dictionary + rules, **not a trained model**)

`app/services/skill_dictionary.json` (~90 skills, 12 categories) with aliases; whole-word matching (Java ≠ JavaScript, SQL ≠ MySQL), special characters (C++, C#, .NET, CI/CD),
multi-word skills, optional plural, case-sensitive aliases for ambiguous words (RAG, ML, R, Excel). One entry per skill per posting.
Context rules: **negation** (`no`/`without`/`neither`/`nor` cover a comma list; `not`/`don't` stop at a comma, "but" or sentence end; "X is not required") drops the skill;
**optional** cues ("nice to have", "preferred", "bonus", "is a plus", "(optional)", or a "Nice to have:" heading) flag it as optional. Skills in the `required_skills` column always count as required.
These are heuristics and will be wrong sometimes (e.g. "no travel required, SQL needed" negates SQL; a sentence-initial "Excel" matches the spreadsheet).
Extend the dictionary via the JSON or `SKILL_DICTIONARY_EXTRA`, then *Re-extract skills* in Settings (or `flask --app run reextract-skills`).

## How matching works

* **Skill coverage** = required skills you have ÷ required skills of the posting (matched/missing listed; nice-to-have shown but not counted).
* **Text similarity** = TF-IDF (1–2-grams, stop words removed, stemmed with NLTK) cosine similarity between your skills/roles and the posting title + description; "n/a" without a description.
* Ranked by coverage, then similarity; role/location/level preferences are labels or an optional filter — no arbitrary weights. Neither score is a hiring probability.

## REST API (`/api/v1`)

Create a token on the **Account** page (shown once, stored hashed). Send `Authorization: Bearer <token>`. Tokens work only for the API; session cookies do not (hence no CSRF on the API).
Errors are JSON `{"error", "message", "details"}`; lists return `{items, page, per_page, total, pages}` (`per_page` ≤ 100).

| Method & path | Purpose | Codes |
|---|---|---|
| `GET /jobs` (`q, role, location, experience, employment, skill, source`) · `GET /jobs/<id>` | your postings | 200, 401, 404 |
| `GET /analytics/skills` (filters, `limit`, `combinations=1`) | required-skill demand with sample size | 200, 400, 401 |
| `GET /profile` · `PUT /profile` | candidate profile | 200, 400, 404, 422 |
| `GET /matches` (`per_page, page, only_preferences=1`) | ranked postings with separate coverage/similarity scores | 200, 409 (no profile) |
| `GET/POST /applications` · `GET/PUT/PATCH/DELETE /applications/<id>` | tracker (PUT merges like PATCH) | 200, 201, 204, 404, 422 |

```powershell
curl.exe -H "Authorization: Bearer cp_xxx" "http://127.0.0.1:5000/api/v1/jobs?per_page=5"
```

## Deployment

`Procfile` and `render.yaml` run `flask db upgrade` then `gunicorn -c gunicorn.conf.py run:app` with PostgreSQL via `DATABASE_URL`, a generated `SECRET_KEY` and `/health` as health check.
**Not deployed or tested on Render, and not tested against PostgreSQL.** SQLite is ephemeral on Render, so use PostgreSQL there. Local production-mode check: `$env:SECRET_KEY="..."; $env:APP_ENV="production"; $env:SESSION_COOKIE_SECURE="0"; gunicorn -c gunicorn.conf.py run:app` (gunicorn does not run on native Windows; use WSL/Docker or `python run.py`).

## Testing

`python -m pytest -q` — isolated in-memory SQLite per test (migration tests use temp files). Covers models/constraints, auth, per-user isolation (pages, exports, uploads, API),
CSV ingestion, NLP (incl. negation/optional), matching, analytics, tracker, reports, API and migrations (including drift check and the v1→v2 data path).

## Known limitations

* No password reset, email verification, password change or account deletion; login throttling is per-process (not shared across workers); the API has no rate limiting.
* Skill extraction/negation/role/level classification are heuristics (see above); TF-IDF is recomputed per request (fine for thousands of postings).
* Salary is stored as text only. Duplicate detection ignores re-posted dates.
* UI/Chart.js were checked only through HTML/HTTP tests and a live server, **not in a real browser**; mobile layout is unverified.
* Single dictionary shared by all users; re-extraction is per user from the UI, global from the CLI.
