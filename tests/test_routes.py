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
    assert lecturer.get(f"/api/l/lectures/{lid}").json["reports"][0]["visible_to_students"] == 0
    report = lecturer.get(f"/api/l/lectures/{lid}").json["reports"][0]["id"]
    lecturer.post(f"/api/l/materials/{report}", json={"visible": True})  # not even by mistake
    assert phone(app, "Noa Levi").get("/api/my/materials").json == []
    assert lecturer.get(f"/api/l/courses/{course_id(lecturer)}/materials").json == []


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


def edit(lecturer, course, **changes):
    return lecturer.post(f"/api/l/courses/{course}/students", json=changes)


def students(lecturer, course):
    return {s["name"]: s for s in lecturer.get(f"/api/l/courses/{course}/students").json}


def test_editing_the_list(app, lecturer):
    cid, lid = course_id(lecturer), new_open_lecture(lecturer)
    noa_phone, before = phone(app, "Noa Levi"), students(lecturer, cid)
    noa, dan = before["Noa Levi"], before["Daniel Cohen"]
    lecturer.post(f"/api/l/lectures/{lid}/status", json={"student_id": noa["student_id"], "status": "present"})
    # two students swap numbers, one of them gets a new name, and a student is added: one save
    assert edit(lecturer, cid, changed=[{**noa, "name": "Noa Katz", "id_number": dan["id_number"]},
                                        {**dan, "id_number": noa["id_number"]}],
                added=[{"name": "Dana  Bar", "id_number": "12345678-2"}]).json["ok"]
    after = students(lecturer, cid)
    assert len(after) == 9 and after["Dana Bar"]["id_number"] == "123456782"
    assert after["Noa Katz"]["student_id"] == noa["student_id"] and after["Noa Katz"]["id_number"] == dan["id_number"]
    assert after["Noa Katz"]["registered"] and after["Noa Katz"]["marks"] == 1       # phone and attendance stay
    assert noa_phone.get("/api/me").json["name"] == "Noa Katz"


def test_a_mistake_in_an_edit_changes_nothing(app, lecturer):
    cid = course_id(lecturer)
    before = students(lecturer, cid)
    noa, dan = before["Noa Levi"], before["Daniel Cohen"]
    other = lecturer.post("/api/l/courses", json={"name": "Other", "names": "Gil Bar, 111111118"}).json["id"]
    gil = students(lecturer, other)["Gil Bar"]
    for change, message in [
            (dict(changed=[{**noa, "id_number": "12"}]), "5 to 9 digits"), (dict(changed=[{**noa, "name": " "}]), "needs a name"),
            (dict(changed=[{**noa, "id_number": dan["id_number"]}]), "twice"),
            (dict(changed=[{**noa, "id_number": gil["id_number"]}]), "another course"),
            (dict(added=[{"name": "Noa Levi", "id_number": ""}]), "twice"),
            (dict(changed=[gil]), "another window"), (dict(removed=[gil["student_id"]]), "another window")]:
        r = edit(lecturer, cid, **{"removed": [dan["student_id"]], **change} if "changed" not in change else change)
        assert r.status_code == 400 and message in r.json["error"], (change, r.json)
    assert students(lecturer, cid) == before
    assert edit(lecturer, cid, added=[{"name": "Gil Bar", "id_number": gil["id_number"]}]).json["ok"]  # one person, two courses
    assert students(lecturer, cid)["Gil Bar"]["student_id"] == gil["student_id"]


