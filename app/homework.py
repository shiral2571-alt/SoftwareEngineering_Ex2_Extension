"""Assignments and student submissions with an AI review (feature 5: "Students & teachers can get a deep
review (LLM) of their homework, including comparisons to other students' work"). SRS FR-7.16–7.27.

The lecturer publishes an assignment (optionally with a deadline). A student submits their work and gets a review of it
from the AI. Comparing with other submissions is a separate button, for the student and for the lecturer: the AI then
also sees up to PEER_LIMIT other recent submissions, without names, and answers in general terms only (D-22, D-36).
"""
import re
import sqlite3
import time

from .llm import LLMClient, OfflineClient, complete_in_hebrew
from .textfiles import MAX_FILE_BYTES, UnsupportedFile, extract_text

PEER_LIMIT = 5            # other submissions the AI sees (D-22: enough to compare, small enough to stay short)
PEER_CHARS = 6_000        # each peer submission is shortened to this
SUBMISSION_CHARS = 150_000  # about 4,000 lines of code
INSTRUCTIONS_CHARS = 20_000
ASSIGNMENT_FILES = (".pdf", ".docx", ".txt", ".md")
GITHUB = "https://github.com/"
ONLY_THE_BEGINNING = "\n(only the beginning is shown)"
PARTIAL = "[[PARTIAL]] "  # the first line of a saved work that was not read in full, followed by what was read
NOBODY = "אין למי להשוות: עדיין אין הגשות אחרות שאפשר לקרוא במטלה הזאת."


def partial(text: str, what_was_read: str) -> str:
    return f"{PARTIAL}{what_was_read}\n{text}"


def _fit(content: str) -> str:
    """A very long work is cut, and the cut is written down."""
    if len(content) <= SUBMISSION_CHARS:
        return content
    return partial(content[:SUBMISSION_CHARS], f"ה-AI קרא רק את תחילת הקובץ: {SUBMISSION_CHARS:,} מתוך {len(content):,} תווים.")


def _text_for_ai(name: str, data: bytes) -> str:
    """Students get the file itself. The AI needs its text; a scan has none, and that is allowed."""
    if not name.lower().endswith(ASSIGNMENT_FILES):
        raise ValueError("Attach a PDF, Word or text file")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("The file is larger than 10 MB")
    if name.lower().endswith(".pdf") and b"%PDF-" not in data[:1024]:
        raise ValueError("This file is not a PDF")
    try:
        return extract_text(name, data).strip()
    except UnsupportedFile:
        return ""


