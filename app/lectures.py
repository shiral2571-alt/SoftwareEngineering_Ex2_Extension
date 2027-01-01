"""The lecture as an object with a lifecycle: Draft → Open → Closed, and Closed → Open again (SRS §3, FR-3.x)."""
import re
import sqlite3
import time

DRAFT, OPEN, CLOSED = "draft", "open", "closed"

# Allowed state changes. Anything else is a programming or user error.
TRANSITIONS = {
    (DRAFT, OPEN): "opened_at",
    (OPEN, CLOSED): "closed_at",
    (CLOSED, OPEN): "opened_at",   # reopen, e.g. closed by mistake (FR-3.3)
}


class LectureStateError(ValueError):
    pass


def delete_lecture(db: sqlite3.Connection, lecture_id: int) -> None:
    """One lecture and what belongs only to it. Call it inside a transaction."""
    db.execute("DELETE FROM tokens WHERE window_id IN (SELECT id FROM checkin_windows WHERE lecture_id = ?)", (lecture_id,))
    for table in ("checkin_windows", "attendance", "polls", "posts"):  # answers, replies... cascade
        db.execute(f"DELETE FROM {table} WHERE lecture_id = ?", (lecture_id,))
    db.execute("DELETE FROM materials WHERE lecture_id = ? AND kind IN ('report', 'transcript')", (lecture_id,))
    db.execute("UPDATE materials SET lecture_id = NULL WHERE lecture_id = ?", (lecture_id,))
    db.execute("DELETE FROM lectures WHERE id = ?", (lecture_id,))


