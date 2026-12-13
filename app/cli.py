"""Flask CLI: `flask --app run init-db | seed-demo | reextract-skills | create-user | transfer-legacy`."""
import click
from sqlalchemy import select, update

from .extensions import db
from .models import (LEGACY_EMAIL, CandidateProfile, ImportBatch, JobApplication, JobPosting, User)
from .services import data_loader
from .services.skill_store import reextract_all_jobs, sync_dictionary_skills


def _user_or_fail(email: str) -> User:
    user = db.session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise click.ClickException(f"No user with email {email!r}. Create one with `create-user` first.")
    return user


def register_cli(app):
    @app.cli.command("init-db")
    def init_db():
        """Load/refresh the skill dictionary (create tables first with `flask db upgrade`)."""
        click.echo(f"Skills added: {sync_dictionary_skills()}")

    @app.cli.command("create-user")
    @click.argument("email")
    @click.password_option()
    def create_user(email, password):
        """Create an account from the command line."""
        email = email.strip().lower()
        if db.session.scalar(select(User.id).where(User.email == email)):
            raise click.ClickException("That email is already registered.")
        if len(password) < 10:
            raise click.ClickException("Password must be at least 10 characters.")
        user = User(email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Created user {email}")

    @app.cli.command("seed-demo")
    @click.option("--email", required=True, help="Account that receives the demo data.")
    @click.option("--reset", is_flag=True, help="Remove that user's existing demo postings first.")
    def seed_demo(email, reset):
        """Load the SYNTHETIC demonstration dataset into one user's account."""
        user = _user_or_fail(email)
        if reset:
            click.echo(f"Removed {data_loader.remove_demo_data(user.id)} demo posting(s).")
        r = data_loader.load_demo_data(user.id)
        click.echo(f"Demo data: {r['imported']} imported, {r['duplicates']} duplicate(s) skipped, {r['invalid']} invalid.")

    @app.cli.command("reextract-skills")
    def reextract():
        """Re-run skill extraction for ALL users' postings (after editing the dictionary)."""
        click.echo(f"Re-extracted skills for {reextract_all_jobs()} posting(s).")

    @app.cli.command("transfer-legacy")
    @click.option("--to", "email", required=True, help="Email of the account that should own the pre-2.0 data.")
    def transfer_legacy(email):
        """Move data created before v2.0 (owned by the placeholder user) to a real account."""
        legacy = db.session.scalar(select(User).where(User.email == LEGACY_EMAIL))
        if legacy is None:
            click.echo("No legacy data found.")
            return
        target = _user_or_fail(email)
        if db.session.scalar(select(CandidateProfile.id).where(CandidateProfile.user_id == target.id)) and \
           db.session.scalar(select(CandidateProfile.id).where(CandidateProfile.user_id == legacy.id)):
            db.session.execute(CandidateProfile.__table__.delete().where(CandidateProfile.user_id == legacy.id))
            click.echo("Target already has a profile; the legacy profile was discarded.")
        # Posting duplicates (same user_id + hash) would violate the unique constraint: skip those.
        owned = set(db.session.scalars(select(JobPosting.dedupe_hash).where(JobPosting.user_id == target.id)))
        moved = 0
        for job in db.session.scalars(select(JobPosting).where(JobPosting.user_id == legacy.id)):
            if job.dedupe_hash in owned:
                continue
            job.user_id = target.id
            moved += 1
        for model in (ImportBatch, JobApplication, CandidateProfile):
            db.session.execute(update(model).where(model.user_id == legacy.id).values(user_id=target.id))
        db.session.commit()
        left = db.session.scalar(select(db.func.count()).select_from(JobPosting).where(JobPosting.user_id == legacy.id))
        click.echo(f"Moved {moved} posting(s) and the legacy applications/imports to {target.email}. {left} duplicate posting(s) left under the placeholder.")
