"""Tests for the course-project extension: many phones at once, upgrades of old files, login and recordings."""
import io
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from app import create_app
from app import db as dbmod
from app import migrations
from app.identity import DeviceRegistry
from app.jobs import JobRunner
from app.llm import ClaudeClient, GeminiClient, LLMClient, LLMError, OfflineClient
from app.login import LoginGuard
from app.roster import CourseRoster, CourseService, CsvRosterSource, key_for_name

SCHEMA_V1 = (Path(__file__).parent / "data" / "schema_v1.sql").read_text(encoding="utf-8")
VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:04.000\nHello class, any questions?\n"


def at_once(jobs):
    """Run the jobs in threads that start together; return their results in order."""
    gate, results = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, job):
        gate.wait()
        try:
            results[i] = job()
        except Exception as e:
            results[i] = e
    threads = [threading.Thread(target=run, args=x) for x in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def make_app(tmp_path, llm=None):
    return create_app(str(tmp_path / "t.db"), lecturer_pin="4242", llm=llm or OfflineClient())


def login(app):
    c = app.test_client()
    c.post("/lecturer/login", data={"pin": "4242"})
    return c


# ------------------------------------------------------------------ many phones at once
def test_a_whole_class_checks_in_at_the_same_moment(tmp_path):
    """The bug the load simulation found: threads that shared one connection got each other's results."""
    app, n = make_app(tmp_path), 40
    lecturer, svc = login(app), app.extensions["services"]
    cid = svc.courses.create("Big class")
    svc.roster.import_into(cid, CsvRosterSource("name\n" + "\n".join(f"Student {i}" for i in range(n))))
    lid = svc.lectures.create(cid, "L")
    svc.lectures.open(lid)
    phones = [app.test_client() for _ in range(n)]
    registered = at_once([lambda p=p, i=i: p.post("/api/register", json={"name": f"Student {i}"}).status_code
                          for i, p in enumerate(phones)])
    assert registered == [200] * n
    svc.attendance.open_window(lid, "sound")
    token = svc.attendance.issue_token(lid)
    answers = at_once([lambda p=p: p.post("/api/heard", json={"token": token}).json["message"] for p in phones])
    assert answers == ["Checked in"] * n
    rows = lecturer.get(f"/api/l/lectures/{lid}").json["rows"]
    assert [r["status"] for r in rows] == ["present"] * n


def test_two_phones_pick_the_same_name_at_once(tmp_path):
    db = dbmod.connect(str(tmp_path / "t.db"))
    roster = CourseRoster(db)
    roster.import_into(CourseService(db).create("C"), CsvRosterSource("name\nNoa Levi\n"))
    devices, noa = DeviceRegistry(db, roster), roster.find_by_name("Noa Levi")
    results = at_once([lambda: devices.claim(noa)] * 8)
    assert sum(r.ok for r in results) == 1
    assert all("already registered" in r.error for r in results if not r.ok)


# ------------------------------------------------------------------ upgrades
def first_version_file(path, touched_by_later_version=False):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_V1)
    if touched_by_later_version:  # what happened on a teammate's laptop: missing tables were added, then it failed
        conn.executescript(migrations.SCHEMA)
        conn.execute("INSERT INTO courses(name, created_at) VALUES ('Sample', 1)")
        conn.execute("INSERT INTO settings VALUES ('model', 'my-model')")
    conn.executescript("""
        INSERT INTO students VALUES ('111', 'Noa Levi'), ('222', 'Daniel Cohen');
        INSERT INTO devices VALUES ('old-phone', '111', 1), ('new-phone', '111', 2);
        INSERT INTO lectures VALUES (1, 'First', 100, 200), (2, 'Second', 300, NULL);
        INSERT INTO checkins VALUES (1, '111', 110, 'sound', 'old-phone');
        INSERT INTO polls VALUES (1, 1, 'Clear?', '["Yes", "No"]', 0, 120);
        INSERT INTO votes VALUES (1, '222', 1);
        INSERT INTO comments VALUES (1, 1, '111', 1, 'secret question', 130), (2, 1, '222', 0, 'named', 131);
    """)
    conn.commit()
    conn.close()


