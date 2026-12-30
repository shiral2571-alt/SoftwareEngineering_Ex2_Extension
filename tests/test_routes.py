"""Integration tests through the HTTP API (Flask test client) — the same calls the phone and laptop pages make."""
import io

import pytest
from openpyxl import load_workbook

import helpers
from app import create_app
from app.llm import OfflineClient
from helpers import ID_OF, course_of, sign_up


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "test.db"), lecturer_pin="4242", llm=OfflineClient())


@pytest.fixture
def lecturer(app):
    return sign_up(app)


def course_id(lecturer):
    return course_of(lecturer)["id"]


def class_code(app):
    return app.extensions["services"].courses.get(1)["join_code"]


def new_open_lecture(lecturer, title="L"):
    lid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/lectures", json={"title": title}).json["id"]
    lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
    return lid


def phone(app, name):
    return helpers.phone(app, name, class_code(app))


def test_full_sound_check_in_flow(app, lecturer):
    lid = new_open_lecture(lecturer, "SOLID")
    p = app.test_client()
    assert p.get("/api/me").json == {"registered": False}
    assert p.post("/api/register", json={"id_number": "123456789", "class": class_code(app)}).status_code == 400
    r = p.post("/api/register", json={"id_number": ID_OF["Noa Levi"], "class": class_code(app)})
    assert r.json["ok"] and "HttpOnly" in r.headers["Set-Cookie"]

    assert lecturer.post(f"/api/l/lectures/{lid}/token", json={}).status_code == 409  # no window yet
    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "sound"})
    assert p.get(f"/api/lecture/{lid}").json["checkin"] == "sound"
    token = lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]
    assert p.post("/api/heard", json={"token": token}).json["message"] == "Checked in"
    row = next(r for r in lecturer.get(f"/api/l/lectures/{lid}").json["rows"] if r["name"] == "Noa Levi")
    assert row["status"] == "present" and row["registered"]


def test_drafts_are_hidden_from_students(app, lecturer):
    lid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/lectures", json={"title": "Secret"}).json["id"]
    p = phone(app, "Noa Levi")
    assert p.get("/api/me").json["lectures"] == []
    assert p.get(f"/api/lecture/{lid}").status_code == 404
    lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
    assert [l["id"] for l in p.get("/api/me").json["lectures"]] == [lid]


def test_lifecycle_errors_are_reported(app, lecturer):
    lid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/lectures", json={"title": "X"}).json["id"]
    assert lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "close"}).status_code == 409


def test_second_phone_cannot_take_a_registered_name(app, lecturer):
    first = phone(app, "Noa Levi")
    second = app.test_client()
    r = second.post("/api/register", json={"id_number": ID_OF["Noa Levi"], "class": class_code(app)})
    assert r.status_code == 409 and "another phone" in r.json["error"]
    lid = new_open_lecture(lecturer)
    noa = next(x for x in lecturer.get(f"/api/l/lectures/{lid}").json["rows"] if x["name"] == "Noa Levi")
    lecturer.post("/api/l/devices/reset", json={"student_id": noa["student_id"]})
    assert second.post("/api/register", json={"id_number": ID_OF["Noa Levi"], "class": class_code(app)}).json["ok"]


def test_phone_cannot_switch_student_after_check_in(app, lecturer):
    lid = new_open_lecture(lecturer)
    p = phone(app, "Noa Levi")
    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "sound"})
    p.post("/api/heard", json={"token": lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]})
    assert p.post("/api/register", json={"id_number": ID_OF["Daniel Cohen"], "class": class_code(app)}).status_code == 409


def test_qr_scan_before_registering(app, lecturer):
    lid = new_open_lecture(lecturer)
    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "qr"})
    token = lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]
    p = app.test_client()
    assert p.get(f"/j/{token}").status_code == 302
    p.post("/api/register", json={"id_number": ID_OF["Daniel Cohen"], "class": class_code(app)})
    assert p.get(f"/api/lecture/{lid}").json["status"] == "present"


def test_manual_late_status(app, lecturer):
    lid = new_open_lecture(lecturer)
    sid = lecturer.get(f"/api/l/lectures/{lid}").json["rows"][0]["student_id"]
    assert lecturer.post(f"/api/l/lectures/{lid}/status", json={"student_id": sid, "status": "late"}).json["ok"]
    assert lecturer.post(f"/api/l/lectures/{lid}/status", json={"student_id": sid, "status": "x"}).status_code == 400


