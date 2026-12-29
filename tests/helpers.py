"""Shared by the tests that go through the HTTP API."""
from pathlib import Path

SAMPLE = (Path(__file__).parent.parent / "data" / "sample_roster.csv").read_text(encoding="utf-8")
PASSWORD = "correct horse"


def sign_up(app, email="lecturer@test.example", pin="", course="Intro to Software Engineering"):
    """A signed-in lecturer with one course of the fictional sample students."""
    c = app.test_client()
    r = c.post("/api/auth/signup", json={"name": "Test Lecturer", "email": email, "password": PASSWORD, "pin": pin})
    assert r.json["ok"], r.json
    if course:
        assert c.post("/api/l/courses", json={"name": course, "names": SAMPLE}).json["count"] == 8
    return c


def course_of(lecturer):
    return lecturer.get("/api/l/courses").json[0]


def phone(app, name, code):
    c = app.test_client()
    r = c.post("/api/register", json={"name": name, "class": code})
    assert r.json["ok"], r.json
    return c
