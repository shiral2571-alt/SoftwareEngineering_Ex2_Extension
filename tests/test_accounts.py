"""Lecturer accounts: two lecturers on one server never see or change each other's data (D-29)."""
import io
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import create_app
from app import db as dbmod
from app import migrations
from app.accounts import OWNER_SQL
from app.llm import OfflineClient
from app.login import AttemptLimiter
from app.roster import PastedRosterSource
from helpers import ID_OF, PASSWORD, course_of, phone, sign_up


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "t.db"), lecturer_pin="4242", llm=OfflineClient())


def fill(app, lecturer):
    """One of everything. Returns the number of each, named as in the route addresses."""
    course = course_of(lecturer)
    lid = lecturer.post(f"/api/l/courses/{course['id']}/lectures", json={"title": "L"}).json["id"]
    lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
    q = {"text": "?", "kind": "choice", "options": ["a", "b"]}
    pid = lecturer.post(f"/api/l/lectures/{lid}/polls", json={"title": "P", "questions": [q]}).json["id"]
    lecturer.post(f"/api/l/polls/{pid}", json={"action": "launch"})
    lecturer.post(f"/api/l/courses/{course['id']}/materials", data={"title": "M", "text": "note", "visible": "true"})
    aid = lecturer.post(f"/api/l/courses/{course['id']}/assignments", data={"title": "A", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi", course["join_code"])
    noa.post(f"/api/lecture/{lid}/post", json={"text": "hello"})
    noa.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")})
    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "sound"})
    noa.post("/api/heard", json={"token": lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]})
    state = lecturer.get(f"/api/l/lectures/{lid}").json
    post = state["forum"][0]["id"]
    lecturer.post(f"/api/l/posts/{post}/reply", json={"text": "hi"})
    noa.post("/api/answer", json={"question_id": state["polls"][0]["questions"][0]["id"], "option": 0})
    noa.post(f"/api/post/{post}/upvote")
    state = lecturer.get(f"/api/l/lectures/{lid}").json
    job = app.extensions["services"].jobs.start(lambda progress: "secret", course["lecturer_id"])
    return {"course_id": course["id"], "lecture_id": lid, "poll_id": pid, "post_id": post, "assignment_id": aid,
            "reply_id": state["forum"][0]["replies"][0]["id"], "material_id": lecturer.get(f"/api/l/courses/{course['id']}/materials").json[0]["id"],
            "job_id": job}, noa


def dump(app):
    db = app.extensions["services"].db
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return {t: [tuple(r) for r in db.execute(f"SELECT * FROM {t}")] for t in tables}


# ------------------------------------------------------------------ separation
def test_every_lecturer_address_is_closed_to_others(app):
    """Goes over the app's own list of addresses, so an address added in the future is checked too."""
    ids, _ = fill(app, sign_up(app))
    stranger = sign_up(app, "other@test.example")
    before, checked = dump(app), 0
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/l/"):
            continue
        address = re.sub(r"<(?:\w+:)?(\w+)>", lambda m: str(ids[m[1]]), rule.rule)
        for method in rule.methods & {"GET", "POST"}:
            assert app.test_client().open(address, method=method, json={}).status_code == 401, address
            if rule.arguments:
                assert stranger.open(address, method=method, json={}).status_code == 404, address
                checked += 1
    assert checked >= 25
    assert dump(app) == before  # and nothing was changed


def test_lists_and_student_actions_are_separate_too(app):
    ids, noa = fill(app, sign_up(app))
    stranger = sign_up(app, "other@test.example")
    assert [c["id"] for c in stranger.get("/api/l/courses").json] == [2]
    mine = stranger.post("/api/l/courses/2/lectures", json={"title": "Mine"}).json["id"]
    victim = app.extensions["services"].roster.students_of(ids["course_id"])[0].student_id
    before = dump(app)
    assert stranger.post("/api/l/devices/reset", json={"student_id": victim}).status_code == 404
    assert stranger.post(f"/api/l/lectures/{mine}/status", json={"student_id": victim, "status": "late"}).status_code == 400
    # a student of the other lecturer
    maya = phone(app, "Maya Mizrahi", course_of(stranger)["join_code"])
    before["devices"] = dump(app)["devices"]
    question = app.extensions["services"].polls.of_lecture(ids["lecture_id"])[0]["questions"][0]["id"]
    assert maya.get(f"/api/lecture/{ids['lecture_id']}").status_code == 404
    assert maya.post(f"/api/lecture/{ids['lecture_id']}/post", json={"text": "x"}).status_code == 404
    assert maya.post("/api/answer", json={"question_id": question, "option": 1}).status_code == 404
    assert maya.post(f"/api/post/{ids['post_id']}/upvote").status_code == 404
    assert maya.post(f"/api/my/assignments/{ids['assignment_id']}/review").status_code == 404
    assert maya.get("/api/my/assignments").json == []
    assert dump(app) == before