def test_poll_prepared_in_draft_then_answered(app, lecturer):
    lid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/lectures", json={"title": "L"}).json["id"]
    pid = lecturer.post(f"/api/l/lectures/{lid}/polls", json={
        "title": "Check", "show_correct": True,
        "questions": [{"text": "2+2?", "kind": "quiz", "options": ["3", "4"], "correct": 1},
                      {"text": "Comments?", "kind": "text"}]}).json["id"]
    lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
    p = phone(app, "Noa Levi")
    assert p.get(f"/api/lecture/{lid}").json["polls"] == []          # not launched yet
    lecturer.post(f"/api/l/polls/{pid}", json={"action": "launch"})
    qs = p.get(f"/api/lecture/{lid}").json["polls"][0]["questions"]
    assert p.post("/api/answer", json={"question_id": qs[0]["id"], "option": 1}).json["ok"]
    assert p.post("/api/answer", json={"question_id": qs[1]["id"], "text": "More examples"}).json["ok"]
    assert p.get(f"/api/lecture/{lid}").json["polls"][0]["questions"][0]["correct"] == 1
    result = lecturer.get(f"/api/l/lectures/{lid}").json["polls"][0]["questions"]
    assert result[0]["percent_correct"] == 100 and result[1]["texts"] == ["More examples"]


def test_absent_student_can_still_participate(app, lecturer):
    lid = new_open_lecture(lecturer)
    p = phone(app, "Daniel Cohen")  # never checked in (e.g. watching from home)
    assert p.post(f"/api/lecture/{lid}/post", json={"text": "Question from home", "anonymous": False}).json["ok"]
    assert p.get(f"/api/lecture/{lid}").json["status"] == "absent"


def test_forum_round_trip(app, lecturer):
    lid = new_open_lecture(lecturer)
    p = phone(app, "Noa Levi")
    p.post(f"/api/lecture/{lid}/post", json={"text": "Slower please", "anonymous": True})
    post = lecturer.get(f"/api/l/lectures/{lid}").json["forum"][0]
    assert post["author"] == "Anonymous"
    lecturer.post(f"/api/l/posts/{post['id']}/reply", json={"text": "Sure!"})
    assert p.post(f"/api/post/{post['id']}/upvote").json["upvoted"]
    seen = p.get(f"/api/lecture/{lid}").json["forum"][0]
    assert seen["replies"][0]["text"] == "Sure!" and seen["votes"] == 1


def test_settings_never_expose_the_key(lecturer):
    r = lecturer.post("/api/l/settings", json={"provider": "google", "model": "gemini-3.5-flash-lite",
                                              "api_key": "AIza-very-secret-key-9876"})
    assert r.json["ok"] and "secret" not in r.get_data(as_text=True)
    assert "secret" not in lecturer.get("/api/l/settings").get_data(as_text=True)


def test_feedback_is_saved_as_private_material(app, lecturer):
    lid = new_open_lecture(lecturer)
    vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:20.000\nUm today we learn about interfaces and classes.\n"
    r = lecturer.post(f"/api/l/lectures/{lid}/feedback", data={"text": vtt})
    assert r.json["ok"]
    assert lecturer.get(f"/api/l/lectures/{lid}").json["materials"][0]["visible_to_students"] == 0
    assert phone(app, "Noa Levi").get(f"/api/lecture/{lid}").json["materials"] == []


def test_excel_download(lecturer):
    new_open_lecture(lecturer)
    r = lecturer.get(f"/api/l/courses/{course_id(lecturer)}/export.xlsx")
    assert r.status_code == 200 and r.data[:2] == b"PK"  # xlsx is a zip file


def test_public_address_for_qr_codes(app, lecturer):
    # FR-4.6a: QR codes use a saved https address, so the laptop can stay on localhost.
    assert lecturer.get("/api/l/public-url").json["public_url"] == ""
    r = lecturer.post("/api/l/public-url", json={"public_url": " https://abc-def.trycloudflare.com/lecturer?x=1 "})
    assert r.json["public_url"] == "https://abc-def.trycloudflare.com"          # only the origin is kept
    assert lecturer.post("/api/l/public-url", json={"public_url": "http://abc.com"}).status_code == 400  # no mic on http
    assert lecturer.post("/api/l/public-url", json={"public_url": ""}).json["public_url"] == ""
    assert app.test_client().get("/api/l/public-url").status_code == 401        # lecturer only


def test_student_submits_homework_and_lecturer_sees_it(app, lecturer):
    cid = course_id(lecturer)
    r = lecturer.post(f"/api/l/courses/{cid}/assignments", data={"title": "HW3", "text": "Write about the revolution",
                                                                  "deadline": "9999999999"})
    aid = r.json["id"]
    p = phone(app, "Noa Levi")
    assert p.get("/api/my/assignments").json[0]["submission"] is None
    import io as _io
    up = p.post(f"/api/my/assignments/{aid}/submit", data={"file": (_io.BytesIO(b"My essay text"), "essay.txt")},
                content_type="multipart/form-data")
    assert up.json["ok"] and up.json["submission"]["filename"] == "essay.txt" and "Model:" in up.json["submission"]["review"]
    bad = p.post(f"/api/my/assignments/{aid}/submit", data={"file": (_io.BytesIO(b"\xff"), "x.jpg")},
                 content_type="multipart/form-data")
    assert bad.status_code == 400
    subs = lecturer.get(f"/api/l/assignments/{aid}").json["submissions"]
    assert subs[0]["name"] == "Noa Levi" and not subs[0]["late"]
    other_course = lecturer.post("/api/l/courses", json={"name": "Other"}).json["id"]
    oid = lecturer.post(f"/api/l/courses/{other_course}/assignments", data={"title": "X", "text": "Y"}).json["id"]
    assert p.post(f"/api/my/assignments/{oid}/review").status_code == 404   # not this student's course


