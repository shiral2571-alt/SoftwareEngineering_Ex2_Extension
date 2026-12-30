"""Device binding: the sound token proves *presence*, this proves *who*.

A student types their ID number once (or picks their name, if the list has no ID numbers), and identity then works
like a seat label: the first phone that takes a student owns it. The server issues a random device token, kept in an HttpOnly
cookie, so the phone never has to choose again. If someone else already registered as you, the lecturer
sees it immediately (you complain) and resets it with one click.
A phone can hold one name per lecturer, so a student with two lecturers uses the same phone in both classes.
"""
import secrets
import sqlite3
import time
from dataclasses import dataclass

from .roster import CourseRoster, Student


@dataclass
class ClaimResult:
    ok: bool
    device_token: str = ""
    error: str = ""


class DeviceRegistry:
    def __init__(self, db: sqlite3.Connection, roster: CourseRoster, clock=time.time):
        self.db, self.roster, self.clock = db, roster, clock

    def claim(self, student: Student, current_device: str | None = None) -> ClaimResult:
        """Bind `student` to this phone. One name ↔ one phone.

        - The name is free → issue a new device token.
        - This phone already owns the name → keep its token (re-opening the page is harmless).
        - Another phone owns the name → refuse; only the lecturer can reset it.
        A phone that switches to a different name of the same lecturer releases its old name, so nobody stays
        locked out.
        """
        owner = self.db.execute("SELECT device_token FROM devices WHERE student_id = ?",
                                (student.student_id,)).fetchone()
        if owner is not None:
            if owner["device_token"] == current_device:
                return ClaimResult(True, current_device)
            return ClaimResult(False, error=self._taken(student))
        # The phone may already be in another lecturer's class: then it keeps its token. A made-up token is never used.
        known = current_device and self.db.execute("SELECT 1 FROM devices WHERE device_token = ?",
                                                   (current_device,)).fetchone()
        token = current_device if known else secrets.token_urlsafe(24)
        try:
            with self.db.transaction():
                if known:
                    self.db.execute("DELETE FROM devices WHERE device_token = ? AND lecturer_id = "
                                    "(SELECT lecturer_id FROM students WHERE student_id = ?)",
                                    (current_device, student.student_id))
                self.db.execute("INSERT INTO devices(device_token, lecturer_id, student_id, created_at) "
                                "SELECT ?, lecturer_id, student_id, ? FROM students WHERE student_id = ?",
                                (token, self.clock(), student.student_id))
        except sqlite3.IntegrityError:  # two phones picked this name at the same moment; the other one was first
            return ClaimResult(False, error=self._taken(student))
        return ClaimResult(True, token)

    @staticmethod
    def _taken(student: Student) -> str:
        return f"“{student.name}” is already registered on another phone. Ask the lecturer to reset it."

    def students_on(self, device_token: str | None) -> list[Student]:
        """Who this phone is: one student per lecturer whose class it joined."""
        if not device_token:
            return []
        return [Student(r["student_id"], r["name"]) for r in self.db.execute(
            "SELECT s.student_id, s.name FROM devices d JOIN students s ON s.student_id = d.student_id "
            "WHERE d.device_token = ? ORDER BY d.created_at", (device_token,))]

    def student_for(self, device_token: str | None, lecturer_id: int) -> Student | None:
        """Who this phone is in this lecturer's classes."""
        r = self.db.execute(
            "SELECT s.student_id, s.name FROM devices d JOIN students s ON s.student_id = d.student_id "
            "WHERE d.device_token = ? AND d.lecturer_id = ?", (device_token or "", lecturer_id)).fetchone()
        return Student(r["student_id"], r["name"]) if r else None

    def student_in(self, device_token: str | None, course_id: int) -> Student | None:
        """Who this phone is in this course; None if it did not join, or is not on the course list."""
        r = self.db.execute(
            "SELECT s.student_id, s.name FROM devices d JOIN students s ON s.student_id = d.student_id "
            "JOIN enrollments e ON e.student_id = d.student_id AND e.course_id = ? "
            "WHERE d.device_token = ?", (course_id, device_token or "")).fetchone()
        return Student(r["student_id"], r["name"]) if r else None

    def is_registered(self, student_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM devices WHERE student_id = ?", (student_id,)).fetchone() is not None

    def registered_ids(self) -> set[str]:
        """Everyone with a phone, in one query (the dashboard asks every few seconds)."""
        return {r[0] for r in self.db.execute("SELECT student_id FROM devices")}

    def reset(self, student_id: str) -> None:
        """Lecturer action: free the name (wrong person took it, lost phone, new phone)."""
        self.db.execute("DELETE FROM devices WHERE student_id = ?", (student_id,))