def test_the_same_name_at_two_lecturers_is_two_students(app):
    """Otherwise anyone could add a real student's name to a new course, free it, and enter as that student."""
    ids, noa = fill(app, sign_up(app))
    stranger = sign_up(app, "other@test.example")
    impostor = phone(app, "Noa Levi", course_of(stranger)["join_code"])  # the name is free in the stranger's course
    assert impostor.get(f"/api/lecture/{ids['lecture_id']}").status_code == 404
    assert noa.get(f"/api/lecture/{ids['lecture_id']}").json["status"] == "present"


def test_one_phone_in_classes_of_two_lecturers(app):
    a, b = sign_up(app), sign_up(app, "other@test.example", course="Algorithms")
    p = phone(app, "Noa Levi", course_of(a)["join_code"])
    code = course_of(b)["join_code"]
    assert p.get("/api/me").json["registered"] and not p.get(f"/api/me?class={code}").json["registered"]
    assert p.post("/api/register", json={"id_number": ID_OF["Maya Mizrahi"], "class": code}).json["ok"]
    seen = []
    for lecturer in (a, b):
        lid = lecturer.post(f"/api/l/courses/{course_of(lecturer)['id']}/lectures", json={"title": "L"}).json["id"]
        lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
        lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "sound"})
        token = lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]
        assert p.post("/api/heard", json={"token": token}).json["message"] == "Checked in"
        seen.append(next(r["name"] for r in lecturer.get(f"/api/l/lectures/{lid}").json["rows"] if r["status"] == "present"))
    assert seen == ["Noa Levi", "Maya Mizrahi"]
    assert {lec["course"] for lec in p.get("/api/me").json["lectures"]} == {"Intro to Software Engineering", "Algorithms"}


def test_names_need_the_class_code(app):
    code = course_of(sign_up(app))["join_code"]
    visitor = app.test_client()
    assert visitor.get("/api/roster/names").status_code == 404  # used to list every student on the server
    assert visitor.get("/api/class/WRONG99").status_code == 404
    shown = visitor.get(f"/api/class/{code.lower()}").json
    assert shown["by_id"] and shown["names"] == []  # with ID numbers on the list, not even the names are shown
    assert visitor.post("/api/register", json={"id_number": ID_OF["Noa Levi"]}).status_code == 400


def test_ai_key_and_phone_address_are_per_lecturer(app, monkeypatch, tmp_path):
    a, b = sign_up(app), sign_up(app, "other@test.example")
    a.post("/api/l/settings", json={"provider": "google", "model": "m", "api_key": "AIza-very-secret-key-9876"})
    a.post("/api/l/public-url", json={"public_url": "https://a.example"})
    assert a.get("/api/l/settings").json["key_set"] and not b.get("/api/l/settings").json["key_set"]
    assert b.get("/api/l/public-url").json["public_url"] == ""
    monkeypatch.setenv("PUBLIC_URL", "https://tool.example")  # a server with a fixed address
    fixed = sign_up(create_app(str(tmp_path / "u.db"), llm=OfflineClient()))
    assert fixed.get("/api/l/public-url").json == {"public_url": "https://tool.example", "fixed": True}
    assert fixed.post("/api/l/public-url", json={"public_url": "https://evil.example"}).status_code == 409


# ------------------------------------------------------------------ signing up and in
def test_sign_up_problems_are_explained(app):
    sign_up(app)
    c = app.test_client()
    good = {"name": "N", "email": "n@test.example", "password": PASSWORD}
    for change, message in [({"name": " "}, "name"), ({"email": "nope"}, "valid email"), ({"password": "short"}, "8 characters"),
                            ({"email": "LECTURER@test.example"}, "already an account"), ({"pin": "1"}, "Wrong server PIN")]:
        r = c.post("/api/auth/signup", json={**good, **change})
        assert r.status_code == 400 and message in r.json["error"]
    assert c.get("/api/l/courses").status_code == 401