class AssignmentService:
    def __init__(self, db: sqlite3.Connection, clock=time.time):
        self.db, self.clock = db, clock

    # ----- lecturer -----
    @staticmethod
    def _check(title: str, instructions: str, has_file: bool) -> None:
        if not title.strip():
            raise ValueError("Give the assignment a title")
        if not instructions.strip() and not has_file:
            raise ValueError("Write what students should do, or attach a file")

    def create(self, course_id: int, title: str, instructions: str, deadline: float | None = None,
               file: tuple[str, bytes] | None = None) -> int:
        self._check(title, instructions, bool(file))
        text = self._read(file)
        with self.db.transaction():
            aid = self.db.execute(
                "INSERT INTO assignments(course_id, title, instructions, deadline, created_at) VALUES (?, ?, ?, ?, ?)",
                (course_id, title.strip(), instructions.strip(), deadline, self.clock())).lastrowid
            if file:
                self._save_file(aid, *file, text)
        return aid

    def update(self, assignment_id: int, title: str, instructions: str, deadline: float | None,
               file: tuple[str, bytes] | None = None, remove_file: bool = False) -> None:
        """Submissions and their feedback stay. Late or not always follows the current deadline.
        The file stays too, unless it is replaced or removed."""
        keeps = bool(self.get(assignment_id)["file_name"]) and not remove_file
        self._check(title, instructions, bool(file) or keeps)
        text = self._read(file)
        with self.db.transaction():
            self.db.execute("UPDATE assignments SET title = ?, instructions = ?, deadline = ? WHERE id = ?",
                            (title.strip(), instructions.strip(), deadline, assignment_id))
            if file or remove_file:
                self.db.execute("DELETE FROM assignment_files WHERE assignment_id = ?", (assignment_id,))
                self.db.execute("UPDATE assignments SET file_name = NULL WHERE id = ?", (assignment_id,))
            if file:
                self._save_file(assignment_id, *file, text)

    def _read(self, file: tuple[str, bytes] | None) -> str:
        if not file:
            return ""
        if not self.db.has_room(len(file[1])):
            raise ValueError("The server has no room for more files. Delete old ones first")
        return _text_for_ai(*file)

    def _save_file(self, assignment_id: int, name: str, data: bytes, text: str) -> None:
        self.db.execute("UPDATE assignments SET file_name = ? WHERE id = ?", (name[-200:], assignment_id))
        self.db.execute("INSERT INTO assignment_files(assignment_id, data, text) VALUES (?, ?, ?)", (assignment_id, data, text))

    def file(self, assignment_id: int) -> tuple[str, bytes] | None:
        """(name, content) of the lecturer's file, exactly as it was uploaded."""
        r = self.db.execute("SELECT a.file_name, f.data FROM assignment_files f JOIN assignments a ON a.id = f.assignment_id "
                            "WHERE a.id = ?", (assignment_id,)).fetchone()
        return (r["file_name"], r["data"]) if r else None

    def ai_can_read(self, assignment_id: int) -> bool:
        r = self.db.execute("SELECT text FROM assignment_files WHERE assignment_id = ?", (assignment_id,)).fetchone()
        return r is None or bool(r["text"])

    def for_ai(self, assignment_id: int) -> str:
        """The whole assignment as text: what the lecturer typed, and what is written in the file."""
        r = self.db.execute("SELECT a.instructions, f.text FROM assignments a LEFT JOIN assignment_files f "
                            "ON f.assignment_id = a.id WHERE a.id = ?", (assignment_id,)).fetchone()
        whole = "\n\n".join(part for part in (r["instructions"], r["text"]) if part)
        return partial(whole, "ה-AI לא יכול לקרוא את קובץ המטלה (אולי הוא סרוק), ולכן לא בדק עמידה בדרישות שכתובות בו.") if r["text"] == "" else whole

    def delete(self, assignment_id: int) -> None:
        self.db.execute("DELETE FROM assignments WHERE id = ?", (assignment_id,))

    def get(self, assignment_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,)).fetchone()
        return dict(r) if r else None

    def of_course(self, course_id: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT a.*, (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id) AS submitted "
            "FROM assignments a WHERE a.course_id = ? ORDER BY a.id DESC", (course_id,))]

    def submissions(self, assignment_id: int) -> list[dict]:
        """Everything for the lecturer: who, when, late or not, and the review the student got."""
        a = self.get(assignment_id)
        rows = self.db.execute(
            "SELECT s.student_id, st.name, s.filename, s.submitted_at, s.review, s.engine, s.lecturer_comparison AS comparison, "
            "EXISTS(SELECT 1 FROM submission_files f WHERE f.assignment_id = s.assignment_id AND f.student_id = s.student_id) AS has_file "
            "FROM submissions s JOIN students st ON st.student_id = s.student_id "
            "WHERE s.assignment_id = ? ORDER BY s.submitted_at DESC", (assignment_id,)).fetchall()
        return [{**dict(r), "late": is_late(a, r["submitted_at"])} for r in rows]

    # ----- student -----
    def for_student(self, course_ids: list[int], student_id: str) -> list[dict]:
        if not course_ids:
            return []
        marks = ",".join("?" * len(course_ids))
        out = []
        for a in self.db.execute(f"SELECT a.*, c.name AS course FROM assignments a JOIN courses c ON c.id = a.course_id "
                                 f"WHERE a.course_id IN ({marks}) ORDER BY a.id DESC", course_ids):
            mine = self.my_submission(a["id"], student_id)
            out.append({"id": a["id"], "title": a["title"], "course": a["course"], "deadline": a["deadline"],
                        "instructions": a["instructions"], "file_name": a["file_name"], "submission": mine})
        return out

    def my_submission(self, assignment_id: int, student_id: str) -> dict | None:
        r = self.db.execute("SELECT filename, submitted_at, review, engine, comparison FROM submissions "
                            "WHERE assignment_id = ? AND student_id = ?", (assignment_id, student_id)).fetchone()
        if r is None:
            return None
        return {**dict(r), "late": is_late(self.get(assignment_id), r["submitted_at"])}

    def submit(self, assignment_id: int, student_id: str, filename: str, content: str, data: bytes | None = None) -> None:
        """Submitting again replaces the earlier submission; the date shown is always the latest (D-23).
        data is the file itself, for the lecturer. On a full server only its text is kept, so the work still counts."""
        if not content.strip():
            raise ValueError("The file is empty")
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO submissions(assignment_id, student_id, filename, content, submitted_at, review, engine) "
                "VALUES (?, ?, ?, ?, ?, NULL, NULL) ON CONFLICT(assignment_id, student_id) DO UPDATE SET "
                "filename = excluded.filename, content = excluded.content, submitted_at = excluded.submitted_at, "
                "review = NULL, engine = NULL, comparison = NULL, lecturer_comparison = NULL",
                (assignment_id, student_id, filename, _fit(content), self.clock()))
            self.db.execute("DELETE FROM submission_files WHERE assignment_id = ? AND student_id = ?", (assignment_id, student_id))
            if data and self.db.has_room(len(data)):
                self.db.execute("INSERT INTO submission_files(assignment_id, student_id, data) VALUES (?, ?, ?)",
                                (assignment_id, student_id, data))

    def submitted_file(self, assignment_id: int, student_id: str) -> tuple[str, bytes] | None:
        r = self.db.execute("SELECT s.filename, f.data FROM submission_files f JOIN submissions s USING (assignment_id, student_id) "
                            "WHERE assignment_id = ? AND student_id = ?", (assignment_id, student_id)).fetchone()
        return (r["filename"], r["data"]) if r else None

    def submit_link(self, assignment_id: int, student_id: str, link: str) -> None:
        """The link is saved as it is, whatever the size of the project. Reading its code comes later (D-34)."""
        m = re.fullmatch(r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+/[\w.-]+(?:/\S*)?)", link.strip(), re.IGNORECASE)
        if not m or len(link) > 500:
            raise ValueError("Paste a link to a GitHub project, like https://github.com/name/project")
        self.submit(assignment_id, student_id, GITHUB + m[1], GITHUB + m[1])

    def unread_link(self, assignment_id: int, student_id: str) -> str | None:
        """The submitted link, if its code was not read yet."""
        r = self.db.execute("SELECT filename FROM submissions WHERE assignment_id = ? AND student_id = ? "
                            "AND content = filename AND filename LIKE ?", (assignment_id, student_id, GITHUB + "%")).fetchone()
        return r["filename"] if r else None

    def save_code(self, assignment_id: int, student_id: str, link: str, code: str) -> None:
        """Only if the student did not submit something else while the code was being read."""
        self.db.execute("UPDATE submissions SET content = ? WHERE assignment_id = ? AND student_id = ? AND filename = ?",
                        (_fit(code), assignment_id, student_id, link))

    def submission_text(self, assignment_id: int, student_id: str) -> str:
        r = self.db.execute("SELECT content FROM submissions WHERE assignment_id = ? AND student_id = ?",
                            (assignment_id, student_id)).fetchone()
        return r["content"] if r else ""

    def peers(self, assignment_id: int, student_id: str, limit: int = PEER_LIMIT) -> list[str]:
        """The most recent other submissions, as text only — no names ever reach the AI."""
        rows = self.db.execute("SELECT content FROM submissions WHERE assignment_id = ? AND student_id != ? "
                               "AND content != filename ORDER BY submitted_at DESC LIMIT ?",  # not a link nobody read
                               (assignment_id, student_id, limit))
        works = [r["content"].partition("\n")[2] if r["content"].startswith(PARTIAL) else r["content"] for r in rows]
        return [w if len(w) <= PEER_CHARS else w[:PEER_CHARS] + ONLY_THE_BEGINNING for w in works]

    def compare(self, assignment_id: int, student_id: str, llm: LLMClient, for_lecturer: bool = False) -> str:
        """Saved separately for the student and for the lecturer, so neither sees what the other asked for."""
        work = self.submission_text(assignment_id, student_id)
        if not work:
            raise ValueError("There is no submission to compare")
        if self.unread_link(assignment_id, student_id):
            raise ValueError("The code of this link was not read, so there is nothing to compare")
        total = self.db.execute("SELECT COUNT(*) FROM submissions WHERE assignment_id = ? AND student_id != ? "
                                "AND content != filename", (assignment_id, student_id)).fetchone()[0]
        text = compare_submission(self.for_ai(assignment_id), work, self.peers(assignment_id, student_id),
                                  total, llm, for_lecturer)
        column = "lecturer_comparison" if for_lecturer else "comparison"
        self.db.execute(f"UPDATE submissions SET {column} = ? WHERE assignment_id = ? AND student_id = ?",
                        (text, assignment_id, student_id))
        return text

    def save_review(self, assignment_id: int, student_id: str, review: str, engine: str) -> None:
        self.db.execute("UPDATE submissions SET review = ?, engine = ? WHERE assignment_id = ? AND student_id = ?",
                        (review, engine, assignment_id, student_id))