@pytest.mark.parametrize("touched", [False, True])
def test_first_version_file_is_upgraded_with_its_data(tmp_path, touched):
    path = tmp_path / "t.db"
    first_version_file(path, touched)
    app = make_app(tmp_path)
    svc, noa = app.extensions["services"], key_for_name("Noa Levi")
    course = next(c for c in svc.courses.all() if c["name"].startswith("Imported"))
    assert course["students"] == 2
    assert {(lec["title"], lec["state"]) for lec in svc.lectures.of_course(course["id"])} == {
        ("First", "closed"), ("Second", "open")}
    assert svc.attendance.status_of(1, noa) == "present"
    assert svc.devices.student_for("new-phone").name == "Noa Levi" and svc.devices.student_for("old-phone") is None
    assert svc.polls.of_lecture(1)[0]["questions"][0]["counts"] == [0, 1]
    assert {p["text"]: p["author"] for p in svc.forum.of_lecture(1)} == {"secret question": "Anonymous",
                                                                       "named": "Daniel Cohen"}
    if touched:
        assert svc.llm_settings.public_view()["model"] == "my-model"
    # the action that used to fail on such a file
    lecturer = login(app)
    lid = lecturer.post(f"/api/l/courses/{course['id']}/lectures", json={"title": "New"}).json["id"]
    assert lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"}).json["ok"]
    # the original is kept
    backup = sqlite3.connect(next(tmp_path.glob("t.v1-*.bak")))
    assert backup.execute("SELECT COUNT(*) FROM checkins").fetchone()[0] == 1


def test_submitted_version_file_keeps_everything(tmp_path):
    path = tmp_path / "t.db"
    conn = sqlite3.connect(path)
    conn.executescript(migrations.SCHEMA)  # version 3 = the submitted Ex2, without a version number
    conn.execute("INSERT INTO courses(name, created_at) VALUES ('Mine', 1)")
    conn.commit()
    conn.close()
    db = dbmod.connect(str(path))
    assert [c["name"] for c in CourseService(db).all()] == ["Mine"]
    assert migrations.stored_version(db.connection) == migrations.SCHEMA_VERSION
    dbmod.connect(str(path))  # a second start changes nothing and makes no second backup
    assert len(list(tmp_path.glob("*.bak"))) == 1


