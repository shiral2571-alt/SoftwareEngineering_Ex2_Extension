"""Courses and their rosters. Loaded from a file, not from Moodle (SRS CON-1, FR-2.x).

Students identify themselves by ID number (SRS D-32). A list without ID numbers also works: then they pick their name.
Every student has an internal key, which is never the ID number. A student who appears in two courses of one
lecturer is the same person (same ID number, or same name if there is none → same key → same phone).
Two lecturers never share a student, even with the same name: otherwise one could reset the other's phones (D-29).
"""
import hashlib
import re
import secrets
import sqlite3
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .name_finder import clean_id, is_header, students_from_file


@dataclass(frozen=True)
class Student:
    student_id: str  # internal key, never a real ID number
    name: str
    id_number: str = field(default="", compare=False, repr=False)  # never sent to phones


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


def names_without_id_twice(people: list[tuple[str, str]]) -> list[str]:
    """Two people may share a name, but then only their ID numbers tell them apart."""
    names = [normalize_name(n) for n, _ in people]
    return sorted({n for (n, number), key in zip(people, names) if not number and names.count(key) > 1})


def students_from(people: list[tuple[str, str]]) -> list[Student]:
    numbers = [number for _, number in people if number]
    for name, number in people:
        if number and numbers.count(number) > 1:
            raise ValueError(f"The ID number of '{name}' appears twice")
    twice = names_without_id_twice(people)
    if twice:
        raise ValueError(f"The name '{twice[0]}' appears twice — add ID numbers, or something to tell them apart")
    return [Student(key_for_name(n), n, number) for n, number in people]


def _checked(name: str, number: str) -> tuple[str, str]:
    """One edited line, or an explanation of what is wrong with it."""
    name, number = " ".join(name.split()), number.strip()
    if not name:
        raise ValueError("Every student needs a name" + (f" (ID number {number})" if number else ""))
    if number and not clean_id(number):
        raise ValueError(f"The ID number of '{name}' should have 5 to 9 digits")
    return name, clean_id(number)


class FileRosterSource(RosterSource):
    """An Excel or CSV file; name_finder.py finds the students in it."""

    def __init__(self, data: bytes):
        self.data = data

    def load(self) -> list[Student]:
        return students_from(students_from_file(self.data)[0])


class PastedRosterSource(RosterSource):
    """Text, one student per line: 'Noa Levi, 123456782'. Also cells copied from Excel, in any order."""

    def __init__(self, text: str):
        self.text = text

    def load(self) -> list[Student]:
        people = []
        for line in self.text.splitlines():
            cells = [" ".join(c.split()) for c in re.split(r"[\t,;]", line) if c.strip()]
            if not people and cells and is_header(cells):
                continue
            number = next(filter(None, map(clean_id, cells)), "")
            name = " ".join(c for c in cells if not re.fullmatch(r"[\d\s.-]+", c))
            beside = re.fullmatch(r"(?:([\d-]{5,11}) )?(.*?)(?: ([\d-]{5,11}))?", name)  # 'Noa Levi 123456782'
            if not number and clean_id(beside[1] or beside[3] or ""):
                number, name = clean_id(beside[1] or beside[3]), beside[2]
            if name:
                people.append((name, number))
        return students_from(people)


