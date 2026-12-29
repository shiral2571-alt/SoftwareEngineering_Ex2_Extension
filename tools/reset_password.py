"""Give a lecturer who forgot the password a new one. Run on the server:

    py tools/reset_password.py noa@example.com

The tool sends no emails, so whoever runs the server passes the new password on.
"""
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import db as dbmod  # noqa: E402
from app.accounts import AccountService  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = os.environ.get("DB_PATH", str(ROOT / "teaching_tool.db"))
    if not Path(path).exists():
        sys.exit(f"No database at {path}. Set DB_PATH")
    password = secrets.token_urlsafe(9)
    try:
        AccountService(dbmod.connect(path)).set_password(sys.argv[1], password)
    except ValueError as e:
        sys.exit(str(e))
    print(f"New password for {sys.argv[1]}: {password}\nChange it after signing in: Settings → Account")