def test_removing_a_student(app, lecturer):
    cid, lid = course_id(lecturer), new_open_lecture(lecturer)
    lecturer.post(f"/api/l/courses", json={"name": "Second", "names": f"Daniel Cohen, {ID_OF['Daniel Cohen']}"})
    noa, dan = phone(app, "Noa Levi"), phone(app, "Daniel Cohen")
    pid = lecturer.post(f"/api/l/lectures/{lid}/polls", json={"title": "P", "questions": [{"text": "?", "kind": "text"}]}).json["id"]
    lecturer.post(f"/api/l/polls/{pid}", json={"action": "launch"})
    aid = lecturer.post(f"/api/l/courses/{cid}/assignments", data={"title": "A", "text": "task"}).json["id"]
    question = noa.get(f"/api/lecture/{lid}").json["polls"][0]["questions"][0]["id"]
    for p in (noa, dan):
        post = p.post(f"/api/lecture/{lid}/post", json={"text": "hi"}).json["id"]
        noa.post(f"/api/post/{post}/upvote"), dan.post(f"/api/post/{post}/upvote")
        p.post("/api/answer", json={"question_id": question, "text": "answer"})
        p.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")})
    ids = {n: s["student_id"] for n, s in students(lecturer, cid).items()}
    for name in ("Noa Levi", "Daniel Cohen"):
        lecturer.post(f"/api/l/lectures/{lid}/status", json={"student_id": ids[name], "status": "present"})
    lecturer.post(f"/api/l/posts/{post}/reply", json={"text": "answer"})
    assert edit(lecturer, cid, removed=[ids["Noa Levi"], ids["Daniel Cohen"]]).json["ok"]
    db = app.extensions["services"].db
    for table in ("attendance", "answers", "upvotes", "posts", "submissions", "replies"):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert noa.get("/api/me").json == {"registered": False}      # gone; Daniel is still in the second course
    assert dan.get("/api/me").json["registered"] and dan.get(f"/api/lecture/{lid}").status_code == 404
    assert len(students(lecturer, cid)) == 6 and not db.execute("PRAGMA foreign_key_check").fetchall()


def test_editing_an_assignment_keeps_the_submissions(app, lecturer):
    aid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/assignments",
                        data={"title": "HW", "text": "task", "deadline": "1"}).json["id"]
    noa = phone(app, "Noa Levi")
    noa.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")})
    late = lambda: lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]["late"]
    assert late()
    assert lecturer.post(f"/api/l/assignments/{aid}", data={"title": " ", "text": "x"}).status_code == 400
    assert lecturer.post(f"/api/l/assignments/{aid}", data={"title": "HW 1", "text": "new task"}).json["ok"]
    seen = noa.get("/api/my/assignments").json[0]
    assert (seen["title"], seen["instructions"], seen["deadline"]) == ("HW 1", "new task", None) and not late()


def test_submitting_a_github_link(app, lecturer):
    """The link is saved as it is. Without an AI key nothing is downloaded."""
    aid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/assignments", data={"title": "HW", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi")
    send = lambda link: noa.post(f"/api/my/assignments/{aid}/submit", data={"link": link})
    for bad in ("https://evil.example/a/b", "https://github.com.evil.example/a/b", "https://github.com@evil.example/a/b",
                "javascript:alert(1)//github.com/a/b", "https://github.com/noa", "hello"):
        assert send(bad).status_code == 400, bad
    assert lecturer.get(f"/api/l/assignments/{aid}").json["submissions"] == []
    sent = send(" github.com/noa/hw/tree/main/src ").json["submission"]
    assert sent["filename"] == "https://github.com/noa/hw/tree/main/src"
    assert lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]["filename"] == sent["filename"]
    assert app.extensions["services"].assignments.peers(aid, "someone else") == []  # a link nobody read is nothing to compare with


def test_comparing_only_when_the_button_is_pressed(app, lecturer):
    aid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/assignments", data={"title": "HW", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi")
    assert noa.post(f"/api/my/assignments/{aid}/compare", json={}).status_code == 400  # nothing submitted
    sent = noa.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")}).json["submission"]
    assert sent["comparison"] is None
    assert "אין למי להשוות" in noa.post(f"/api/my/assignments/{aid}/compare", json={}).json["submission"]["comparison"]
    row = lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]
    assert row["comparison"] is None
    compare = lambda who, **data: who.post(f"/api/l/assignments/{aid}/compare", json=data)
    assert "אין למי להשוות" in compare(lecturer, student_id=row["student_id"]).json["comparison"]
    assert compare(lecturer, student_id="nobody").status_code == 400 and compare(noa).status_code == 401


