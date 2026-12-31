"""Things that went wrong, or could, in the middle of a real class: the Excel file, AI during a check-in, guessing IDs."""
import io

import pytest
from openpyxl import load_workbook

from app import create_app
from app.jobs import JobRunner
from app.llm import LLMClient
from app.login import AttemptLimiter
from helpers import ID_OF, course_of, phone, sign_up


class FakeAI(LLMClient):
    name = "fake"

    def __init__(self):
        super().__init__()
        self.calls = 0

    def complete(self, system, prompt):
        self.calls += 1
        return "משוב קצר בעברית"


@pytest.fixture
def ai():
    return FakeAI()


@pytest.fixture
def app(tmp_path, ai):
    return create_app(str(tmp_path / "test.db"), llm=ai)


@pytest.fixture
def lecturer(app):
    return sign_up(app)


def open_lecture(lecturer, title="L"):
    lid = lecturer.post(f"/api/l/courses/{course_of(lecturer)['id']}/lectures", json={"title": title}).json["id"]
    lecturer.post(f"/api/l/lectures/{lid}/state", json={"action": "open"})
    return lid


def start_check_in(lecturer, lid):
    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "start", "channel": "sound"})
    return lecturer.post(f"/api/l/lectures/{lid}/token", json={}).json["token"]


def new_assignment(lecturer):
    return lecturer.post(f"/api/l/courses/{course_of(lecturer)['id']}/assignments",
                         data={"title": "HW", "text": "Write a stack"}).json["id"]


def submit(student, aid):
    return student.post(f"/api/my/assignments/{aid}/submit", data={"file": (io.BytesIO(b"def push(): pass"), "work.py")}).json


# ------------------------------------------------------------------ Excel
@pytest.mark.parametrize("title", ["Lecture 2: UML", "What is OOP?", "a/b\\c*d[e]", "x" * 60, "It's a 28 character title 'q'"])
def test_excel_works_with_any_lecture_title(app, lecturer, title):
    open_lecture(lecturer, title)
    r = lecturer.get(f"/api/l/courses/{course_of(lecturer)['id']}/export.xlsx")
    assert r.status_code == 200
    book = load_workbook(io.BytesIO(r.data))
    assert book["Overview"]["C1"].value.endswith(title)  # the full title is still in the overview


def test_excel_works_with_invisible_characters_in_a_post(app, lecturer):
    lid = open_lecture(lecturer)
    phone(app, "Noa Levi", course_of(lecturer)["join_code"]).post(f"/api/lecture/{lid}/post", json={"text": "copied\x0btext"})
    r = lecturer.get(f"/api/l/courses/{course_of(lecturer)['id']}/export.xlsx")
    assert r.status_code == 200
    assert load_workbook(io.BytesIO(r.data))["Forum"]["D2"].value == "copiedtext"


# ------------------------------------------------------------------ AI and check-in on a host without threads
def test_ai_waits_for_the_check_in_on_a_host_without_threads(app, lecturer, ai):
    svc = app.extensions["services"]
    svc.jobs = JobRunner(background=False)
    aid, lid = new_assignment(lecturer), open_lecture(lecturer)
    student = phone(app, "Noa Levi", course_of(lecturer)["join_code"])
    start_check_in(lecturer, lid)

    s = submit(student, aid)["submission"]
    assert s["waiting"] and s["review"] is None and ai.calls == 0
    assert len(lecturer.get(f"/api/l/assignments/{aid}").json["submissions"]) == 1  # the work itself is in
    assert student.post(f"/api/my/assignments/{aid}/compare", json={}).status_code == 409
    for path in (f"/api/l/lectures/{lid}/feedback", f"/api/l/lectures/{lid}/summary"):
        assert lecturer.post(path, data={"text": "hello class"}).status_code == 409
    assert ai.calls == 0

    lecturer.post(f"/api/l/lectures/{lid}/checkin", json={"action": "stop"})
    s = student.post(f"/api/my/assignments/{aid}/review", json={}).json["submission"]
    assert "waiting" not in s and "משוב" in s["review"]


def test_a_forgotten_check_in_does_not_block_the_ai(app, lecturer, ai):
    svc = app.extensions["services"]
    svc.jobs = JobRunner(background=False)
    aid, lid = new_assignment(lecturer), open_lecture(lecturer)
    start_check_in(lecturer, lid)
    now = svc.attendance.clock()
    svc.attendance.clock = lambda: now + 60  # the laptop was closed, so no new codes
    student = phone(app, "Noa Levi", course_of(lecturer)["join_code"])
    assert "משוב" in submit(student, aid)["submission"]["review"]


def test_ai_does_not_wait_on_a_host_with_threads(app, lecturer, ai):
    app.extensions["services"].jobs = JobRunner(background=True)
    aid, lid = new_assignment(lecturer), open_lecture(lecturer)
    start_check_in(lecturer, lid)
    student = phone(app, "Noa Levi", course_of(lecturer)["join_code"])
    assert "משוב" in submit(student, aid)["submission"]["review"]


# ------------------------------------------------------------------ guessing ID numbers
def test_guessing_id_numbers_is_limited_per_class(app, lecturer):
    code = course_of(lecturer)["join_code"]
    stranger = app.test_client()
    answers = [stranger.post("/api/register", json={"class": code, "id_number": str(100000000 + i)}).status_code for i in range(45)]
    assert answers == [400] * 40 + [429] * 5
    other = sign_up(app, "other@test.example")  # another class is not affected
    assert phone(app, "Noa Levi", course_of(other)["join_code"])


def test_only_mistakes_are_counted():
    now = [0.0]
    limiter = AttemptLimiter(2, 60, clock=lambda: now[0])
    assert not limiter.blocked("a")
    limiter.failed("a")
    now[0] = 61  # an old mistake is forgotten
    limiter.failed("a")
    assert not limiter.blocked("a")
    limiter.failed("a")
    assert limiter.blocked("a") and not limiter.blocked("b")
    now[0] = 122
    assert not limiter.blocked("a")


# ------------------------------------------------------------------ who did not submit
def test_the_lecturer_sees_who_did_not_submit(app, lecturer):
    aid = new_assignment(lecturer)
    submit(phone(app, "Noa Levi", course_of(lecturer)["join_code"]), aid)
    missing = lecturer.get(f"/api/l/assignments/{aid}").json["missing"]
    assert "Noa Levi" not in missing and len(missing) == len(ID_OF) - 1
