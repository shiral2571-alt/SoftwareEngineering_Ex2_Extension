#!/bin/bash
# Puts the tool online on PythonAnywhere, or updates it. Run in a PythonAnywhere Bash console, after creating
# the web app (docs/DEPLOY.md). Running it again is safe: accounts and courses are kept.
set -euo pipefail

PYTHON="${PYTHON:-python3.13}"            # must be the version chosen for the web app
APP="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$HOME/venv"
DATA="$HOME/teaching_tool.db"             # outside the code, so an update never touches it

wsgi=$(ls "${WWW_DIR:-/var/www}"/*_wsgi.py 2>/dev/null | head -1 || true)
if [ -z "$wsgi" ]; then
  echo "First create the web app: Web tab > Add a new web app > Manual configuration > ${PYTHON/python/Python }"
  exit 1
fi
domain=$(basename "$wsgi" _wsgi.py | tr '_' '.')

echo "1/3  Installing (a few minutes the first time)..."
[ -d "$VENV" ] || "$PYTHON" -m venv "$VENV"
bin="$VENV/bin"; [ -d "$bin" ] || bin="$VENV/Scripts"
"$bin/python" -m pip install --quiet --no-cache-dir --disable-pip-version-check -r "$APP/requirements-cloud.txt"
packages=$("$bin/python" -c "import sysconfig; print(sysconfig.get_path('purelib'))")

echo "2/3  Writing the settings to $wsgi"
grep -q "teaching tool" "$wsgi" || cp "$wsgi" "$HOME/original_wsgi.py"
cat > "$wsgi" <<PY
# Written by tools/setup_cloud.sh for the teaching tool
import os
import sys
import time

os.environ["TZ"] = "Asia/Jerusalem"      # the host's clock shows UTC, and the Excel file shows local times
if hasattr(time, "tzset"):
    time.tzset()
os.environ["PUBLIC_URL"] = "https://$domain"
os.environ["DB_PATH"] = r"$DATA"
os.environ["MAX_DB_MB"] = "150"            # the free disk is 512 MB, and an update also keeps a copy
os.environ["SQLITE_JOURNAL"] = "DELETE"   # the disk is a network disk
os.environ["BACKGROUND_JOBS"] = "0"       # threads are not allowed here
sys.path[:0] = [r"$APP", r"$packages"]
from wsgi import application
PY

echo "3/3  Checking that the app starts..."
"$bin/python" - "$wsgi" <<'PY'
import runpy
import sys
app = runpy.run_path(sys.argv[1])["application"]
page = app.test_client().get("/")
assert page.status_code == 200 and b"Acoustic Attendance" in page.data
PY
touch "$wsgi"   # PythonAnywhere reloads the site when this file changes
echo
echo "Done. Your address:  https://$domain"
echo "Not updated yet? Press Reload in the Web tab. Turn on 'Force HTTPS' there once."