SCAN = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"  # a PDF without any text


def test_an_assignment_file_reaches_students_as_it_is(app, lecturer):
    base = f"/api/l/courses/{course_id(lecturer)}/assignments"
    send = lambda url, name=None, data=b"", **form: lecturer.post(
        url, data=form | ({"file": (io.BytesIO(data), name)} if name else {}))
    made = send(base, "מטלה 1.pdf", SCAN, title="HW").json
    assert made["ok"] and made["ai_can_read"] is False  # a scan is allowed, and the lecturer is told
    noa, url = phone(app, "Noa Levi"), f"/api/my/assignments/{made['id']}/file"
    seen = noa.get("/api/my/assignments").json[0]
    assert (seen["file_name"], seen["instructions"]) == ("מטלה 1.pdf", "")  # nothing is extracted for the student
    got = noa.get(url)
    assert got.data == SCAN and got.mimetype == "application/pdf" and "inline" in got.headers["Content-Disposition"]
    assert phone_without_class(app).get(url).status_code == 401
    assert app.test_client().get(f"/api/l/assignments/{made['id']}/file").status_code == 401
    edit = f"/api/l/assignments/{made['id']}"
    assert send(edit, title="HW 2", text="").json["ok"] and noa.get(url).data == SCAN  # the file stays
    assert send(edit, title="HW 2", remove_file="true").status_code == 400            # nothing would be left
    assert send(edit, "task.txt", b"Write a queue", title="HW 2").json["ai_can_read"]
    assert "attachment" in noa.get(url).headers["Content-Disposition"]
    assert send(edit, title="HW 2", text="typed", remove_file="true").json["ok"] and noa.get(url).status_code == 404
    for name, data in (("page.html", b"<script>"), ("fake.pdf", b"<script>")):
        assert send(base, name, data, title="X").status_code == 400


def phone_without_class(app):
    return app.test_client()


def test_the_ai_gets_the_text_of_the_file(app, lecturer):
    hw = app.extensions["services"].assignments
    cid = course_id(lecturer)
    both = hw.create(cid, "A", "Be brief", file=("task.txt", b"Write a queue"))
    assert hw.for_ai(both) == "Be brief\n\nWrite a queue"
    assert "לא יכול לקרוא את קובץ המטלה" in hw.for_ai(hw.create(cid, "B", "", file=("scan.pdf", SCAN)))


def test_the_lecturer_opens_the_file_a_student_submitted(app, lecturer):
    aid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/assignments", data={"title": "HW", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi")
    submit = lambda name, data: noa.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(data), name)})
    submit("work.py", b"print(1)")
    row = lambda: lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]
    url = f"/api/l/assignments/{aid}/submission-file?student={row()['student_id']}"
    assert row()["has_file"] and lecturer.get(url).data == b"print(1)"
    assert "attachment" in lecturer.get(url).headers["Content-Disposition"]  # code never runs as a page
    assert noa.get(url).status_code == 401
    submit("work.py", b"print(2)")
    assert lecturer.get(url).data == b"print(2)"
    noa.post(f"/api/my/assignments/{aid}/submit", data={"link": "github.com/noa/hw"})
    assert not row()["has_file"] and lecturer.get(url).status_code == 404


def add_material(lecturer, name, data=b"%PDF-1.4 x", visible="true"):
    return lecturer.post(f"/api/l/courses/{course_id(lecturer)}/materials",
                         data={"file": (io.BytesIO(data), name), "text": "", "visible": visible})


