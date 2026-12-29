"""Courses and their rosters. Loaded from a file, not from Moodle (SRS CON-1, FR-2.x).

The lecturer's real list has **names only**: student ID numbers were removed for privacy (SRS D-3).
Every student gets an internal key derived from the name. ID numbers in a file are ignored.
A student who appears in two courses of one lecturer is the same person (same name → same key → same phone).
Two lecturers never share a student, even with the same name: otherwise one could reset the other's phones (D-29).
"""
import hashlib
import re
import secrets
import sqlite3
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .name_finder import is_header, names_from_file


@dataclass(frozen=True)
class Student:
    student_id: str  # internal key, never a real ID number
    name: str


def normalize_name(name: str) -> str:
    """'  noa   LEVI ' and 'Noa Levi' are the same person."""
    return " ".join(unicodedata.normalize("NFC", name).split()).casefold()


def key_for_name(name: str) -> str:
    """Stable internal key, so re-importing the same list keeps past attendance attached (FR-2.3)."""
    return "N" + hashlib.sha1(normalize_name(name).encode("utf-8")).hexdigest()[:10]


def student_key(lecturer_id: int, key: str) -> str:
    return f"{lecturer_id}:{key}"


JOIN_ALPHABET = "ACDEFGHJKMNPQRTUVWXY34679"  # no look-alikes, as in attendance.py


def new_join_code() -> str:
    return "".join(secrets.choice(JOIN_ALPHABET) for _ in range(7))


# ------------------------------------------------------------------ sources (Open/Closed: add Moodle later)
class RosterSource(ABC):
    """Where a student list comes from."""

    @abstractmethod
    def load(self) -> list[Student]: ...


def students_from(names: list[str]) -> list[Student]:
    seen = set()
    for name in names:
        if normalize_name(name) in seen:
            raise ValueError(f"The name '{name}' appears twice — add something to tell them apart")
        seen.add(normalize_name(name))
    return [Student(key_for_name(n), n) for n in names]


class FileRosterSource(RosterSource):
    """An Excel or CSV file; name_finder.py finds the names in it."""

    def __init__(self, data: bytes):
        self.data = data

    def load(self) -> list[Student]:
        return students_from(names_from_file(self.data)[0])


class PastedRosterSource(RosterSource):
    """Names as text, one student per line; also cells copied from Excel. ID numbers are left out (D-3)."""

    def __init__(self, text: str):
        self.text = text

    def load(self) -> list[Student]:
        names = []
        for line in self.text.splitlines():
            cells = [" ".join(c.split()) for c in re.split(r"[\t,;]", line) if c.strip()]
            if not names and cells and is_header(cells):
                continue
            name = " ".join(c for c in cells if not re.fullmatch(r"[\d\s.-]+", c))
            if name:
                names.append(name)
        return students_from(names)


# ------------------------------------------------------------------ courses
class CourseService:
    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    def create(self, lecturer_id: int, name: str) -> int:
        if not name.strip():
            raise ValueError("Course name is required")
        return self.db.execute("INSERT INTO courses(lecturer_id, name, join_code, created_at) VALUES (?, ?, ?, ?)",
                               (lecturer_id, name.strip(), new_join_code(), self.clock())).lastrowid

    def of_lecturer(self, lecturer_id: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS students "
            "FROM courses c WHERE c.lecturer_id = ? ORDER BY c.id", (lecturer_id,))]

    def by_code(self, code: str) -> dict | None:
        """The course of a class code (from the Join QR, or typed by hand)."""
        r = self.db.execute("SELECT * FROM courses WHERE join_code = ?", (code.strip().upper(),)).fetchone()
        return dict(r) if r else None

    def get(self, course_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        return dict(r) if r else None


class CourseRoster:
    """Students and enrollments."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def import_into(self, course_id: int, source: RosterSource) -> int:
        """Add the file's students to the course (existing students and their history are kept)."""
        students = source.load()
        owner = self.db.execute("SELECT lecturer_id FROM courses WHERE id = ?", (course_id,)).fetchone()[0]
        with self.db.transaction():  # all the names or none
            for s in students:
                key = student_key(owner, s.student_id)
                self.db.execute("INSERT INTO students(student_id, lecturer_id, name) VALUES (?, ?, ?) "
                                "ON CONFLICT(student_id) DO UPDATE SET name = excluded.name", (key, owner, s.name))
                self.db.execute("INSERT OR IGNORE INTO enrollments(course_id, student_id) VALUES (?, ?)",
                                (course_id, key))
        return len(students)

    def students_of(self, course_id: int) -> list[Student]:
        rows = self.db.execute("SELECT s.student_id, s.name FROM students s JOIN enrollments e "
                               "ON e.student_id = s.student_id WHERE e.course_id = ? ORDER BY s.name", (course_id,))
        return [Student(r["student_id"], r["name"]) for r in rows]

    def is_enrolled(self, course_id: int, student_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM enrollments WHERE course_id = ? AND student_id = ?",
                               (course_id, student_id)).fetchone() is not None

    def courses_of(self, student_id: str) -> list[int]:
        return [r[0] for r in self.db.execute("SELECT course_id FROM enrollments WHERE student_id = ?", (student_id,))]

    def get(self, student_id: str) -> Student | None:
        r = self.db.execute("SELECT student_id, name FROM students WHERE student_id = ?", (student_id,)).fetchone()
        return Student(r["student_id"], r["name"]) if r else None

    def find_by_name(self, course_id: int, name: str) -> Student | None:
        """Exact match in this course, after normalising spaces and letter case."""
        wanted = normalize_name(name)
        return next((s for s in self.students_of(course_id) if normalize_name(s.name) == wanted), None)
