"""v2.0: users, per-user ownership of all data, optional-skill flag, import skip counts.

Data safety: every existing (v1) row is kept. If any v1 data exists, a placeholder owner
(legacy@careerpulse.invalid, cannot log in) is created and assigned all of it. Afterwards run
`flask --app run transfer-legacy --to you@example.com` to move it to a real account.

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

OWNED = ["import_batches", "job_postings", "candidate_profiles", "job_applications"]
LEGACY_EMAIL = "legacy@careerpulse.invalid"


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("name", sa.String(120)),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("api_token_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_login_at", sa.DateTime()),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("api_token_hash", name="uq_users_api_token_hash"),
    )

    for table in OWNED:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("user_id", sa.Integer(), nullable=True))

    bind = op.get_bind()
    has_legacy_rows = any(bind.execute(sa.text(f"SELECT 1 FROM {t} LIMIT 1")).first() for t in OWNED)
    if has_legacy_rows:
        bind.execute(
            sa.text("INSERT INTO users (email, name, password_hash, created_at) "
                    "VALUES (:e, 'Legacy v1 data', '!', CURRENT_TIMESTAMP)"), {"e": LEGACY_EMAIL})
        legacy_id = bind.execute(sa.text("SELECT id FROM users WHERE email = :e"), {"e": LEGACY_EMAIL}).scalar()
        for table in OWNED:
            bind.execute(sa.text(f"UPDATE {table} SET user_id = :u"), {"u": legacy_id})

    for table in OWNED:
        with op.batch_alter_table(table) as batch:
            batch.alter_column("user_id", existing_type=sa.Integer(), nullable=False)
            batch.create_foreign_key(f"fk_{table}_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE")
            if table != "candidate_profiles":  # that table is covered by its unique constraint
                batch.create_index(f"ix_{table}_user_id", ["user_id"])

    with op.batch_alter_table("import_batches") as batch:
        batch.add_column(sa.Column("rows_skipped", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("job_skills") as batch:
        batch.add_column(sa.Column("is_optional", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("job_postings") as batch:
        batch.drop_constraint("uq_job_dedupe_hash", type_="unique")
        batch.create_unique_constraint("uq_job_user_dedupe_hash", ["user_id", "dedupe_hash"])
        batch.create_index("ix_jobs_user_role", ["user_id", "role_category"])
        batch.create_index("ix_jobs_user_date", ["user_id", "posting_date"])
    with op.batch_alter_table("candidate_profiles") as batch:
        batch.create_unique_constraint("uq_candidate_user", ["user_id"])
    with op.batch_alter_table("job_applications") as batch:
        batch.create_index("ix_applications_user_status", ["user_id", "status"])
        batch.create_index("ix_applications_user_followup", ["user_id", "follow_up_date"])


def downgrade():
    """Best effort. WARNING: ownership information is discarded and per-user duplicates may conflict."""
    with op.batch_alter_table("job_applications") as batch:
        batch.drop_index("ix_applications_user_followup")
        batch.drop_index("ix_applications_user_status")
    with op.batch_alter_table("candidate_profiles") as batch:
        batch.drop_constraint("uq_candidate_user", type_="unique")
    with op.batch_alter_table("job_postings") as batch:
        batch.drop_index("ix_jobs_user_date")
        batch.drop_index("ix_jobs_user_role")
        batch.drop_constraint("uq_job_user_dedupe_hash", type_="unique")
        batch.create_unique_constraint("uq_job_dedupe_hash", ["dedupe_hash"])
    with op.batch_alter_table("job_skills") as batch:
        batch.drop_column("is_optional")
    with op.batch_alter_table("import_batches") as batch:
        batch.drop_column("rows_skipped")
    for table in OWNED:
        with op.batch_alter_table(table) as batch:
            if table != "candidate_profiles":
                batch.drop_index(f"ix_{table}_user_id")
            batch.drop_constraint(f"fk_{table}_user_id", type_="foreignkey")
            batch.drop_column("user_id")
    op.drop_table("users")