def is_late(assignment: dict | None, submitted_at: float) -> bool:
    return bool(assignment and assignment["deadline"] and submitted_at > assignment["deadline"])


# ------------------------------------------------------------------ the AI review the student gets
STUDENT_REVIEW_PROMPT = """You are a teaching assistant. You receive: the assignment as the lecturer wrote it, \
and ONE student's submission. Write feedback to this student.

**Write the whole review in Hebrew**, in short Markdown, with exactly these sections and headings:

### 1. עמידה בדרישות המטלה
Which requirements of the assignment the submission meets, and which are missing or partial.

### 2. חוזקות
### 3. מה לשפר
Concrete and actionable.

Rules:
- Write only about text you were given. Never guess what is in a file or a part you did not see, and don't praise \
or criticize it. For code, name the file you are writing about.
- If a requirement can't be checked from the given text, write "לא ניתן לבדוק מתוך מה שנקרא". Say that something is \
missing only if it would have to be in the text you were given.
- Never invent facts. If a fact in the submission seems doubtful (dates, names, events, sources), mark it \
"לבדיקה" instead of stating it is wrong.
- You see only this one submission. Don't compare it with other students or with the class.
- Do not give a grade. The lecturer grades.
- Be brief and kind."""

COMPARE_PROMPT = """You are a teaching assistant. You receive an assignment, ONE student's submission, and some other \
students' submissions to it (anonymous). Compare this submission with the others. You are writing to {reader}.

**Write in Hebrew**, also when the assignment and the submissions are in English. In short Markdown, with exactly these \
two headings and 1 to 3 short bullet points under each:

### מה יש אצל אחרים ולא כאן
### מה חזק יותר כאן

Rules:
- General terms only. NEVER quote, copy, paraphrase or describe the content of a specific other submission, and never \
reveal another student's answer or solution. Only general patterns. {how_many}
- Write only about text you were given. Never guess what is in a part you did not see. Where only the beginning of a \
submission is shown, don't say what it lacks.
- Do not give a grade or a rank. Be brief and kind."""