def test_id_numbers_are_needed_and_never_sent_to_phones(app, lecturer):
    lid = new_open_lecture(lecturer)
    code, number = class_code(app), ID_OF["Noa Levi"]
    p = app.test_client()
    assert p.post("/api/register", json={"name": "Noa Levi", "class": code}).status_code == 400  # a name is not enough
    assert p.post("/api/register", json={"id_number": number, "class": code}).json["name"] == "Noa Levi"
    p.post(f"/api/lecture/{lid}/post", json={"text": "hi"})
    for page in (p.get("/api/me"), p.get(f"/api/lecture/{lid}"), p.get(f"/api/class/{code}")):
        assert number not in page.get_data(as_text=True)
    row = next(r for r in lecturer.get(f"/api/l/lectures/{lid}").json["rows"] if r["name"] == "Noa Levi")
    assert row["id_number"] == number
    book = load_workbook(io.BytesIO(lecturer.get(f"/api/l/courses/{course_id(lecturer)}/export.xlsx").data))
    assert number in [c.value for c in book["Overview"]["B"]]  # the lecturer's own file has it


def test_a_list_without_id_numbers_works_by_name(app, lecturer):
    cid = lecturer.post("/api/l/courses", json={"name": "Names", "names": "Dana Katz\nGil Bar"}).json["id"]
    code = app.extensions["services"].courses.get(cid)["join_code"]
    p = app.test_client()
    shown = p.get(f"/api/class/{code}").json
    assert not shown["by_id"] and shown["names"] == ["Dana Katz", "Gil Bar"]
    assert p.post("/api/register", json={"name": "dana katz", "class": code}).json["ok"]


def test_lecturer_writes_in_the_forum(app, lecturer):
    lid = new_open_lecture(lecturer)
    p = phone(app, "Noa Levi")
    p.post(f"/api/lecture/{lid}/post", json={"text": "question", "anonymous": True})
    p.post(f"/api/post/{p.get(f'/api/lecture/{lid}').json['forum'][0]['id']}/upvote")
    assert lecturer.post(f"/api/l/lectures/{lid}/posts", json={"text": " "}).status_code == 400
    assert lecturer.post(f"/api/l/lectures/{lid}/posts", json={"text": "Exam on Sunday"}).json["ok"]
    seen = p.get(f"/api/lecture/{lid}").json["forum"]  # the lecturer's post is first, above a post with votes
    assert [(x["author"], x["lecturer"]) for x in seen] == [("Lecturer", True), ("Anonymous", False)]
    p.post(f"/api/lecture/{lid}/post", json={"text": "I am the lecturer", "lecturer": True, "by_lecturer": 1})
    assert sum(x["lecturer"] for x in p.get(f"/api/lecture/{lid}").json["forum"]) == 1  # a student can't pretend


def test_students_delete_only_their_own_posts(app, lecturer):
    lid = new_open_lecture(lecturer)
    noa, dan = phone(app, "Noa Levi"), phone(app, "Daniel Cohen")
    named = noa.post(f"/api/lecture/{lid}/post", json={"text": "named"}).json
    secret = noa.post(f"/api/lecture/{lid}/post", json={"text": "secret", "anonymous": True}).json
    official = lecturer.post(f"/api/l/lectures/{lid}/posts", json={"text": "official"}).json
    lecturer.post(f"/api/l/posts/{named['id']}/reply", json={"text": "answer"})
    for post in (named, secret, official):
        assert dan.post(f"/api/post/{post['id']}/delete", json={"key": "guess"}).status_code == 403
    assert noa.post(f"/api/post/{secret['id']}/delete", json={"key": named["delete_key"]}).status_code == 403
    assert app.test_client().post(f"/api/post/{named['id']}/delete", json={}).status_code == 401
    assert noa.post(f"/api/post/{named['id']}/delete", json={}).json["ok"]
    assert noa.post(f"/api/post/{secret['id']}/delete", json={"key": secret["delete_key"]}).json["ok"]
    assert [p["text"] for p in noa.get(f"/api/lecture/{lid}").json["forum"]] == ["official"]
