"""Load the SYNTHETIC demo dataset into one account:  python seed_demo.py you@example.com [--reset]"""
import sys

from app import create_app
from app.services import data_loader
from app.extensions import db
from app.models import User
from sqlalchemy import select

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit("Usage: python seed_demo.py you@example.com [--reset]")
    app = create_app()
    with app.app_context():
        user = db.session.scalar(select(User).where(User.email == args[0].strip().lower()))
        if user is None:
            sys.exit(f"No account {args[0]!r}. Register in the app first, or run: flask --app run create-user {args[0]}")
        if "--reset" in sys.argv:
            print(f"Removed {data_loader.remove_demo_data(user.id)} existing demo posting(s).")
        r = data_loader.load_demo_data(user.id)
        print(f"Demo data: {r['imported']} imported, {r['duplicates']} duplicate(s) skipped, {r['invalid']} invalid.")