PARTIAL_RULES = """

IMPORTANT: you were given only PART of the material. The student is told so above your review, so don't repeat it. \
Don't judge the work as a whole, and don't say that something is missing when it may be in a part you did not see."""


def _unpack(assignment: str, submission: str) -> tuple[str, str, str]:
    """(the assignment, the work, what the AI does not get to see)."""
    missing, texts = [], []
    for text in (submission, assignment):
        if text.startswith(PARTIAL):
            first, _, text = text.partition("\n")
            missing.append(first[len(PARTIAL):])
        texts.append(text)
    if len(texts[1]) > INSTRUCTIONS_CHARS:
        missing.append("הוראות המטלה ארוכות, וה-AI קרא רק את תחילתן.")
    return texts[1][:INSTRUCTIONS_CHARS], texts[0], " ".join(missing)


def review_submission(assignment: str, submission: str, llm: LLMClient) -> tuple[str, str]:
    """Returns (review markdown, engine name). Offline: a short note instead of failing (FR-7.4).

    That the review is partial, the program knows for sure, so it writes it itself and doesn't leave it to the AI."""
    header = f"**Model:** {llm.name}"
    if isinstance(llm, OfflineClient):
        return (f"{header}\n\nYour work was submitted. An AI review needs an AI key, which the "
                f"lecturer can add in Settings.", llm.name)
    task, work, missing = _unpack(assignment, submission)
    prompt = f"=== ASSIGNMENT ===\n{task}\n\n=== THIS STUDENT'S SUBMISSION ===\n{work}"
    try:
        review = complete_in_hebrew(llm, STUDENT_REVIEW_PROMPT + (PARTIAL_RULES if missing else ""), prompt)
    except Exception as e:  # no internet in class, bad key → the submission still counts
        return (f"{header} — AI unavailable ({e.__class__.__name__}).\n\n"
                f"Your work was submitted; try the review again later.", llm.name)
    if missing:
        review = f"⚠ **המשוב הזה חלקי.** {missing} המשוב מתייחס רק למה שנקרא.\n\n{review}"
    return f"{header}\n\n{review}", llm.name