class LectureService:
    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    def create(self, course_id: int, title: str) -> int:
        """New lectures start as Draft: only the lecturer sees them (FR-3.1)."""
        if not title.strip():
            raise ValueError("Lecture title is required")
        return self.db.execute("INSERT INTO lectures(course_id, title, state, created_at) VALUES (?, ?, ?, ?)",
                               (course_id, title.strip(), DRAFT, self.clock())).lastrowid

    def rename(self, lecture_id: int, title: str) -> None:
        if title.strip():
            self.db.execute("UPDATE lectures SET title = ? WHERE id = ?", (title.strip(), lecture_id))

    def delete(self, lecture_id: int) -> None:
        """With its attendance, polls, forum and AI reports. A summary stays in the course's materials (D-43)."""
        with self.db.transaction():
            delete_lecture(self.db, lecture_id)

    def _move(self, lecture_id: int, new_state: str) -> None:
        lec = self.get(lecture_id)
        if lec is None:
            raise LectureStateError("No such lecture")
        column = TRANSITIONS.get((lec["state"], new_state))
        if column is None:
            raise LectureStateError(f"Cannot change a {lec['state']} lecture to {new_state}")
        self.db.execute(f"UPDATE lectures SET state = ?, {column} = ? WHERE id = ?",
                        (new_state, self.clock(), lecture_id))

    def open(self, lecture_id: int) -> None:
        self._move(lecture_id, OPEN)

    def close(self, lecture_id: int) -> None:
        """Closing also ends any check-in window that is still open."""
        self._move(lecture_id, CLOSED)
        self.db.execute("UPDATE checkin_windows SET closed_at = ? WHERE lecture_id = ? AND closed_at IS NULL",
                        (self.clock(), lecture_id))

    def reopen(self, lecture_id: int) -> None:
        self._move(lecture_id, OPEN)

    def get(self, lecture_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        return dict(r) if r else None

    def of_course(self, course_id: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM lectures WHERE course_id = ? ORDER BY id DESC", (course_id,))]

    def visible_to_student(self, course_ids: list[int]) -> list[dict]:
        """Students see Open and Closed lectures of their courses — never drafts."""
        if not course_ids:
            return []
        marks = ",".join("?" * len(course_ids))
        return [dict(r) for r in self.db.execute(
            f"SELECT l.*, c.name AS course FROM lectures l JOIN courses c ON c.id = l.course_id "
            f"WHERE l.course_id IN ({marks}) AND l.state != ? ORDER BY l.state = 'open' DESC, l.id DESC",
            (*course_ids, DRAFT))]


MATERIAL_FILES = (".pdf", ".pptx", ".ppt", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".txt", ".md", ".csv", ".vtt", ".srt",
                  ".py", ".java", ".js")
MAX_MATERIAL_BYTES = 20 * 1024 * 1024
MAX_TITLE = 200


FOR_THE_CLASS = "('file', 'summary')"  # the other kinds, reports and transcripts, are only for the lecturer


def _natural(title: str) -> list:
    """Sorts "Lecture 9" before "Lecture 10"."""
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.split(r"(\d+)", title.casefold()) if part]


class MaterialService:
    """The files and notes of a course, and the AI texts about one lecture (FR-3.5, FR-7.12, D-42)."""

    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    def add(self, course_id: int, kind: str, title: str, content: str, visible: bool = False,
            file: tuple[str, bytes] | None = None, lecture_id: int | None = None) -> int:
        if file and not file[0].lower().endswith(MATERIAL_FILES):
            raise ValueError("This type of file can't be shared. Use PDF, PowerPoint, Word, Excel, a picture, text or code")
        if file and len(file[1]) > MAX_MATERIAL_BYTES:
            raise ValueError("The file is larger than 20 MB. Share a link to it in a note")
        if file and not self.db.has_room(len(file[1])):
            raise ValueError("The server has no room for more files. Delete old ones first")
        with self.db.transaction():
            mid = self.db.execute(
                "INSERT INTO materials(course_id, lecture_id, kind, title, content, visible_to_students, at, file_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (course_id, lecture_id, kind, title.strip()[:MAX_TITLE] or "Untitled", content,
                                                   int(visible), self.clock(), file[0][-200:] if file else None)).lastrowid
            if file:
                self.db.execute("INSERT INTO material_files(material_id, data) VALUES (?, ?)", (mid, file[1]))
        return mid

    def get(self, material_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
        return dict(r) if r else None

    def file(self, material_id: int) -> tuple[str, bytes] | None:
        """(name, content), exactly as it was uploaded."""
        r = self.db.execute("SELECT m.file_name, f.data FROM material_files f JOIN materials m ON m.id = f.material_id "
                            "WHERE m.id = ?", (material_id,)).fetchone()
        return (r["file_name"], r["data"]) if r else None

    def of_course(self, course_id: int, students_only: bool = False) -> list[dict]:
        """What the class gets, sorted by name."""
        rows = self.db.execute(
            "SELECT m.id, m.kind, m.title, m.content, m.visible_to_students, m.at, m.file_name, LENGTH(f.data) AS size "
            f"FROM materials m LEFT JOIN material_files f ON f.material_id = m.id WHERE m.course_id = ? AND m.kind IN {FOR_THE_CLASS}"
            + (" AND m.visible_to_students = 1" if students_only else ""), (course_id,))
        return sorted((dict(r) for r in rows), key=lambda m: (_natural(m["title"]), m["id"]))

    def ai_texts(self, lecture_id: int) -> list[dict]:
        """For the lecturer: the reports, transcripts and summaries of one lecture."""
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM materials WHERE lecture_id = ? AND kind != 'file' ORDER BY id DESC", (lecture_id,))]

    def rename(self, material_id: int, title: str) -> None:
        if not title.strip():
            raise ValueError("Write a name")
        self.db.execute("UPDATE materials SET title = ? WHERE id = ?", (title.strip()[:MAX_TITLE], material_id))

    def show_to_students(self, material_id: int, visible: bool) -> None:
        """Only what is meant for the class: a teaching report can't be shared, even by mistake."""
        self.db.execute(f"UPDATE materials SET visible_to_students = ? WHERE id = ? AND kind IN {FOR_THE_CLASS}",
                        (int(visible), material_id))

    def delete(self, material_id: int) -> None:
        self.db.execute("DELETE FROM materials WHERE id = ?", (material_id,))
