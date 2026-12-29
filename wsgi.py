"""Entry point for cloud hosts (docs/DEPLOY.md). On a public address a lecturer PIN must be set."""
import os
from pathlib import Path

from app import create_app

if len(os.environ.get("LECTURER_PIN", "")) < 8:
    raise RuntimeError("Set LECTURER_PIN to at least 8 characters: this server is open to the whole internet")

application = create_app(os.environ.get("DB_PATH", str(Path(__file__).resolve().parent / "teaching_tool.db")))
