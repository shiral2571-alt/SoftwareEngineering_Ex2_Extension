"""Lecturer accounts, and who owns what (D-29).

Every course belongs to one lecturer, and everything else belongs to a course. `owner_of` answers "whose is
this?" for any number that appears in an address, so the web layer checks ownership in one place.
"""
import re
import secrets
import sqlite3
import time

from werkzeug.security import check_password_hash, generate_password_hash

MIN_PASSWORD, MAX_FIELD = 8, 200
_DUMMY_HASH = generate_password_hash("nobody has this password")

_LECTURE = "SELECT c.lecturer_id FROM {} JOIN lectures l ON l.id = x.lecture_id JOIN courses c ON c.id = l.course_id WHERE x.id = ?"
OWNER_SQL = {
    "course_id": "SELECT lecturer_id FROM courses WHERE id = ?",
    "lecture_id": "SELECT c.lecturer_id FROM lectures l JOIN courses c ON c.id = l.course_id WHERE l.id = ?",
    "poll_id": _LECTURE.format("polls x"),
    "post_id": _LECTURE.format("posts x"),
    "material_id": "SELECT c.lecturer_id FROM materials m JOIN courses c ON c.id = m.course_id WHERE m.id = ?",
    "reply_id": "SELECT c.lecturer_id FROM replies r JOIN posts p ON p.id = r.post_id "
                "JOIN lectures l ON l.id = p.lecture_id JOIN courses c ON c.id = l.course_id WHERE r.id = ?",
    "assignment_id": "SELECT c.lecturer_id FROM assignments a JOIN courses c ON c.id = a.course_id WHERE a.id = ?",
    "student_id": "SELECT lecturer_id FROM students WHERE student_id = ?",
}


class AccountService:
    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    # ----- accounts -----
    def sign_up(self, name: str, email: str, password: str, take_over: int | None = None) -> int:
        """A new account. `take_over` = the account that holds the courses from before accounts existed."""
        name, email = " ".join(name.split()), email.strip().lower()
        if not name or len(name) > MAX_FIELD:
            raise ValueError("Enter your name")
        if len(email) > MAX_FIELD or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("Enter a valid email address")
        values = (name, email, self._hash(password), secrets.token_hex(16))
        try:
            if take_over is None:
                return self.db.execute("INSERT INTO lecturers(name, email, password_hash, session_key, created_at) "
                                       "VALUES (?, ?, ?, ?, ?)", (*values, self.clock())).lastrowid
            done = self.db.execute("UPDATE lecturers SET name = ?, email = ?, password_hash = ?, session_key = ? "
                                   "WHERE id = ? AND email IS NULL", (*values, take_over)).rowcount
        except sqlite3.IntegrityError:
            raise ValueError("There is already an account with this email. Sign in instead") from None
        if not done:
            raise ValueError("Someone has already taken over these courses")
        return take_over

    def check(self, email: str, password: str) -> dict | None:
        """The account, if the email and password match. An unknown email takes as long as a wrong password."""
        r = self.db.execute("SELECT * FROM lecturers WHERE email = ?", (email.strip().lower(),)).fetchone()
        good = check_password_hash(r["password_hash"] if r else _DUMMY_HASH, password[:MAX_FIELD])
        return dict(r) if r and good else None

    def signed_in(self, lecturer_id, session_key) -> dict | None:
        """The account of a login cookie. Changing the password changes the key, which signs out other browsers."""
        r = self.db.execute("SELECT * FROM lecturers WHERE id = ? AND session_key = ? AND email IS NOT NULL",
                            (lecturer_id, session_key)).fetchone() if session_key else None
        return dict(r) if r else None

    def get(self, lecturer_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM lecturers WHERE id = ?", (lecturer_id,)).fetchone()
        return dict(r) if r else None

    def set_password(self, email: str, password: str) -> None:
        if not self.db.execute("UPDATE lecturers SET password_hash = ?, session_key = ? WHERE email = ?",
                               (self._hash(password), secrets.token_hex(16), email.strip().lower())).rowcount:
            raise ValueError("There is no account with this email")

    def unclaimed(self) -> int | None:
        """The account of courses made before accounts existed, until someone takes it over with the server PIN."""
        r = self.db.execute("SELECT id FROM lecturers WHERE email IS NULL").fetchone()
        return r["id"] if r else None

    @staticmethod
    def _hash(password: str) -> str:
        if not MIN_PASSWORD <= len(password) <= MAX_FIELD:
            raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters")
        return generate_password_hash(password)

    # ----- ownership -----
    def owner_of(self, kind: str, value) -> int | None:
        """The lecturer who owns this course, lecture, poll... An unknown kind raises, so nothing is open by mistake."""
        r = self.db.execute(OWNER_SQL[kind], (value,)).fetchone()
        return r[0] if r else None

    # ----- deleting -----
    def delete_course(self, course_id: int) -> None:
        with self.db.transaction():
            self._delete_course(course_id)

    def delete_account(self, lecturer_id: int) -> None:
        """The account and everything in it: courses, students, answers, submissions and the AI key."""
        with self.db.transaction():
            for r in self.db.execute("SELECT id FROM courses WHERE lecturer_id = ?", (lecturer_id,)).fetchall():
                self._delete_course(r["id"])
            self.db.execute("DELETE FROM settings WHERE key LIKE ?", (f"lecturer/{lecturer_id}/%",))
            self.db.execute("DELETE FROM lecturers WHERE id = ?", (lecturer_id,))

    def _delete_course(self, course_id: int) -> None:
        owner = self.owner_of("course_id", course_id)
        lectures = "(SELECT id FROM lectures WHERE course_id = ?)"
        self.db.execute("DELETE FROM tokens WHERE window_id IN "
                        f"(SELECT id FROM checkin_windows WHERE lecture_id IN {lectures})", (course_id,))
        for table in ("checkin_windows", "attendance", "polls", "posts"):  # answers, replies... cascade
            self.db.execute(f"DELETE FROM {table} WHERE lecture_id IN {lectures}", (course_id,))
        for table in ("materials", "lectures", "assignments", "enrollments"):
            self.db.execute(f"DELETE FROM {table} WHERE course_id = ?", (course_id,))
        self.db.execute("DELETE FROM courses WHERE id = ?", (course_id,))
        gone = ("(SELECT student_id FROM students WHERE lecturer_id = ? "
                "AND student_id NOT IN (SELECT student_id FROM enrollments))")
        self.db.execute(f"DELETE FROM devices WHERE student_id IN {gone}", (owner,))
        self.db.execute(f"DELETE FROM students WHERE student_id IN {gone}", (owner,))