def test_material_files_are_shared_as_they_are(app, lecturer):
    assert add_material(lecturer, "slides.pdf").json["ok"] and add_material(lecturer, "private.pdf", visible="false").json["ok"]
    assert add_material(lecturer, "page.html").status_code == 400 and add_material(lecturer, "empty.pdf", b"").status_code == 400
    noa = phone(app, "Noa Levi")
    shared = noa.get("/api/my/materials").json  # without any lecture
    assert [(m["title"], m["file_name"], m["size"]) for m in shared] == [("slides", "slides.pdf", 10)]
    url = lambda mid: f"/api/my/materials/{mid}/file"
    assert noa.get(url(shared[0]["id"])).data == b"%PDF-1.4 x"
    assert "inline" in noa.get(url(shared[0]["id"])).headers["Content-Disposition"]
    assert "attachment" in noa.get(url(shared[0]["id"]) + "?download=1").headers["Content-Disposition"]
    everything = lecturer.get(f"/api/l/courses/{course_id(lecturer)}/materials").json
    hidden = next(m["id"] for m in everything if m["file_name"] == "private.pdf")
    assert noa.get(url(hidden)).status_code == 404 and lecturer.get(f"/api/l/materials/{hidden}/file").status_code == 200
    assert noa.get(url(999)).status_code == 404
    assert app.test_client().get(url(shared[0]["id"])).status_code in (401, 404)


def test_materials_are_sorted_like_a_person_would(app, lecturer):
    for name in ("הרצאה 10.pdf", "הרצאה 9.pdf", "Lecture 2.pdf", "lecture 11.pdf", "3.pdf"):
        add_material(lecturer, name)
    assert [m["title"] for m in phone(app, "Noa Levi").get("/api/my/materials").json] == [
        "3", "Lecture 2", "lecture 11", "הרצאה 9", "הרצאה 10"]


def test_materials_can_be_renamed_hidden_and_deleted(app, lecturer):
    mid, noa = add_material(lecturer, "a.pdf").json["id"], phone(app, "Noa Levi")
    assert lecturer.post(f"/api/l/materials/{mid}", json={"title": " "}).status_code == 400
    assert lecturer.post(f"/api/l/materials/{mid}", json={"title": "Formulas"}).json["ok"]
    assert noa.get("/api/my/materials").json[0]["title"] == "Formulas"
    lecturer.post(f"/api/l/materials/{mid}", json={"visible": False})
    assert noa.get("/api/my/materials").json == [] and noa.get(f"/api/my/materials/{mid}/file").status_code == 404
    lecturer.post(f"/api/l/materials/{mid}/delete")
    assert lecturer.get(f"/api/l/courses/{course_id(lecturer)}/materials").json == []


def test_a_lecture_summary_appears_in_the_course_materials(app, lecturer):
    lid = new_open_lecture(lecturer, "UML")
    lecturer.post(f"/api/l/lectures/{lid}/summary", data={"text": "Today we learn about classes. " * 10, "visible": "true"})
    assert phone(app, "Noa Levi").get("/api/my/materials").json[0]["title"] == "Summary: UML"
    assert lecturer.get(f"/api/l/lectures/{lid}").json["reports"][0]["kind"] == "summary"


def test_a_full_server_still_accepts_work(app, lecturer, monkeypatch):
    aid = lecturer.post(f"/api/l/courses/{course_id(lecturer)}/assignments", data={"title": "HW", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi")
    monkeypatch.setattr(type(app.extensions["services"].db), "has_room", lambda self, size: False)
    assert noa.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")}).json["ok"]
    assert not lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]["has_file"]
    full = lecturer.post(f"/api/l/assignments/{aid}", data={"title": "HW", "file": (io.BytesIO(b"task"), "t.txt")})
    assert full.status_code == 400 and "no room" in full.json["error"]


def test_homework_in_the_excel_file(app, lecturer):
    from openpyxl import load_workbook
    cid = course_id(lecturer)
    aid = lecturer.post(f"/api/l/courses/{cid}/assignments", data={"title": "=HW", "text": "task", "deadline": "1"}).json["id"]
    phone(app, "Noa Levi").post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"work"), "w.txt")})
    sheet = load_workbook(io.BytesIO(lecturer.get(f"/api/l/courses/{cid}/export.xlsx").data))["Homework"]
    rows = {r[0]: r for r in sheet.iter_rows(values_only=True)}
    assert rows["Noa Levi"][-1] == "1 of 1" and "(late)" in rows["Noa Levi"][-2]
    assert sheet.cell(1, len(rows["Name"]) - 1).data_type == "s"  # "=HW" is text, not a formula
