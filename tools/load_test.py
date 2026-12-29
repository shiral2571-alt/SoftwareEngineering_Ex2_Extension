"""Simulate a whole class of phones, and check that the results are fast AND correct.

    py tools/load_test.py                       # 40, 100 and 200 phones against this version
    py tools/load_test.py --phones 60
    py tools/load_test.py --app-dir ../old      # measure another version of the code (before / after)

The tool starts its own server with a temporary database, so it never touches real data.
Each simulated phone does what student.html does: register, refresh every 3 s, check in, answer, post.
The hardest moment is the sound check-in: every phone hears the same code and reports it at the same instant.
"""
import argparse
import http.client
import io
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

PIN = "4242"  # the login of versions before accounts
ACCOUNT = {"name": "Load Test", "email": "load@test.example", "password": "load-test-only"}
REFRESH_S = 3.0  # the refresh interval in student.html


class Client:
    """A minimal browser: keeps cookies, records how long each request took."""

    def __init__(self, port: int, log: list):
        self.port, self.log, self.cookies = port, log, {}

    def call(self, method: str, path: str, body=None, phase="", content_type="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
        headers = {"Content-Type": content_type} if data is not None else {}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        start, status, payload = time.perf_counter(), 0, None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            conn.request(method, path, data, headers)
            r = conn.getresponse()
            raw, status = r.read(), r.status
            for h in r.headers.get_all("Set-Cookie") or []:
                k, v = h.split(";")[0].split("=", 1)
                self.cookies[k] = v
            conn.close()
            if "json" in (r.headers.get("Content-Type") or ""):
                payload = json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError):
            pass  # status stays 0: the phone got no answer
        if phase:
            self.log.append((phase, (time.perf_counter() - start) * 1000, status))
        return status, payload


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def percentile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))] if values else 0.0


def together(jobs):
    threads = [threading.Thread(target=j) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


@contextmanager
def running_server(app_dir: Path):
    """The app from `app_dir` with an empty temporary database. Yields (port, path of the server's log)."""
    port = free_port()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "DB_PATH": str(Path(tmp) / "load.db"), "PORT": str(port), "LECTURER_PIN": PIN}
        env.pop("PUBLIC_URL", None)
        errors_path = Path(tmp) / "server.log"
        with open(errors_path, "wb") as out:
            server = subprocess.Popen([sys.executable, "run.py"], cwd=app_dir, env=env, stdout=out, stderr=out)
        try:
            for _ in range(60):
                if Client(port, []).call("GET", "/lecturer")[0] == 200:
                    break
                if server.poll() is not None:
                    raise SystemExit("The server did not start:\n" + errors_path.read_text(errors="replace")[-2000:])
                time.sleep(0.25)
            yield port, errors_path
        finally:
            server.terminate()
            server.wait(10)


def sign_in(teacher: Client) -> None:
    """Works with every version: accounts now, a PIN before them. Not counted in the results."""
    log, teacher.log = teacher.log, []
    status = teacher.call("POST", "/api/auth/login", ACCOUNT)[0]
    if status == 404:
        teacher.call("POST", "/lecturer/login", f"pin={PIN}".encode(), content_type="application/x-www-form-urlencoded")
    elif status != 200:
        teacher.call("POST", "/api/auth/signup", ACCOUNT)
    teacher.log = log


def open_class(port: int, log: list, names: list[str]) -> tuple[Client, int, str]:
    """Sign in as the lecturer, create a course with these students and open a lecture. Returns the class code too."""
    teacher = Client(port, log)
    sign_in(teacher)
    cid = teacher.call("POST", "/api/l/courses", {"name": "Load test"})[1]["id"]
    csv = ("name\n" + "\n".join(names)).encode()
    part = b'--X\r\nContent-Disposition: form-data; name="file"; filename="r.csv"\r\n\r\n' + csv + b"\r\n--X--\r\n"
    teacher.call("POST", f"/api/l/courses/{cid}/roster", part, content_type="multipart/form-data; boundary=X")
    lid = teacher.call("POST", f"/api/l/courses/{cid}/lectures", {"title": "Load"})[1]["id"]
    teacher.call("POST", f"/api/l/lectures/{lid}/state", {"action": "open"})
    course = next(c for c in teacher.call("GET", "/api/l/courses")[1] if c["id"] == cid)
    return teacher, lid, course.get("join_code", "")


def play_sound(teacher: Client, lid: int) -> str:
    """The lecturer starts the check-in; returns the code that the phones hear."""
    teacher.call("POST", f"/api/l/lectures/{lid}/checkin", {"action": "start", "channel": "sound"})
    return teacher.call("POST", f"/api/l/lectures/{lid}/token", {})[1]["token"]


def run_class(phones: int, app_dir: Path, steady_s: float) -> dict:
    with running_server(app_dir) as (port, errors_path):
        return _scenario(phones, port, steady_s, errors_path)


