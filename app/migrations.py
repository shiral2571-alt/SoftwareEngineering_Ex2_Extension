"""The database schema and the steps that upgrade files created by older versions of the app (D-26).

To change the schema: add 1 to SCHEMA_VERSION and add a step to STEPS. SCHEMA below stays as it was in version 4:
a new file is made from it and then goes through the same later steps as an old file, so both end up identical.

| Version | What it was |
|---|---|
| 1 | The first demo: no courses, lectures without a state. Such a file broke "open a lecture" in later versions |
| 2 | Courses, lecture states, check-in windows, question sets, forum, materials |
| 3 | Assignments and submissions |
| 4 | Indexes |
| 5 | Lecturer accounts: every course and student belongs to a lecturer; a class code per course |
| 6 | ID numbers of students (optional); forum posts by the lecturer |
| 7 | Comparing homework with the class |
| 8 | Uploaded files are kept as they are |
| 9 | Materials belong to the course; a lecture is needed only for AI reports |

Versions 1-3 did not store a number, so they are recognised by their tables.
"""
import json
import re
import sqlite3
from pathlib import Path

from .roster import key_for_name, new_join_code, student_key

SCHEMA_VERSION = 9

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS students (
    student_id TEXT PRIMARY KEY,               -- stable key derived from the name (no ID numbers, SRS D-3)
    name       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS enrollments (
    course_id  INTEGER NOT NULL REFERENCES courses(id),
    student_id TEXT NOT NULL REFERENCES students(student_id),
    PRIMARY KEY (course_id, student_id)
);
CREATE TABLE IF NOT EXISTS devices (
    device_token TEXT PRIMARY KEY,
    student_id   TEXT NOT NULL UNIQUE REFERENCES students(student_id),  -- one name <-> one phone
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lectures (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id  INTEGER NOT NULL REFERENCES courses(id),
    title      TEXT NOT NULL,
    state      TEXT NOT NULL DEFAULT 'draft',  -- draft | open | closed
    created_at REAL NOT NULL,
    opened_at  REAL,
    closed_at  REAL
);
CREATE TABLE IF NOT EXISTS checkin_windows (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id),
    channel    TEXT NOT NULL,                  -- sound | qr
    opened_at  REAL NOT NULL,
    closed_at  REAL                            -- NULL while open; only the lecturer closes it (D-14)
);
CREATE TABLE IF NOT EXISTS tokens (
    token      TEXT PRIMARY KEY,
    window_id  INTEGER NOT NULL REFERENCES checkin_windows(id),
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    lecture_id INTEGER NOT NULL REFERENCES lectures(id),
    student_id TEXT NOT NULL REFERENCES students(student_id),
    status     TEXT NOT NULL,                  -- present | late | absent
    method     TEXT NOT NULL,                  -- sound | qr | manual
    at         REAL NOT NULL,
    PRIMARY KEY (lecture_id, student_id)
);
CREATE TABLE IF NOT EXISTS polls (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    lecture_id   INTEGER NOT NULL REFERENCES lectures(id),
    title        TEXT NOT NULL,
    state        TEXT NOT NULL DEFAULT 'draft', -- draft | live | closed
    show_correct INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_id  INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    text     TEXT NOT NULL,
    kind     TEXT NOT NULL,                    -- quiz | choice | text
    options  TEXT NOT NULL DEFAULT '[]',       -- JSON list of strings
    correct  INTEGER                           -- option index, quiz only
);
CREATE TABLE IF NOT EXISTS answers (
    question_id  INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    student_id   TEXT NOT NULL REFERENCES students(student_id),
    option_index INTEGER,
    text         TEXT,
    at           REAL NOT NULL,
    PRIMARY KEY (question_id, student_id)
);
CREATE TABLE IF NOT EXISTS posts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id),
    student_id TEXT REFERENCES students(student_id),  -- NULL = fully anonymous (D-8)
    text       TEXT NOT NULL,
    at         REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS replies (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    text    TEXT NOT NULL,
    at      REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS upvotes (
    post_id    INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(student_id),
    PRIMARY KEY (post_id, student_id)
);
CREATE TABLE IF NOT EXISTS materials (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id),
    kind       TEXT NOT NULL,                  -- file | report
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,                  -- text content (reports, transcripts, notes)
    visible_to_students INTEGER NOT NULL DEFAULT 0,
    at         REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id    INTEGER NOT NULL REFERENCES courses(id),
    title        TEXT NOT NULL,
    instructions TEXT NOT NULL,                -- the assignment as the lecturer uploaded it (text)
    deadline     REAL,                         -- optional (D-23)
    created_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions (
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id    TEXT NOT NULL REFERENCES students(student_id),
    filename      TEXT NOT NULL,
    content       TEXT NOT NULL,
    submitted_at  REAL NOT NULL,               -- the latest submission counts (versions are future work)
    review        TEXT,
    engine        TEXT,
    PRIMARY KEY (assignment_id, student_id)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_lectures_course   ON lectures(course_id);
CREATE INDEX IF NOT EXISTS idx_windows_lecture   ON checkin_windows(lecture_id);
CREATE INDEX IF NOT EXISTS idx_polls_lecture     ON polls(lecture_id);
CREATE INDEX IF NOT EXISTS idx_questions_poll    ON questions(poll_id);
CREATE INDEX IF NOT EXISTS idx_posts_lecture     ON posts(lecture_id);
CREATE INDEX IF NOT EXISTS idx_replies_post      ON replies(post_id);
CREATE INDEX IF NOT EXISTS idx_materials_lecture ON materials(lecture_id);
CREATE INDEX IF NOT EXISTS idx_enrollments_student ON enrollments(student_id);
"""


def _run(conn: sqlite3.Connection, script: str) -> None:
    """Like executescript, but it stays inside the current transaction."""
    for statement in re.sub(r"--[^\n]*", "", script).split(";"):
        if statement.strip():
            conn.execute(statement)


def _tables(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]


def _columns(conn, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]


def stored_version(conn: sqlite3.Connection) -> int:
    """0 = an empty file."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version:
        return version
    tables = _tables(conn)
    if "lectures" not in tables:
        return 0
    if "course_id" not in _columns(conn, "lectures"):
        return 1
    return 3 if "assignments" in tables else 2


# ------------------------------------------------------------------ the steps
def _from_1(conn: sqlite3.Connection) -> None:
    """Rebuild a first-demo file. It may also hold tables of a later version: the later app added its missing
    tables to the old file and then failed on `lectures`. Rows of both kinds are kept."""
    old = {t: [dict(r) for r in conn.execute(f'SELECT * FROM "{t}"')] for t in _tables(conn)}
    for table in old:
        conn.execute(f'DROP TABLE "{table}"')
    _run(conn, SCHEMA)

    def put(table: str, row: dict, how: str = "INSERT OR IGNORE") -> int:
        cols = ", ".join(row)
        return conn.execute(f"{how} INTO {table}({cols}) VALUES ({', '.join('?' * len(row))})",
                            tuple(row.values())).lastrowid

    # Students used to be keyed by ID number. Now the key comes from the name (D-3), so ID numbers are dropped.
    key = {}
    for s in old.get("students", []):
        key[s["student_id"]] = key_for_name(s["name"])
        put("students", {"student_id": key[s["student_id"]], "name": s["name"]})

    # Rows that already have today's shape (added by a later version) are copied as they are.
    legacy = {"students", "lectures", "tokens", "polls", "pulses", "pulse_hits", "checkins", "votes", "comments"}
    current = set(_tables(conn))
    copied = [t for t in ("courses", "settings", "enrollments", "devices", "assignments", "submissions")
              if t in old and t in current and t not in legacy]
    for table in copied:
        rows = old[table]
        if table == "devices":  # one phone per name now: the latest phone wins
            rows = sorted(rows, key=lambda r: -r["created_at"])
        for r in rows:
            if "student_id" in r:
                r["student_id"] = key.get(r["student_id"], r["student_id"])
            put(table, r)

    if old["lectures"]:
        first = min(lec["started_at"] for lec in old["lectures"])
        course = put("courses", {"name": "Imported from the first version", "created_at": first}, "INSERT")
        for student in set(key.values()):
            put("enrollments", {"course_id": course, "student_id": student})
        for lec in old["lectures"]:
            put("lectures", {"id": lec["id"], "course_id": course, "title": lec["title"],
                             "state": "closed" if lec["ended_at"] else "open", "created_at": lec["started_at"],
                             "opened_at": lec["started_at"], "closed_at": lec["ended_at"]})
    for c in old.get("checkins", []):
        put("attendance", {"lecture_id": c["lecture_id"], "student_id": key[c["student_id"]], "status": "present",
                           "method": c["method"], "at": c["at"]})
    asked_at = {}
    for p in old.get("polls", []):
        if "question" not in p:
            continue
        asked_at[p["id"]] = p["created_at"]
        put("polls", {"id": p["id"], "lecture_id": p["lecture_id"], "title": p["question"],
                      "state": "live" if p["is_open"] else "closed", "created_at": p["created_at"]})
        put("questions", {"id": p["id"], "poll_id": p["id"], "position": 0, "text": p["question"], "kind": "choice",
                          "options": json.dumps(json.loads(p["options"]), ensure_ascii=False)})
    for v in old.get("votes", []):
        put("answers", {"question_id": v["poll_id"], "student_id": key[v["student_id"]],
                        "option_index": v["option_index"], "at": asked_at[v["poll_id"]]})
    for c in old.get("comments", []):
        put("posts", {"lecture_id": c["lecture_id"], "text": c["text"], "at": c["at"],
                      "student_id": None if c["anonymous"] else key.get(c["student_id"])})


def _from_2(conn: sqlite3.Connection) -> None:
    _run(conn, SCHEMA)  # version 3 only added tables


def _from_3(conn: sqlite3.Connection) -> None:
    _run(conn, INDEXES)


ACCOUNTS = """
CREATE TABLE lecturers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT UNIQUE,                 -- NULL = courses from before accounts, waiting for their owner
    password_hash TEXT NOT NULL DEFAULT '',
    session_key   TEXT NOT NULL DEFAULT '',    -- changes with the password, which signs out other browsers
    created_at    REAL NOT NULL
);
CREATE TABLE new_courses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lecturer_id INTEGER NOT NULL REFERENCES lecturers(id),
    name        TEXT NOT NULL,
    join_code   TEXT NOT NULL UNIQUE,          -- in the Join QR: only who has it can see the names
    created_at  REAL NOT NULL
);
CREATE TABLE new_students (
    student_id  TEXT PRIMARY KEY,              -- lecturer + key of the name: lecturers never share a student
    lecturer_id INTEGER NOT NULL REFERENCES lecturers(id),
    name        TEXT NOT NULL
);
CREATE TABLE new_devices (
    device_token TEXT NOT NULL,
    lecturer_id  INTEGER NOT NULL REFERENCES lecturers(id),
    student_id   TEXT NOT NULL UNIQUE REFERENCES students(student_id),  -- one name <-> one phone
    created_at   REAL NOT NULL,
    PRIMARY KEY (device_token, lecturer_id)    -- the same phone can join classes of several lecturers
);
"""


def _from_4(conn: sqlite3.Connection) -> None:
    """Everything that exists goes to one account without an email. The owner takes it over with the server PIN."""
    _run(conn, ACCOUNTS)
    owner = 1
    if any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("courses", "students")):
        conn.execute("INSERT INTO lecturers(id, name, created_at) VALUES (?, 'Courses from before accounts', 0)", (owner,))
    for c in conn.execute("SELECT * FROM courses").fetchall():
        conn.execute("INSERT INTO new_courses VALUES (?, ?, ?, ?, ?)",
                     (c["id"], owner, c["name"], new_join_code(), c["created_at"]))
    conn.execute("INSERT INTO new_students SELECT student_id, ?, name FROM students", (owner,))
    conn.execute("INSERT INTO new_devices SELECT device_token, ?, student_id, created_at FROM devices", (owner,))
    for table in ("courses", "students", "devices"):
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE new_{table} RENAME TO {table}")
    for table in ("students", "devices", "enrollments", "attendance", "answers", "posts", "upvotes", "submissions"):
        conn.execute(f"UPDATE {table} SET student_id = ? || student_id WHERE student_id IS NOT NULL",
                     (student_key(owner, ""),))
    for key in ("provider", "model", "api_key", "public_url"):  # these settings are now per lecturer
        conn.execute("UPDATE settings SET key = ? WHERE key = ?", (f"lecturer/{owner}/{key}", key))
    conn.execute("CREATE INDEX idx_courses_lecturer ON courses(lecturer_id)")


def _from_5(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE students ADD COLUMN id_number TEXT")  # NULL = not on the lecturer's list
    conn.execute("CREATE UNIQUE INDEX idx_students_id_number ON students(lecturer_id, id_number)")
    conn.execute("ALTER TABLE posts ADD COLUMN by_lecturer INTEGER NOT NULL DEFAULT 0")


def _from_6(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE submissions ADD COLUMN comparison TEXT")           # the student pressed "Compare"
    conn.execute("ALTER TABLE submissions ADD COLUMN lecturer_comparison TEXT")  # the lecturer did; the student doesn't see it


def _from_7(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE assignments ADD COLUMN file_name TEXT")  # NULL = the assignment is only typed text
    conn.execute("""CREATE TABLE assignment_files (
        assignment_id INTEGER PRIMARY KEY REFERENCES assignments(id) ON DELETE CASCADE,
        data          BLOB NOT NULL,       -- the lecturer's file, exactly as it was uploaded
        text          TEXT NOT NULL        -- only for the AI; '' = it can't be read (a scan)
    )""")
    conn.execute("""CREATE TABLE submission_files (
        assignment_id INTEGER NOT NULL,
        student_id    TEXT NOT NULL,
        data          BLOB NOT NULL,       -- the student's file, exactly as it was submitted
        PRIMARY KEY (assignment_id, student_id),
        FOREIGN KEY (assignment_id, student_id) REFERENCES submissions(assignment_id, student_id)
            ON DELETE CASCADE ON UPDATE CASCADE
    )""")
    conn.execute("ALTER TABLE materials ADD COLUMN file_name TEXT")    # NULL = only a written note
    conn.execute("""CREATE TABLE material_files (
        material_id INTEGER PRIMARY KEY REFERENCES materials(id) ON DELETE CASCADE,
        data        BLOB NOT NULL
    )""")



def _from_8(conn: sqlite3.Connection) -> None:
    """Materials move from the lecture to its course (D-42). What was hidden in a draft lecture stays hidden."""
    conn.execute("""CREATE TABLE new_materials (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        course_id  INTEGER NOT NULL REFERENCES courses(id),
        lecture_id INTEGER REFERENCES lectures(id),   -- AI texts are about one lecture; files belong to the whole course
        kind       TEXT NOT NULL,                     -- file (or a note) | summary | report | transcript
        title      TEXT NOT NULL,
        content    TEXT NOT NULL,
        visible_to_students INTEGER NOT NULL DEFAULT 0,
        at         REAL NOT NULL,
        file_name  TEXT                               -- NULL = only text
    )""")
    is_summary = "m.kind = 'report' AND m.title = 'Lecture summary'"
    conn.execute(f"""INSERT INTO new_materials
        SELECT m.id, l.course_id, m.lecture_id, CASE WHEN {is_summary} THEN 'summary' ELSE m.kind END,
               CASE WHEN {is_summary} THEN 'Summary: ' || l.title ELSE m.title END, m.content,
               CASE WHEN l.state = 'draft' THEN 0 ELSE m.visible_to_students END, m.at, m.file_name
        FROM materials m JOIN lectures l ON l.id = m.lecture_id""")
    for m in conn.execute("SELECT id, title FROM new_materials WHERE title = file_name").fetchall():
        conn.execute("UPDATE new_materials SET title = ? WHERE id = ?", (Path(m["title"]).stem, m["id"]))  # without ".pdf"
    conn.execute("DROP TABLE materials")
    conn.execute("ALTER TABLE new_materials RENAME TO materials")
    conn.execute("CREATE INDEX idx_materials_course ON materials(course_id)")
    conn.execute("CREATE INDEX idx_materials_lecture ON materials(lecture_id)")


STEPS = {1: _from_1, 2: _from_2, 3: _from_3, 4: _from_4, 5: _from_5, 6: _from_6, 7: _from_7, 8: _from_8}


def upgrade(conn: sqlite3.Connection) -> None:
    """Bring the file to SCHEMA_VERSION. One transaction: a failure leaves the file exactly as it was."""
    conn.execute("PRAGMA foreign_keys = OFF")  # tables are rebuilt; the links are checked before committing
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = stored_version(conn)  # read again inside the lock: another process may have just finished
        if version == 0:
            _run(conn, SCHEMA)
            _run(conn, INDEXES)
            version = 4
        for step in range(version, SCHEMA_VERSION):
            STEPS[step](conn)
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise RuntimeError(f"The upgrade would leave {len(broken)} broken links ({broken[0][0]})")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