def compare_submission(assignment: str, submission: str, peers: list[str], total: int, llm: LLMClient,
                       for_lecturer: bool = False) -> str:
    """How one submission compares with others. It runs only when somebody presses the button (D-36)."""
    if not peers:
        return NOBODY  # the AI is not asked at all
    if isinstance(llm, OfflineClient):
        raise ValueError("Comparing needs an AI key, which the lecturer can add in Settings")
    task, work, missing = _unpack(assignment, submission)
    others = "\n\n".join(f"--- Other submission {i + 1} ---\n{p}" for i, p in enumerate(peers))
    prompt = (f"=== ASSIGNMENT ===\n{task}\n\n=== THIS STUDENT'S SUBMISSION ===\n{work}\n\n"
              f"=== OTHER SUBMISSIONS ({len(peers)}) — for comparison only, never reveal ===\n{others}")
    how_many = ('There is only ONE other submission: write "בהגשה האחרת", never "הגשות אחרות" or "רוב ההגשות".' if len(peers) == 1
                else f'You see {len(peers)} other submissions: write "ברוב ההגשות שראיתי" or "בחלק מההגשות שראיתי", '
                     'not "the whole class".')
    system = COMPARE_PROMPT.format(reader="the lecturer, about this student" if for_lecturer else "this student",
                                   how_many=how_many)
    try:
        answer = complete_in_hebrew(llm, system + (PARTIAL_RULES if missing else ""), prompt)
    except Exception:
        raise ValueError("The AI is not available right now. Try again in a minute") from None
    based_on = "הגשה אחרת אחת" if total == 1 else f"{len(peers)} מתוך {total} הגשות אחרות"
    cut = " מהגשות ארוכות נקראה רק ההתחלה." if any(p.endswith(ONLY_THE_BEGINNING) for p in peers) else ""
    return f"**ההשוואה מבוססת על {based_on}.**{cut}{' ⚠ ' + missing if missing else ''}\n\n{answer}"