def _scenario(phones, port, steady_s, errors_path) -> dict:
    log, names = [], [f"Student {i:03d}" for i in range(phones)]
    teacher, lid, code = open_class(port, log, names)
    question = {"text": "Q", "kind": "quiz", "options": ["a", "b", "c"], "correct": 1}
    pid = teacher.call("POST", f"/api/l/lectures/{lid}/polls", {"title": "P", "questions": [question]})[1]["id"]
    teacher.call("POST", f"/api/l/polls/{pid}", {"action": "launch"})

    clients = [Client(port, log) for _ in range(phones)]

    # 1. everyone scans the Join QR within about 3 seconds
    def register(c, name):
        time.sleep(random.random() * 3)
        c.call("GET", "/", phase="register")
        c.call("POST", "/api/register", {"name": name, "class": code}, "register")
    together([lambda c=c, n=n: register(c, n) for c, n in zip(clients, names)])

    # 2. a quiet part of the lecture: phones and the dashboard only refresh
    stop = time.time() + steady_s

    def idle(c, path, every):
        time.sleep(random.random() * every)
        while time.time() < stop:
            c.call("GET", path, phase="refresh")
            time.sleep(every)
    together([lambda c=c: idle(c, f"/api/lecture/{lid}", REFRESH_S) for c in clients]
             + [lambda: idle(teacher, f"/api/l/lectures/{lid}", 2.5)])

    # 3. the sound plays: every phone reports the same code at the same instant, then refreshes
    token = play_sound(teacher, lid)
    gate = threading.Barrier(phones)

    def check_in(c):
        gate.wait()
        c.call("POST", "/api/heard", {"token": token}, "check-in")
        c.call("GET", f"/api/lecture/{lid}", phase="refresh")
    together([lambda c=c: check_in(c) for c in clients])

    # 4. everyone answers the poll within 2 seconds; one in five also posts in the forum
    qid = teacher.call("GET", f"/api/l/lectures/{lid}")[1]["polls"][0]["questions"][0]["id"]

    def take_part(i, c):
        time.sleep(random.random() * 2)
        c.call("POST", "/api/answer", {"question_id": qid, "option": i % 3}, "answer")
        if i % 5 == 0:
            c.call("POST", f"/api/lecture/{lid}/post", {"text": f"Question {i}", "anonymous": i % 2 == 0}, "answer")
    together([lambda i=i, c=c: take_part(i, c) for i, c in enumerate(clients)])

    final = teacher.call("GET", f"/api/l/lectures/{lid}")[1] or {}
    result = {"phones": phones, "requests": len(log), "failed": sum(1 for _, _, s in log if s != 200)}
    for phase in ("register", "refresh", "check-in", "answer"):
        times = [ms for p, ms, _ in log if p == phase]
        result[phase] = {"p50": round(percentile(times, .5)), "p95": round(percentile(times, .95)),
                         "max": round(max(times, default=0)),
                         "failed": sum(1 for p, _, s in log if p == phase and s != 200)}
    result["present"] = sum(r["status"] == "present" for r in final.get("rows", []))
    result["answers"] = final["polls"][0]["questions"][0]["total"] if final.get("polls") else 0
    result["posts"], result["posts_expected"] = len(final.get("forum", [])), len(range(0, phones, 5))
    result["ok"] = (result["failed"] == 0 and result["present"] == phones and result["answers"] == phones
                    and result["posts"] == result["posts_expected"])
    server_log = errors_path.read_text(errors="replace")
    result["server_errors"] = sorted({line.strip()[:160] for line in server_log.splitlines()
                                      if line.startswith(("sqlite3.", "sqlite3Error", "SystemError", "KeyError",
                                                          "TypeError", "ValueError", "IndexError"))})
    return result


def markdown(results) -> str:
    out = io.StringIO()
    out.write("| Phones | Failed requests | Marked present | Poll answers | Check-in p50 / p95 | Refresh p50 / p95 | Result |\n"
              "|---|---|---|---|---|---|---|\n")
    for r in results:
        out.write(f"| {r['phones']} | {r['failed']} of {r['requests']} | {r['present']} / {r['phones']} | "
                  f"{r['answers']} / {r['phones']} | {r['check-in']['p50']} / {r['check-in']['p95']} ms | "
                  f"{r['refresh']['p50']} / {r['refresh']['p95']} ms | {'✅' if r['ok'] else '❌'} |\n")
    return out.getvalue()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phones", type=int, nargs="+", default=[40, 100, 200])
    ap.add_argument("--app-dir", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--steady", type=float, default=7.0, help="seconds of quiet refreshing")
    ap.add_argument("--json", type=Path, help="also write the raw results here")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    results = []
    for n in args.phones:
        results.append(run_class(n, args.app_dir.resolve(), args.steady))
        for e in results[-1]["server_errors"]:
            print(f"  [{n} phones] server error: {e}")
    print(markdown(results))
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    sys.exit(0 if all(r["ok"] for r in results) else 1)