def test_login_logout_and_password_change(app):
    first = sign_up(app)
    second = app.test_client()
    me = {"email": " Lecturer@Test.example ", "password": PASSWORD}
    assert second.post("/api/auth/login", json={**me, "password": "wrong"}).status_code == 401
    assert second.post("/api/auth/login", json=me).json["ok"]
    assert second.post("/api/l/account/password", json={"old": "wrong", "new": "another one"}).status_code == 400
    assert second.post("/api/l/account/password", json={"old": PASSWORD, "new": "another one"}).json["ok"]
    assert second.get("/api/l/courses").status_code == 200
    assert first.get("/api/l/courses").status_code == 401  # the other browser was signed out
    second.post("/api/auth/logout")
    assert second.get("/api/l/courses").status_code == 401
    stored = app.extensions["services"].accounts.get(1)["password_hash"]
    assert "another one" not in stored and stored.startswith("scrypt:")


def test_guessing_a_password_is_limited_per_account(app):
    sign_up(app), sign_up(app, "other@test.example")
    c = app.test_client()
    tries = [c.post("/api/auth/login", json={"email": "lecturer@test.example", "password": "x"}).status_code for _ in range(6)]
    assert tries == [401] * 5 + [429]
    assert c.post("/api/auth/login", json={"email": "other@test.example", "password": PASSWORD}).json["ok"]


def test_limiter_forgets_after_the_wait():
    now = [0.0]
    limiter = AttemptLimiter(2, 60, clock=lambda: now[0])
    assert [limiter.allow("a") for _ in range(3)] == [True, True, False]
    now[0] = 61
    assert limiter.allow("a")


def test_home_page_for_visitors_and_for_students(app):
    lecturer = sign_up(app)
    assert "Create your first course" in app.test_client().get("/").get_data(as_text=True)
    assert "Go to my courses" in lecturer.get("/").get_data(as_text=True)
    assert 'id="homeView"' in phone(app, "Noa Levi", course_of(lecturer)["join_code"]).get("/").get_data(as_text=True)


# ------------------------------------------------------------------ the first course
def test_students_pasted_from_excel():
    text = "ID\tFirst name\tLast name\n123456789\tNoa\tLevi\n\n 98-7 , Daniel , Cohen \nעדי כהן\n"
    students = PastedRosterSource(text + "Maya Mizrahi 12345674\n").load()
    assert [(s.name, s.id_number) for s in students] == [("Noa Levi", "123456789"), ("Daniel Cohen", ""), ("עדי כהן", ""),
                                                         ("Maya Mizrahi", "012345674")]


def test_a_mistake_in_the_names_creates_nothing(app):
    c = sign_up(app, course=None)
    r = c.post("/api/l/courses", json={"name": "C", "names": "Noa Levi\nnoa levi"})
    assert r.status_code == 400 and "twice" in r.json["error"]
    assert c.get("/api/l/courses").json == []


# ------------------------------------------------------------------ deleting
def test_deleting_a_lecture_removes_only_what_belongs_to_it(app):
    lecturer = sign_up(app)
    ids, noa = fill(app, lecturer)
    course, lid = ids["course_id"], ids["lecture_id"]
    other = lecturer.post(f"/api/l/courses/{course}/lectures", json={"title": "Other"}).json["id"]
    lecturer.post(f"/api/l/lectures/{other}/polls", json={"title": "Stays", "questions": [
        {"text": "?", "kind": "choice", "options": ["a", "b"]}]})
    for lecture in (lid, other):
        lecturer.post(f"/api/l/lectures/{lecture}/feedback", data={"text": "Today we learn about classes. " * 10})
    lecturer.post(f"/api/l/lectures/{lid}/summary", data={"text": "Today we learn about classes. " * 10, "visible": "true"})
    assert lecturer.post(f"/api/l/lectures/{lid}/delete").json["ok"]
    assert lecturer.get(f"/api/l/lectures/{lid}").status_code == 404 and noa.get(f"/api/lecture/{lid}").status_code == 404
    left = dump(app)
    for table in ("attendance", "checkin_windows", "tokens", "posts", "replies", "upvotes", "answers"):
        assert left[table] == [], table
    assert [lec["title"] for lec in lecturer.get(f"/api/l/courses/{course}/lectures").json] == ["Other"]
    state = lecturer.get(f"/api/l/lectures/{other}").json
    assert [p["title"] for p in state["polls"]] == ["Stays"] and len(state["reports"]) == 1
    # the files, the shared summary, the homework and the phone stay
    assert {m["title"] for m in noa.get("/api/my/materials").json} == {"M", "Summary: L"}
    assert noa.get("/api/my/assignments").json[0]["submission"]
    assert app.extensions["services"].db.execute("PRAGMA foreign_key_check").fetchall() == []
    lecturer.post(f"/api/l/courses/{course}/delete")  # also when a summary has no lecture any more
    assert dump(app)["materials"] == []


