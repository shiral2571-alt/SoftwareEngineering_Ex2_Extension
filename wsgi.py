"""Entry point for cloud hosts (docs/DEPLOY.md)."""
import os
from pathlib import Path

from app import create_app

if os.environ.get("PUBLIC_URL", "").startswith("https://"):
    os.environ.setdefault("HTTPS_ONLY", "1")  # never send the login cookie over an unprotected connection
application = create_app(os.environ.get("DB_PATH", str(Path(__file__).resolve().parent / "teaching_tool.db")))
if application.extensions["services"].accounts.unclaimed():
    print("Courses from before accounts: sign up with the server PIN " + application.config["LECTURER_PIN"], flush=True)