def test_failed_upgrade_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    first_version_file(path)

    def fail(conn):
        raise RuntimeError("power cut")
    monkeypatch.setitem(migrations.STEPS, 3, fail)  # the last step, after the tables were already rebuilt
    with pytest.raises(RuntimeError, match="power cut"):
        dbmod.connect(str(path))
    conn = sqlite3.connect(path)
    assert migrations.stored_version(conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM checkins").fetchone()[0] == 1


def test_file_from_a_newer_version_is_refused(tmp_path):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    with pytest.raises(RuntimeError, match="newer version"):
        dbmod.connect(str(tmp_path / "t.db"))


# ------------------------------------------------------------------ login
def test_guessing_the_pin_is_limited():
    now = [1000.0]
    guard = LoginGuard("482913", clock=lambda: now[0])
    assert [guard.try_pin("000000") for _ in range(5)] == ["wrong"] * 5
    assert guard.try_pin("482913") == "wait"  # even the right PIN waits, so a guesser learns nothing
    now[0] += LoginGuard.WAIT_S
    assert guard.try_pin("482913") == "ok"
    assert guard.try_pin("קוד") == "wrong"  # not only ASCII


def test_login_shows_what_went_wrong_and_survives_a_restart(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    page = c.post("/lecturer/login", data={"pin": "1"}, follow_redirects=True).get_data(as_text=True)
    assert "Wrong PIN" in page
    c.post("/lecturer/login", data={"pin": "4242"})
    cookie = c.get_cookie("session").value
    after_restart = make_app(tmp_path).test_client()
    after_restart.set_cookie("session", cookie)
    assert after_restart.get("/api/l/courses").status_code == 200


# ------------------------------------------------------------------ recordings
class FakeTranscriber(LLMClient):
    can_transcribe = True
    name = "Fake AI"

    def __init__(self, transcript=VTT, error=None):
        super().__init__()
        self.transcript, self.error, self.path = transcript, error, None

    def transcribe(self, path, media_type):
        self.path, self.media_type, self.data = path, media_type, Path(path).read_bytes()
        if self.error:
            raise LLMError(self.error)
        return self.transcript

    def complete(self, system, prompt):
        assert "any questions" in prompt
        return "משוב"


def upload(lecturer, app, filename="class.mp3"):
    svc = app.extensions["services"]
    lid = svc.lectures.create(svc.courses.all()[0]["id"], "L")
    r = lecturer.post(f"/api/l/lectures/{lid}/recording", data={"file": (io.BytesIO(b"sound"), filename)})
    return lid, r


def finished(lecturer, job):
    for _ in range(100):
        state = lecturer.get(f"/api/l/jobs/{job}").json
        if state["state"] != "running":
            return state
        time.sleep(0.02)
    raise AssertionError("The job did not finish")


def test_recording_becomes_a_transcript_and_feedback(tmp_path):
    ai = FakeTranscriber()
    app = make_app(tmp_path, ai)
    lecturer = login(app)
    lid, r = upload(lecturer, app)
    job = finished(lecturer, r.json["job"])
    assert job["state"] == "done" and "משוב" in job["result"]["report"]
    assert (ai.data, ai.media_type) == (b"sound", "audio/mpeg")
    assert not Path(ai.path).exists()  # the recording is not kept
    saved = app.extensions["services"].materials.of_lecture(lid)
    assert {m["title"] for m in saved} == {"Transcript of class.mp3 (lecturer only)", "Teaching feedback (lecturer only)"}
    assert not any(m["visible_to_students"] for m in saved)
    assert app.test_client().get(f"/api/l/jobs/{r.json['job']}").status_code == 401


@pytest.mark.parametrize("ai, message", [(FakeTranscriber(error="Too long"), "Too long"),
                                         (FakeTranscriber(transcript="WEBVTT"), "No speech")])
def test_failed_transcription_is_reported_and_the_recording_deleted(tmp_path, ai, message):
    app = make_app(tmp_path, ai)
    lecturer = login(app)
    job = finished(lecturer, upload(lecturer, app)[1].json["job"])
    assert job["state"] == "failed" and message in job["error"]
    assert not Path(ai.path).exists()


@pytest.mark.parametrize("ai, filename, message", [
    (OfflineClient(), "a.mp3", "add a Gemini or OpenAI key"),
    (ClaudeClient("m", "k"), "a.mp3", "can't transcribe"),
    (FakeTranscriber(), "a.exe", "audio or video")])
def test_recording_problems_are_explained_before_the_work_starts(tmp_path, ai, filename, message):
    app = make_app(tmp_path, ai)
    r = upload(login(app), app, filename)[1]
    assert r.status_code == 400 and message in r.json["error"]


def test_job_runs_inside_the_request_when_the_host_has_no_threads():
    jobs = JobRunner(background=False)
    assert jobs.get(jobs.start(lambda progress: 42)) == {"state": "done", "step": "Starting…", "result": 42}


def test_gemini_recording_is_deleted_from_google(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    from google import genai
    calls = []
    state = lambda name: NS(name="files/1", state=NS(name=name))
    client = NS(files=NS(upload=lambda file, config: calls.append(config["mime_type"]) or state("PROCESSING"),
                         get=lambda name: state("ACTIVE"), delete=lambda name: calls.append(f"deleted {name}")),
                models=NS(generate_content=lambda model, contents: NS(candidates=[], text=f"```vtt\n{VTT}```")))
    monkeypatch.setattr(genai, "Client", lambda api_key: client)
    monkeypatch.setattr("app.llm.time.sleep", lambda s: None)
    assert GeminiClient("m", "k").transcribe("x.mp4", "video/mp4").startswith("WEBVTT")
    assert calls == ["video/mp4", "deleted files/1"]