# ------------------------------------------------------------------ courses
class CourseService:
    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    def create(self, lecturer_id: int, name: str) -> int:
        if not name.strip():
            raise ValueError("Course name is required")
        return self.db.execute("INSERT INTO courses(lecturer_id, name, join_code, created_at) VALUES (?, ?, ?, ?)",
                               (lecturer_id, name.strip(), new_join_code(), self.clock())).lastrowid

    def rename(self, course_id: int, name: str) -> None:
        if not name.strip():
            raise ValueError("Course name is required")
        self.db.execute("UPDATE courses SET name = ? WHERE id = ?", (name.strip(), course_id))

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
        with self.db.transaction():  # all the names or none
            self._add(course_id, students)
        return len(students)

    def edit(self, course_id: int, changed: list[tuple[str, str, str]], added: list[tuple[str, str]],
             removed: list[str]) -> None:
        """The lecturer's edits of the list: (key, name, ID number), (name, ID number), key. All of them or none."""
        with self.db.transaction():
            enrolled = {s.student_id: s for s in self.students_of(course_id)}
            if not {key for key, _, _ in changed} | set(removed) <= enrolled.keys():
                raise ValueError("The list was changed in another window. Close it and open it again")
            for key in removed:
                enrolled.pop(key, None)
                self._remove(course_id, key)
            changed = [(key, *_checked(name, number)) for key, name, number in changed if key in enrolled]
            added = [_checked(name, number) for name, number in added]
            for key, name, number in changed:
                enrolled[key] = Student(key, name, number)
            new = students_from([(s.name, s.id_number) for s in enrolled.values()] + added)[len(enrolled):]
            for key, _, _ in changed:  # first free all the numbers, so two students can swap theirs
                self.db.execute("UPDATE students SET id_number = NULL WHERE student_id = ?", (key,))
            for key, name, number in changed:
                other = number and self.db.execute(
                    "SELECT name FROM students WHERE id_number = ? AND lecturer_id = "
                    "(SELECT lecturer_id FROM courses WHERE id = ?)", (number, course_id)).fetchone()
                if other:
                    raise ValueError(f"The ID number of '{name}' already belongs to '{other['name']}' in another course")
                self.db.execute("UPDATE students SET name = ?, id_number = ? WHERE student_id = ?",
                                (name, number or None, key))
            self._add(course_id, new)

    def _remove(self, course_id: int, student_id: str) -> None:
        """The student and everything they did in this course. In the lecturer's other courses nothing changes."""
        lectures = "(SELECT id FROM lectures WHERE course_id = ?)"
        for where in (f"attendance WHERE lecture_id IN {lectures}",
                      f"answers WHERE question_id IN (SELECT q.id FROM questions q JOIN polls p ON p.id = q.poll_id "
                      f"WHERE p.lecture_id IN {lectures})",
                      f"upvotes WHERE post_id IN (SELECT id FROM posts WHERE lecture_id IN {lectures})",
                      f"posts WHERE lecture_id IN {lectures}",
                      "submissions WHERE assignment_id IN (SELECT id FROM assignments WHERE course_id = ?)",
                      "enrollments WHERE course_id = ?"):
            self.db.execute(f"DELETE FROM {where} AND student_id = ?", (course_id, student_id))
        if not self.courses_of(student_id):
            self.db.execute("DELETE FROM devices WHERE student_id = ?", (student_id,))
            self.db.execute("DELETE FROM students WHERE student_id = ?", (student_id,))

    def _add(self, course_id: int, students: list[Student]) -> None:
        owner = self.db.execute("SELECT lecturer_id FROM courses WHERE id = ?", (course_id,)).fetchone()[0]
        known = [Student(r["student_id"], r["name"], r["id_number"] or "") for r in self.db.execute(
            "SELECT * FROM students WHERE lecturer_id = ?", (owner,))]
        for s, key in self._match(owner, students, known):
            self.db.execute("INSERT INTO students(student_id, lecturer_id, name, id_number) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT(student_id) DO UPDATE SET name = excluded.name, "
                            "id_number = COALESCE(excluded.id_number, id_number)",
                            (key, owner, s.name, s.id_number or None))
            self.db.execute("INSERT OR IGNORE INTO enrollments(course_id, student_id) VALUES (?, ?)", (course_id, key))

    @staticmethod
    def _match(owner: int, students: list[Student], known: list[Student]):
        """Finds each listed student among the lecturer's existing ones, so past attendance stays attached (FR-2.3):
        by ID number; otherwise by name, which is also how an ID number is added to a student who had none."""
        by_number = {k.id_number: k.student_id for k in known if k.id_number}
        by_name, taken = {}, {k.student_id for k in known}
        for k in known:
            by_name.setdefault(normalize_name(k.name), []).append(k)
        for s in students:
            same_name = by_name.get(normalize_name(s.name), [])
            if s.id_number:
                key = by_number.get(s.id_number) or next((k.student_id for k in same_name if not k.id_number), None)
            elif len(same_name) > 1:
                raise ValueError(f"You have two students called '{s.name}' — add the ID number")
            else:
                key = same_name[0].student_id if same_name else None
            if key is None:
                key = student_key(owner, s.student_id)
                if key in taken:  # another person with the same name
                    key = student_key(owner, "S" + secrets.token_hex(5))
            taken.add(key)
            yield s, key

    def students_of(self, course_id: int) -> list[Student]:
        rows = self.db.execute("SELECT s.student_id, s.name, s.id_number FROM students s JOIN enrollments e "
                               "ON e.student_id = s.student_id WHERE e.course_id = ? ORDER BY s.name", (course_id,))
        return [Student(r["student_id"], r["name"], r["id_number"] or "") for r in rows]

    def is_enrolled(self, course_id: int, student_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM enrollments WHERE course_id = ? AND student_id = ?",
                               (course_id, student_id)).fetchone() is not None

    def courses_of(self, student_id: str) -> list[int]:
        return [r[0] for r in self.db.execute("SELECT course_id FROM enrollments WHERE student_id = ?", (student_id,))]

    def get(self, student_id: str) -> Student | None:
        r = self.db.execute("SELECT student_id, name FROM students WHERE student_id = ?", (student_id,)).fetchone()
        return Student(r["student_id"], r["name"]) if r else None

    def uses_ids(self, course_id: int) -> bool:
        """Students of this course identify by ID number; without any on the list, they pick their name."""
        return any(s.id_number for s in self.students_of(course_id))

    def find_by_id(self, course_id: int, id_number: str) -> Student | None:
        wanted = clean_id(id_number)
        return next((s for s in self.students_of(course_id) if wanted and s.id_number == wanted), None)

    def find_by_name(self, course_id: int, name: str) -> Student | None:
        """Exact match in this course, after normalising spaces and letter case."""
        wanted = normalize_name(name)
        return next((s for s in self.students_of(course_id) if normalize_name(s.name) == wanted), None)
