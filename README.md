# Acoustic Attendance — a web-based teaching tool

Course project, Introduction to Software Engineering (OOP/OOD): **Ex2, turned from a demo into a product.**

**Live:** https://soundcheck.pythonanywhere.com

> **This repository is the extension of Ex2.** It starts from the submitted version of
> [SoftwareEngineering_Ex2](https://github.com/shiral2571-alt/SoftwareEngineering_Ex2) (commit `b7b8031`, with its full history),
> and continues development from there. The original repository stays as it was submitted.

## The course project: what was improved
In Ex2 we built a demo that works. In the project we asked what stops a lecturer from relying on it every week, measured it, and fixed it.

| Problem in the Ex2 version | Improvement | How we know |
|---|---|---|
| **Check-ins were lost when a whole class checked in together:** with 40 simulated phones, only 25 students were marked present | Every request uses its own database connection; a production server instead of the development one | [Load test](docs/LOAD_TEST.md): 200 of 200 marked present, no failed requests |
| **An old database file broke the app** (it happened on a teammate's laptop) | Files are upgraded automatically, after a backup | Tests with a real first-version file, and with an upgrade that fails in the middle |
| **The address changed on every start,** and sometimes never went online | Runs on a free cloud host with a fixed address; the laptop start script checks the address and replaces a dead one | [Deployment guide](docs/DEPLOY.md) |
| **One shared PIN:** everyone who logged in saw every course, and the list of all students was open to anyone with the address | Accounts for lecturers, fully separate; a class code for students | [A test](tests/test_accounts.py) tries every lecturer address as another lecturer |
| **A new user needed us next to them** | A home page, an upload that finds the names in any Excel list, and a guide to the first check-in | Walked through in a browser. **Not yet tried by a new lecturer** |
| **Teaching feedback needed a transcript** pasted by hand | Upload the recording itself; it is transcribed and reviewed in the background | Tests with a fake AI. **Not yet tried with a real provider** |
| **Tests ran only when we remembered** | GitHub runs them on every push, on Windows and Linux, with a simulated class of 40 | [`.github/workflows/tests.yml`](.github/workflows/tests.yml) |

**Specification, milestones and what is left:** [docs/PROJECT.md](docs/PROJECT.md).

## Problem
Taking attendance by hand wastes lecture time. The usual fix is a static QR code or a code on the board, and a photo of it gets sent on WhatsApp to a friend at home. Students' questions and quick checks of understanding are also scattered across different tools, and the lecturer gets little feedback on their own teaching.

## Our solution (scope)
One simple web app per course, built around **the lecture as an object**: *Draft → Open → Closed*, and everything stays editable after the lecture.
- **Attendance:** at a moment the lecturer chooses, the laptop plays a short-lived code as **sound** ([ggwave](https://github.com/ggerganov/ggwave)) or shows a **rotating QR**. Students check in with one tap. The microphone opens for a few seconds and closes again.
- **Polls, a forum and AI tools** are attached to each lecture.

Every requirement, priority (MoSCoW) and design decision is in **[docs/SRS.md](docs/SRS.md)**. Background: [docs/CONCEPT.md](docs/CONCEPT.md).

## Assignment documents
| To-Do | Document |
|---|---|
| 1 · Problem and scope | This README |
| 3 · Tools report (tested in real life) | [docs/TOOLS_REPORT.md](docs/TOOLS_REPORT.md) |
| 4 · SoW (with happy and edge cases) | [docs/SOW.md](docs/SOW.md) |
| 5 · SRS (requirements, MoSCoW, decision log) | [docs/SRS.md](docs/SRS.md) |
| 6 · Use cases (client stories) | [docs/USE_CASES.md](docs/USE_CASES.md) |
| 7 · Software components | [docs/COMPONENTS.md](docs/COMPONENTS.md) |
| 8 · Class, sequence and state diagrams | [docs/DIAGRAMS.md](docs/DIAGRAMS.md) |
| 9 · Testing strategy | [docs/TESTING_STRATEGY.md](docs/TESTING_STRATEGY.md) |
| 10 · Demo web app | `app/` (see *Run it* below) |
| 12 · Conclusions | [docs/CONCLUSIONS.md](docs/CONCLUSIONS.md) |

| # | Assignment feature | In the app |
|---|---|---|
| 1 | Automatic attendance + spreadsheet | Check-in window by sound or rotating QR; Present / Late / Absent, editable by the lecturer; live sheet + Excel per course |
| 2 | Comments & suggestions | A forum per lecture: named or **fully anonymous** posts, lecturer posts and replies, 👍 "me too", delete |
| 3 | KISS polls | Sets of questions prepared in advance (in the app or from an xlsx/csv template): quiz with a correct answer, multiple choice, free text |
| 4 | ML summary of class video | **Teaching feedback for the lecturer**: upload the Zoom transcript → measured pace and filler words + short AI feedback |
| 5 | LLM homework review | The lecturer publishes an assignment (optional deadline). **Students** submit from the phone (code, Word, PDF or a GitHub link) and get an AI review of it. A separate button compares it with the class, never revealing others' work. The **lecturer** sees every submission and review |

**AI provider:** choose Gemini, Claude or OpenAI and a model in ⚙ Settings, and paste an API key. The key stays on the server. Without a key, offline fallbacks run.
**Out of scope:** Moodle/Zoom integration, and personal data beyond names and ID numbers. See SRS §8 for everything marked *Won't*.

## Run it
```bash
py -m pip install -r requirements.txt
py run.py
```
Open `http://localhost:5000`, create a lecturer account and a first course. **Try it with sample names** fills in fictional students.

**Courses from before accounts:** the server prints a PIN. Choose *Create an account*, open *This server already has courses*, and type the PIN to move them to your account.
Forgot the password: `py tools/reset_password.py your@email`.

A database file from an older version is upgraded automatically on the first start. The original is kept next to it as `teaching_tool.v<version>-<date>.bak`.

Phones need HTTPS for the microphone, so open a tunnel in a second terminal:
```bash
cloudflared tunnel --url http://localhost:5000
```
Then paste the `https://…trycloudflare.com` link in **⚙ Settings → Phone address**, or start the server with `PUBLIC_URL` set to it. Every QR code points there, so the laptop can stay on `localhost`.

### One-command demo start (Windows)
`start_demo.ps1` does all of the above: it opens the tunnel, checks that the address is really online (and gets another one if not), starts the app with that address as the phone address, and opens the dashboard. Double-click `start_demo.cmd`, or run:
```powershell
.\start_demo.ps1            # normal start
.\start_demo.ps1 -Fresh     # empty database; the old one is kept as teaching_tool.<date>.bak
```
The quick-tunnel address changes on every start, so the Join QR is always the way in, never a link written in advance. If phones can't open the address, connect the laptop to a phone hotspot and run the script again. Ctrl+C, or closing the window, stops the app and the tunnel.

### In the cloud
A fixed address and no tunnel: [docs/DEPLOY.md](docs/DEPLOY.md).

## Demo script (10 min)
1. **Home page → Create your first course:** sign up, upload an Excel list (or use the made-up students).
2. **Prepare:** create *Lecture 6* (it starts as **Draft**, so students can't see it). Add a poll, or import one from the template.
3. **Open** the lecture and press **📱 Join QR**. Students scan it and type their ID number, once per phone. The made-up numbers are in `data/sample_roster.csv` (8 students) and `data/demo/class_list.xlsx` (20 students, in Hebrew). **✎ Edit the list** changes, adds and removes students.
4. **🔊 Start check-in (sound):** students tap **Check in**, and the sheet fills live. Press **■ End check-in**. Set a latecomer to **Late** by hand.
5. Show the fallback: **🔲 Start check-in (QR)**, a code that changes every 15 s.
6. **Polls:** press **▶ Launch** and show the live bars and the % correct.
7. **Forum:** an anonymous question gets 👍 votes, and you reply.
8. **AI feedback:** upload `data/demo/lecture_transcript.vtt` and get **teaching feedback**. **📝 Assignments** (at the top): **+ New assignment** and publish; a student submits `data/demo/homework/student_noa.py` from the phone and gets a review.
9. **■ Close** the lecture, then show that you can still edit it, or **↺ Reopen** it. Download **⬇ Excel**.

## Tests
```bash
py -m pytest -q
```
- `tests/test_services.py` tests each service class with a fake clock: lecture lifecycle, token expiry, check-in windows, polls, the forum, AI fallbacks and the export.
- `tests/test_routes.py` runs the phone and lecturer flows through the HTTP API.
- `tests/test_accounts.py`: two lecturers on one server never see or change each other's data; sign-up, passwords, deleting.
- `tests/test_name_finder.py`: student lists as lecturers really have them.
- `tests/test_product.py` covers the course project: many phones at once, database upgrades, login limits and recordings.
- `tests/test_reliability.py`: what could go wrong in the middle of a class, such as AI feedback during a check-in.
- `py tools/load_test.py` simulates whole classes of phones ([results](docs/LOAD_TEST.md)).
- `py tools/live_class.py` (or double-click `start_live_class.cmd`) shows the same class checking in to the Ex2 version and to this version, side by side. Both are real servers; the old one is taken from the git history.

## In a future version
- **Switch between Hebrew and English.** Today the feedback is meant to be in Hebrew, also for work written in English. We would add a language option, so that when an assignment is written in English, the AI gives its feedback in English too.

## Project layout
```
app/
  name_finder.py     finds the names in any Excel or CSV list
  roster.py          RosterSource (interface) · File/PastedRosterSource · CourseService · CourseRoster
  identity.py        DeviceRegistry: one name ↔ one phone per lecturer (HttpOnly cookie), lecturer reset
  lectures.py        LectureService (Draft → Open → Closed, reopen) · MaterialService
  attendance.py      AttendanceService: check-in windows, tokens, Present / Late / Absent
  polls.py           PollService · Question · xlsx/csv import + template
  forum.py           ForumService: posts, replies, 👍, delete
  llm.py             LLMClient (interface) · ClaudeClient · GeminiClient · OpenAIClient · OfflineClient · LLMSettings
  ai_tools.py        teaching feedback · student summary
  github_link.py     reads the code of a GitHub link for the AI review
  homework.py        AssignmentService · student review prompt (feature 5)
  recordings.py      recording → transcript → teaching feedback
  jobs.py            JobRunner: long tasks in the background
  accounts.py        AccountService: sign-up, passwords, who owns what, deleting a course or an account
  login.py           limits on guessing passwords and the server PIN
  db.py              Database: one connection per thread, backup before an upgrade
  migrations.py      the schema and the upgrade steps
  textfiles.py       Word / PDF / text / code → plain text
  export.py          ExcelExporter
  routes_*.py        Flask routes (thin; logic lives in the services)
  static/sound.js    ggwave broadcast / listen
  templates/         landing.html (home page) · student.html (phone) · lecturer.html (laptop / projector)
tools/reset_password.py  a new password for a lecturer who forgot it
tools/load_test.py   simulates a class of phones
tools/live_class.py  live before-and-after screen for the presentation
wsgi.py, Dockerfile  entry points for cloud hosts
spike/sound-test/    the original proof-of-concept page used for the real-device tests
docs/                SOW · SRS · USE_CASES · COMPONENTS · DIAGRAMS · TESTING_STRATEGY · TOOLS_REPORT · CONCLUSIONS
                     (+ CONCEPT, REQUIREMENTS_CHECK, SCHEDULE: working notes)
```
