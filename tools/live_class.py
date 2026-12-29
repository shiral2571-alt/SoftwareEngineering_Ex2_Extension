"""The moment of truth, live on the projector: the same class checks in to the Ex2 version and to the project version.

    py tools/live_class.py            # opens http://127.0.0.1:5090

Nothing here is staged. Both versions run as real servers: the old one is taken from the git history. The same
simulated phones report the same kind of code at the same instant, and each seat shows what that server's own
attendance sheet says. A check-in takes a fraction of a second, so the page replays it in slow motion.
"""
import argparse
import io
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, send_file
from waitress import serve

sys.path.insert(0, str(Path(__file__).resolve().parent))
from load_test import Client, open_class, play_sound, running_server, together  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EX2_VERSION = "d82b8fc"  # the last commit before the course project
SIZES = (40, 100, 200)


def old_version(target: Path) -> Path:
    data = subprocess.run(["git", "archive", EX2_VERSION], cwd=ROOT, capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(data)).extractall(target, filter="data")
    return target


def check_in_together(port: int, phones: int, run: int) -> dict:
    """One class on one server. Returns the reply time of every phone and who the server marked present."""
    names = [f"Student {run}-{i:03d}" for i in range(phones)]
    teacher, lid, code = open_class(port, [], names)
    clients, spread = [Client(port, []) for _ in names], 1.5 / phones

    def register(i):
        time.sleep(i * spread)  # the class scans the Join QR during a second and a half
        clients[i].call("POST", "/api/register", {"name": names[i], "class": code})
    together([lambda i=i: register(i) for i in range(phones)])

    token, gate, replies = play_sound(teacher, lid), threading.Barrier(phones), [0.0] * phones
    start = [0.0]

    def report(i):
        if gate.wait() == 0:
            start[0] = time.perf_counter()
        clients[i].call("POST", "/api/heard", {"token": token})
        replies[i] = time.perf_counter()
    together([lambda i=i: report(i) for i in range(phones)])

    sheet = {}
    for _ in range(5):  # the old server can also fail while showing the sheet
        status, page = teacher.call("GET", f"/api/l/lectures/{lid}")
        if status == 200:
            sheet = {r["name"]: r["status"] for r in page["rows"]}
            break
    first = min(start[0], *replies)
    return {"present": [sheet.get(n) == "present" for n in names],
            "ms": [round((t - first) * 1000) for t in replies]}


class Race:
    def __init__(self, ports: dict):
        self.ports, self.lock, self.runs = ports, threading.Lock(), 0

    def run(self, phones: int) -> dict:
        with self.lock:  # one after the other, so the versions don't slow each other down
            self.runs += 1
            return {side: check_in_together(port, phones, self.runs) for side, port in self.ports.items()}


def page(race: Race) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def show():
        return send_file(Path(__file__).with_name("live_class.html"))

    @app.post("/run/<int:phones>")
    def run(phones):
        if phones not in SIZES:
            abort(404)
        try:
            return jsonify(race.run(phones))
        except Exception as e:
            return jsonify(error=f"{e.__class__.__name__}: {e}"), 500
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=5090)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    print("Starting both versions...", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with running_server(old_version(Path(tmp))) as (old, _), running_server(ROOT) as (new, _):
            address = f"http://127.0.0.1:{args.port}"
            print(f"Ready: {address}   (Ctrl+C to stop)", flush=True)
            if not args.no_browser:
                threading.Timer(1, webbrowser.open, [address]).start()
            serve(page(Race({"old": old, "new": new})), host="127.0.0.1", port=args.port)