def test_a_course_can_be_renamed(app):
    lecturer = sign_up(app)
    course = course_of(lecturer)
    assert lecturer.post(f"/api/l/courses/{course['id']}/rename", json={"name": "  "}).status_code == 400
    assert lecturer.post(f"/api/l/courses/{course['id']}/rename", json={"name": " OOP 2027 "}).json["ok"]
    after = course_of(lecturer)
    assert after["name"] == "OOP 2027" and after["join_code"] == course["join_code"]  # the printed QR still works


def test_deleting_a_course_and_an_account_leaves_nothing_behind(app):
    other = sign_up(app, "other@test.example")
    fill(app, other)
    others_data = dump(app)
    c = sign_up(app)
    fill(app, c)
    c.post("/api/l/settings", json={"provider": "google", "model": "m", "api_key": "k"})
    c.post("/api/l/courses", json={"name": "Second", "names": "Noa Levi"})  # Noa stays, in the second course
    c.post(f"/api/l/courses/{course_of(c)['id']}/delete")
    assert [x["name"] for x in c.get("/api/l/courses").json] == ["Second"]
    assert [r[2] for r in dump(app)["students"] if r[1] == 2] == ["Noa Levi"]
    assert c.post("/api/l/account/delete", json={"password": "wrong"}).status_code == 400
    assert c.post("/api/l/account/delete", json={"password": PASSWORD}).json["ok"]
    assert c.get("/api/l/courses").status_code == 401
    left = dump(app)
    others_data.pop("sqlite_sequence"), left.pop("sqlite_sequence")
    assert left == others_data


# ------------------------------------------------------------------ courses from before accounts
def old_file(path):
    conn = sqlite3.connect(path)
    conn.executescript(migrations.SCHEMA + migrations.INDEXES + """
        INSERT INTO courses VALUES (7, 'Old course', 1);
        INSERT INTO students VALUES ('Nabc', 'Noa Levi');
        INSERT INTO enrollments VALUES (7, 'Nabc');
        INSERT INTO devices VALUES ('noas-phone', 'Nabc', 1);
        INSERT INTO lectures VALUES (3, 7, 'L', 'open', 1, 1, NULL);
        INSERT INTO attendance VALUES (3, 'Nabc', 'present', 'sound', 1);
        INSERT INTO settings VALUES ('api_key', 'k'), ('model', 'm'), ('provider', 'google'), ('secret_key', 's');
        PRAGMA user_version = 4;""")
    conn.close()


def test_old_courses_are_taken_over_with_the_server_pin(tmp_path):
    old_file(tmp_path / "t.db")
    app = create_app(str(tmp_path / "t.db"), lecturer_pin="4242", llm=OfflineClient())
    assert sign_up(app, "stranger@test.example", course=None).get("/api/l/courses").json == []
    owner = sign_up(app, "owner@test.example", pin="4242", course=None)
    course = course_of(owner)
    assert (course["id"], course["name"], course["students"]) == (7, "Old course", 1) and len(course["join_code"]) == 7
    assert owner.get("/api/l/settings").json["key_set"]
    noa = app.test_client()
    noa.set_cookie("device", "noas-phone")  # her phone still works, without registering again
    assert noa.get("/api/lecture/3").json["status"] == "present"
    # someone with the PIN later just gets an empty account
    r = app.test_client().post("/api/auth/signup", json={"name": "X", "email": "x@test.example", "password": PASSWORD, "pin": "4242"})
    assert r.json["ok"] and app.extensions["services"].accounts.unclaimed() is None


def test_new_and_upgraded_files_have_the_same_shape(tmp_path):
    old_file(tmp_path / "old.db")

    def shape(name):
        db = dbmod.connect(str(tmp_path / name))
        plain = lambda sql: " ".join(re.sub(r"--[^\n]*", "", sql).split())  # without comments
        return sorted((r[0], plain(r[1])) for r in db.execute(
            "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    assert shape("old.db") == shape("new.db")
    assert set(OWNER_SQL) >= {"course_id", "lecture_id", "poll_id", "post_id", "reply_id", "material_id", "assignment_id"}


def test_password_reset_tool(tmp_path):
    import os
    app = create_app(str(tmp_path / "t.db"), llm=OfflineClient())
    sign_up(app)
    out = subprocess.run([sys.executable, str(Path(__file__).parent.parent / "tools" / "reset_password.py"), "lecturer@test.example"],
                         env={**os.environ, "DB_PATH": str(tmp_path / "t.db"), "PYTHONUTF8": "1"},
                         capture_output=True, encoding="utf-8", check=True).stdout
    new = re.search(r": (\S+)\n", out)[1]
    assert app.test_client().post("/api/auth/login", json={"email": "lecturer@test.example", "password": new}).json["ok"]
