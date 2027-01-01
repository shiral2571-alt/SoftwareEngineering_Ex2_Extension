# Software Requirements Specification (SRS)

**Project:** Acoustic Attendance — a web-based teaching tool
**Course:** Introduction to Software Engineering (OOP/OOD), Ex2
**Version:** 0.2 · 2026-11-16 (status column updated after implementation)
**Related documents:** [README](../README.md) · [SoW](SOW.md) · [Use cases](USE_CASES.md) · [Components](COMPONENTS.md) · [Diagrams](DIAGRAMS.md) · [Testing strategy](TESTING_STRATEGY.md) · [Tools report](TOOLS_REPORT.md) · [Conclusions](CONCLUSIONS.md) · [CONCEPT](CONCEPT.md)

---

## 1. Introduction

### 1.1 Purpose
This document specifies what the system must do and why. Every design decision agreed by the team is recorded here, and each requirement has a priority. Design documents (components, class and sequence diagrams) and the testing strategy are derived from this document.

### 1.2 Scope
A web application for **lecturers** and the **students** of their courses. Each lecturer has an account and sees only their own courses (D-29). Students use it on their smartphones, in the browser, with no installation. The lecturer uses it on the classroom laptop and projector.

| # | Assignment feature | Covered by |
|---|---|---|
| 1 | Automatic attendance + online/offline spreadsheet (**main feature**) | §4.4 Attendance |
| 2 | Comments and suggestions, real time / offline | §4.6 Forum |
| 3 | On-the-spot KISS polls | §4.5 Polls |
| 4 | ML summary of the class video | §4.7.2 Teaching feedback |
| 5 | Deep LLM review of homework with comparison | §4.7.4 Student homework review |

### 1.3 Definitions
| Term | Meaning |
|---|---|
| **Course** | A group of lectures with its own student list (roster) |
| **Lecture** | One class meeting. It is an object with a lifecycle: Draft → Open → Closed (§3) |
| **Roster** | The list of students in a course: names and **ID numbers** (a list of names only also works) |
| **Check-in** | A student proving presence in a lecture, by sound or by QR |
| **Check-in window** | A short period, opened by the lecturer, during which check-in is possible |
| **Token** | A short random code (6 characters) that the server issues for one check-in window |
| **Sound check-in** | The laptop plays the token as sound ([ggwave](https://github.com/ggerganov/ggwave)); phones decode it |
| **Poll** | A set of one or more questions that the lecturer launches during or after a lecture |
| **LLM provider** | An external AI service: Anthropic (Claude), Google (Gemini) or OpenAI |
| **MoSCoW** | Priority: **M**ust, **S**hould, **C**ould, **W**on't (now) |

### 1.4 Priorities (MoSCoW)
- **Must:** required for the demo; the project fails without it.
- **Should:** important; planned for the demo if time allows.
- **Could:** nice to have.
- **Won't (now):** designed and justified here, but **not implemented**. The assignment says "you should only design what can be implemented".

---

## 2. Overall description

### 2.1 Users
| User | Device | Goals |
|---|---|---|
| **Lecturer** (exactly one) | Laptop + projector | Run lectures, take attendance with minimal class time, ask polls, answer questions, get AI feedback |
| **Student** | Own smartphone (browser) | Check in with one tap, answer polls, ask questions (optionally anonymously) |

### 2.2 Operating environment
- **Server:** Python + Flask + SQLite, running on the lecturer's laptop.
- **Network:** phones reach the server through an HTTPS tunnel (Cloudflare). HTTPS is required for microphone access.
- **Phones:** iPhone with Safari and Android with Chrome, current versions.

### 2.3 Constraints (from the assignment)
- **CON-1** No integration with Moodle or Zoom, and no personal data beyond the student's name.
- **CON-2** Design only what can be implemented.
- **CON-3** KISS: a simple smartphone web app.
- **CON-4** It must work in the real classroom (a large lecture hall) and be demoed in about 10 minutes.
- **CON-5** Composing existing code is preferred over writing everything.

### 2.4 Assumptions
- **AS-1** University students are trusted to behave like adults. For example, anonymous questions are not abused, and the lecturer can delete them if needed.
- **AS-2** The lecture pauses for 1–2 minutes during check-in, because everyone is busy with their phones anyway. So an audible check-in sound does not disturb teaching.
- **AS-3** The lecturer can export a names list (CSV or Excel) from Moodle by hand.

---

## 3. Domain model: the lecture as an object

```
Lecturer 1 ── * Course 1 ── * Lecture
                 │              ├── * AttendanceRecord (student, status, method, time)
                 │              ├── * Poll ── * Question ── * Answer
                 │              ├── * ForumPost ── * Reply
                 │              └── * AI report (only for the lecturer)
                 ├── * Material (files, notes, lecture summaries)
                 └── * Student (name, linked phone)
```

**Lecture lifecycle**

```
 [Draft] ──open──▶ [Open] ──close──▶ [Closed]
                     ▲                  │
                     └────reopen────────┘
```

| State | Lecturer | Students |
|---|---|---|
| **Draft** | Prepares the lecture: title, polls in advance | **Cannot see it** |
| **Open** | Runs check-in windows, launches polls, answers questions | See it; can check in (during a window), answer polls and post |
| **Closed** | Can still edit **everything**: attendance, polls, replies, AI reports | Can still read and post in the forum; cannot check in |

---

## 4. Functional requirements

Format: **ID · requirement · priority**. Status in the current demo: ✅ exists · 🔧 to build or change.

### 4.1 Lecturer access
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-1.1 | A lecturer signs up and signs in with an email and a password (until the project: one shared PIN) | Must | ✅ |
| FR-1.2 | Several lecturers use one server; none can see or change another's courses, students, AI key or phone address | Must (was Won't) | ✅ |
| FR-1.3 | Students join with a class code, inside the Join QR. Names are shown only to someone who has the code | Must | ✅ |
| FR-1.4 | A lecturer can change the password, rename a course, and delete a course or the whole account with its data | Should | ✅ |
| FR-1.5 | A new lecturer gets from the home page to a first check-in without instructions: upload a list, then four guided steps | Should | ✅ |

### 4.2 Courses and roster
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-2.1 | The lecturer creates courses; each course has its own roster and lectures | Must | ✅ |
| FR-2.2 | Roster import from CSV or xlsx as the file is: the names and ID numbers are found under Hebrew or English titles, anywhere in the sheet, or without titles. The lecturer checks them before they are saved. Everything else in the file is ignored | Must | ✅ |
| FR-2.3 | Re-importing the same list keeps past attendance (stable internal key per student). A list with ID numbers adds them to students who had none | Must | ✅ |
| FR-2.5 | The lecturer **edits the list in the site**: names, ID numbers, new students, and removing a student with everything they did in the course. All edits are saved together or not at all | Must | ✅ |
| FR-2.4 | A student identifies with their **ID number**, once per phone. If the list has no ID numbers, they pick their name | Must | ✅ |

### 4.3 Lectures
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-3.1 | The lecturer creates a lecture in **Draft**. Only the lecturer sees drafts | Must | ✅ |
| FR-3.2 | The lecturer **opens** a lecture; students now see it | Must | ✅ |
| FR-3.3 | The lecturer **closes** a lecture and can **reopen** it, for example after closing by mistake | Must | ✅ |
| FR-3.4 | A lecture list per course: open any past lecture and view or edit its attendance, polls and forum, rename it or delete it (D-43) | Must | ✅ |
| FR-3.5 | Share files (PDF, PowerPoint, Word, Excel, pictures, text, code; up to 20 MB each, several at once) and notes, **in one list for the whole course**, sorted by name ("Lecture 9" before "Lecture 10"). The lecturer can rename, hide or delete each one. Students open or download **the file exactly as it was uploaded** (D-42) | Should | ✅ |

### 4.4 Attendance (main feature)
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-4.1 | **Registration:** once per phone, the student types their ID number (or picks their name, FR-2.4). One student ↔ one phone. Another phone choosing a taken student is refused. Picking a different name on the same phone releases the old one | Must | ✅ |
| FR-4.2 | The lecturer can **reset** a name, for example when a student gets a new phone or someone took a name that isn't theirs | Must | ✅ |
| FR-4.3 | **Check-in window:** the lecturer opens a short check-in window at a moment they choose, by **sound** or by **QR**. **There is no automatic stop:** the window closes only when the lecturer ends it (D-14). Whoever missed it is late | Must | ✅ |
| FR-4.4 | **Sound check-in:** the laptop re-broadcasts a fresh token every ~10 s while the window is open. The student taps *Check in*, the **mic opens, hears one valid token and closes immediately** | Must | ✅ |
| FR-4.4a | **Get ready early:** while the lecture is open, the student can tap *Get ready to check in* **before** the lecturer starts the sound. The phone then waits for up to 2 minutes (with a countdown and a *Stop listening* button), so the first broadcast is not missed (D-16) | Must | ✅ |
| FR-4.5 | **Audible sound by default.** Ultrasound is an option in Settings (§7, D-2) | Must | ✅ |
| FR-4.6 | **QR check-in:** the projector shows a QR code that changes every ~15 s; students scan it with the phone camera | Must | ✅ |
| FR-4.6a | **Phone address:** the lecturer saves the public https:// address (e.g. the tunnel link) in Settings, or the start script passes it as `PUBLIC_URL`. Every QR code points there, so the laptop can keep using `localhost` (D-21) | Must | ✅ |
| FR-4.7 | Tokens are short-lived (≈20 s sound, ≈30 s QR) and valid only for the current lecture. The server rejects unknown, expired or foreign tokens | Must | ✅ |
| FR-4.8 | **Statuses:** *Present* (checked in during a window), *Late*, *Absent*. **Late is set only by the lecturer, by hand.** The lecturer can change any status manually, also after the lecture is closed | Must | ✅ |
| FR-4.9 | A phone that already checked in a student in this lecture cannot switch to another name in the same lecture | Must | ✅ |
| FR-4.10 | **Live attendance sheet:** counter (e.g. 32/40, also in large on the projector during a check-in), a filter by status, status per student, time, method, and whether a phone is linked | Must | ✅ |
| FR-4.11 | **Offline sheet:** Excel export per lecture, a course overview (students × lectures) and a homework sheet (who submitted what, and when) | Must | ✅ |
| FR-4.12 | Attendance and participation are **separate**: a student who is Absent or Late, for example watching from home on Zoom, can still answer polls and post in the forum | Must | ✅ |
| FR-4.13 | Head count from a class photo as a sanity check | Won't | — |
| FR-4.14 | Presence pulses during the lecture, a check-out sound, continuous listening | Won't | removed |

### 4.5 Polls
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-5.1 | A poll is a **set of one or more questions** | Must | ✅ |
| FR-5.2 | **Quiz questions:** multiple choice with a marked correct answer. The lecturer chooses whether students see the correct answer after answering | Must | ✅ |
| FR-5.3 | **Feedback questions:** multiple choice without a correct answer | Must | ✅ |
| FR-5.4 | **Free-text answers**, only for feedback questions (e.g. "How was the lecture?"). Quiz questions are never free text | Should | ✅ |
| FR-5.5 | Polls are prepared **in advance** inside the app, as part of a Draft or Open lecture, and launched with one click during the lecture. They can also be launched after the lecture | Must | ✅ |
| FR-5.6 | Poll import from **xlsx or csv** in a fixed format, with a downloadable template: `question, type, option1..option4, correct` | Should | ✅ |
| FR-5.7 | One answer per student per question; live results as bars; for quizzes, the % correct | Must | ✅ |
| FR-5.8 | Polls and results stay available in the lecture after it is closed | Must | ✅ |

### 4.6 Forum: questions and comments
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-6.1 | Each lecture has a **forum tab**. Students post questions or comments, during or after the lecture | Must | ✅ |
| FR-6.2 | The student chooses **named** or **anonymous**. Anonymous means **fully anonymous**: no name is stored, not even for the lecturer | Must | ✅ |
| FR-6.3 | The lecturer **replies** to a post, and students see the reply | Must | ✅ |
| FR-6.4 | The lecturer can **delete** a post | Must | ✅ |
| FR-6.6 | The lecturer **writes posts** to the class, not only replies. They are marked *Lecturer* and shown first | Should | ✅ |
| FR-6.7 | A student can **delete their own post**, also an anonymous one: only the phone that wrote it holds the key, and no name is stored | Should | ✅ |
| FR-6.5 | 👍 "Me too" on a question, so the lecturer sees what matters most to the class | Should | ✅ |

### 4.7 AI tools

#### 4.7.1 AI settings
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-7.1 | The lecturer chooses a **provider** (Anthropic Claude, Google Gemini, OpenAI) and a **model**, and pastes an **API key** | Must | ✅ |
| FR-7.1a | **Model list:** for each provider, the 2–3 best-known models, from a **cheap/fast** one (usually usable on a free tier where the provider offers one) up to the **strongest** one. Exact model IDs are confirmed when implemented, and a "custom model ID" field covers newer models | Must | ✅ |
| FR-7.1b | After a key is entered, the list is refreshed from the provider's own *list models* endpoint, so it stays current | Could | 🔧 |
| FR-7.2 | The key is stored **on the server only**, never sent to the browser, and shown masked (e.g. `sk-…abcd`) | Must | ✅ |
| FR-7.3 | A **Test connection** button | Must | ✅ |
| FR-7.4 | Without a key, AI features fall back to offline methods, and the screen says so | Must | ✅ |

#### 4.7.2 Teaching feedback (feature 4, for the **lecturer only**)
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-7.5 | Upload a **transcript** (.vtt, .srt or .txt; Zoom produces one automatically) to a lecture | Must | ✅ |
| FR-7.6 | A **ready-made prompt** (D-17) is sent with the transcript and the measured statistics to the selected provider and model. It returns a **short** report with these sections: (1) **student questions**: how many were asked, how many answered, how many postponed or cut off for time; (2) **overall**: enough examples? clear and in a sensible teaching order? professional mistakes to correct?; (3) **3 points to keep**; (4) **3 points to improve**; (5) **the lecturer's commitments to students** (e.g. "I'll get back to you"), listed as **tasks** ☐. The model must say so when the transcript is not good enough, and must not guess | Must | ✅ |
| FR-7.6a | Every saved AI report starts with the **model that produced it** (e.g. *Google Gemini · gemini-3.5-flash-lite*, or *Offline*), so the lecturer knows how much to trust it | Must | ✅ |
| FR-7.6b | The teaching-feedback report is written **in Hebrew** (D-18) | Must | ✅ |
| FR-7.7 | Offline statistics from the transcript timestamps: words per minute and filler-word count | Should | ✅ |
| FR-7.8 | Upload a **video or audio** file, which is transcribed first. This needs a provider with speech-to-text (OpenAI or Gemini); Claude has none | Could | ✅ (not tested with a real provider) |
| FR-7.9 | The lecturer edits the ready-made prompt | Could | 🔧 |
| FR-7.10 | A lecture summary **for students** | Could | ✅ |
| FR-7.11 | A link (URL) to a Zoom recording | Won't | — |
| FR-7.12 | The report is saved with its lecture, in the AI tab. A summary for students also appears in the course materials | Should | ✅ |

#### 4.7.3 Lecturer batch review (removed, D-24)
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-7.13 | ~~The lecturer uploads all submissions at once → per-student LLM review~~ Replaced by the assignments flow (§4.7.4) | Removed | — |
| FR-7.14 | ~~A cross-student similarity table~~ Replaced by the qualitative comparison in the student review (FR-7.18) | Removed | — |
| FR-7.15 | ~~Review from a list of GitHub repository links~~ (D-19) | Removed | — |

#### 4.7.4 Student homework review (feature 5: "Students & teachers can get a deep review… including comparisons to other students' work")
| ID | Requirement | Priority | Demo |
|---|---|---|---|
| FR-7.16 | The lecturer publishes an **assignment** in a course: a title, instructions as text, a **file (PDF, Word, text)** or both, and an **optional deadline**. Students get **the file exactly as it was uploaded** (a PDF opens in the browser). Its text is used only for the AI; if it can't be read (a scan), the lecturer is told, and the review says so (D-37) | Must | ✅ |
| FR-7.17 | Files are read as text by format: **Word (.docx), PDF, text and code**. Scans and handwriting are not supported (no OCR) | Must | ✅ |
| FR-7.18 | A student submits their work from the phone and gets an **AI review** that sees **the assignment and their work**. It is written in Hebrew: meeting the requirements, strengths, what to improve | Must | ✅ |
| FR-7.19 | The AI **never reveals** another student's work (no quotes, no descriptions), never invents facts (it marks them "לבדיקה"), and gives no grade. Other submissions reach the AI as text only, without names | Must | ✅ |
| FR-7.20 | Submitting again **replaces** the earlier submission, and the **date of the latest submission** is shown. Submissions after the deadline are accepted and marked **late** (D-23) | Must | ✅ |
| FR-7.21 | The lecturer sees how many submitted, who did not, and every submission: name, file, latest date, late flag, and the review the student got | Must | ✅ |
| FR-7.22 | Keep every version of a submission (history) | Won't (now) | — |
| FR-7.23 | ~~The batch tool reads Word/PDF and ignores quotations~~ The file reader (FR-7.17) now serves the assignments flow | Removed | — |
| FR-7.24 | The lecturer can **edit** a published assignment (title, text, deadline). Submissions and their reviews stay; late or not follows the current deadline | Must | ✅ |
| FR-7.25 | A student can submit a **GitHub link** (project, folder or file) of **any size**. The link is always saved. The AI then reads the code; pictures, libraries and hidden folders are skipped. If the code can't be read, the submission still counts and the student sees why (D-34) | Must | ✅ (not tested with a real AI model) |
| FR-7.26 | If the AI did not get the whole work (or the whole assignment text), the review **starts** by saying it is partial, what was read and what was not. The program writes this, not the AI | Must | ✅ (not tested with a real AI model) |
| FR-7.27 | **Comparing with the class is a separate button**, one for the student and one for the lecturer (for each submission). The AI then sees up to 5 recent submissions of others, without names (D-22), and answers in general terms only. The text says how many submissions it is based on; with no others it says there is **nobody to compare with** and the AI is not asked. Each of them sees only the comparison they asked for (D-36) | Must | ✅ (not tested with a real AI model) |

---

## 5. Non-functional requirements
| ID | Category | Requirement |
|---|---|---|
| NFR-1 | Usability (KISS) | A student checks in with **at most 2 taps** after the first registration. No typing, no app installation |
| NFR-2 | Usability | The lecturer starts a check-in window with **one click** |
| NFR-3 | Performance | 40 phones complete check-in within **60 seconds** of the window opening |
| NFR-4 | Privacy | The microphone is open **only** during the student's own check-in: at most 2 minutes when the student gets ready early, usually a few seconds, and it always closes right after a valid code. Sound is decoded **inside the phone's browser**; only the 6-character token reaches the server |
| NFR-5 | Privacy | Only names and ID numbers are stored. Phones never receive an ID number, and the lecturer's screen, which is projected, shows only its last 4 digits (the search accepts any part of it). Fully anonymous posts store no student reference |
| NFR-6 | Security | API keys stay on the server, and the lecturer pages require the PIN |
| NFR-7 | Security | Students cannot fake attendance from outside the room: tokens are short-lived and issued only while a window is open, and QR codes rotate |
| NFR-8 | Reliability | There is always a fallback: sound → QR → manual. An AI failure never blocks the rest of the app |
| NFR-9 | Compatibility | Works on iPhone Safari and Android Chrome over HTTPS |
| NFR-10 | Maintainability | Replaceable parts sit behind interfaces: `RosterSource` (CSV/xlsx/Moodle later), `LLMClient` (Claude/Gemini/OpenAI), check-in channel (sound/QR). New options are added without changing existing code (Open/Closed principle) |
| NFR-11 | Testability | Time-dependent logic (token expiry) uses an injectable clock, so it can be unit-tested |

---

## 6. Key scenarios

### 6.1 Happy case: attendance
1. The lecturer opens the lecture and presses **Start check-in (sound)**.
2. Students tap **Join class**. Each phone hears the sound, the mic closes, and the screen shows "✅ You're checked in".
3. The live counter reaches 40/40, and the lecturer stops the window and continues teaching.

### 6.2 Edge cases
| # | Situation | System behaviour |
|---|---|---|
| E1 | The phone doesn't hear the sound (far seat, weak speaker, noise) | The lecturer switches to QR. If that fails too, the lecturer marks the student manually |
| E2 | The student arrives after the window closed | The student is Absent; the lecturer sets **Late** by hand |
| E3 | A friend sends a photo of the QR or a recording of the sound | Tokens expire in 20–30 s and the QR keeps changing |
| E4 | Someone already took my name | Registration is refused with a message; the lecturer presses **reset phone** |
| E5 | A student picks the wrong name | They pick the right name; the wrong one is released |
| E6 | A phone tries to check in two students | Refused for the second name in the same lecture (FR-4.9) |
| E7 | The student denies microphone permission or the phone has no mic | QR check-in |
| E8 | A student studies from home on Zoom | Absent, but can still answer polls and post in the forum (FR-4.12) |
| E9 | The lecturer closes the lecture by mistake | Reopen (FR-3.3) |
| E10 | Invalid AI key or no internet | Clear message and offline fallback (FR-7.4) |
| E11 | Inappropriate anonymous post | The lecturer deletes it (FR-6.4) |
| E12 | The roster has duplicate names | Import is refused with a message telling the lecturer to tell the names apart |
| E13 | A student in class relays the sound (or the QR) **live** to a friend at home, e.g. over a WhatsApp call, within the 20 s window | **Accepted risk** (D-20): it needs a live accomplice in every lecture. Recordings and photos sent later are already rejected. The lecturer compares the counter with the room |

---

## 7. Decision log
| # | Date | Decision | Rationale |
|---|---|---|---|
| D-1 | 2026-11-08 | Attendance by **sound** (ggwave), with **QR** as an equal alternative | Unlike a static QR, sound cannot be shared over WhatsApp. Composing an existing library is preferred (CON-5) |
| D-2 | 2026-11-16 | **Audible sound by default**, ultrasound as an option | Real-phone tests: ultrasound reached only a very short range, audible went further. No free protocol above 20 kHz exists, and ggwave's ultrasound is still audible to many young people. The lecture pauses during check-in anyway (AS-2), so audible sound does not disturb |
| D-3 | 2026-11-13 | **Names only**, one name ↔ one phone, lecturer reset | The lecturer removed ID numbers from the roster (assignment Q&A). Known weakness: a student could claim a friend's name first. This is detected when the friend tries, and still requires being in the room |
| D-4 | 2026-11-16 | **No photo head count** for now (Won't) | The assignment gives it only as an example ("e.g."). Our methods identify *who* is present, while a photo tells only *how many*. Photos of students are also personal data (CON-1) |
| D-5 | 2026-11-16 | **No pulses, no check-out sound, no continuous listening** | Browsers cannot listen in the background. An always-open mic hurts privacy, and the lecturer warned against phones during class. The check-in window is a single moment chosen by the lecturer |
| D-6 | 2026-11-16 | **Late** is set manually by the lecturer | Simple and fair. The lecturer knows the context (e.g. a bus delay) |
| D-7 | 2026-11-16 | Attendance and participation are separate (FR-4.12) | Late or remote students should still be able to learn and ask questions |
| D-8 | 2026-11-16 | Anonymous forum posts are **fully anonymous**; the lecturer can delete them | Students are trusted adults (AS-1), and full anonymity encourages questions |
| D-9 | 2026-11-16 | Feature 4 = **teaching feedback for the lecturer**. A student summary is only Could | The lecturer described this tool in class as helping lecturers improve their teaching |
| D-10 | 2026-11-16 | Recording **upload only**, no Zoom URL | Zoom recordings require login, and the assignment says no Zoom integration is needed (CON-1) |
| D-11 | 2026-11-16 | AI provider is selectable: Claude, Gemini or OpenAI, behind an `LLMClient` interface | Different lecturers use different providers (Strategy pattern) |
| D-12 | 2026-11-16 | A single lecturer with a PIN | Enough for the demo; multiple accounts are Won't. **Replaced by D-29** |
| D-13 | 2026-11-13 | Live updates by short polling every 2–3 s instead of WebSockets | Simpler and works through the HTTPS tunnel |
| D-14 | 2026-11-16 | The check-in window has **no automatic stop**; the lecturer ends it | The lecturer knows when everyone is seated; KISS |
| D-15 | 2026-11-16 | 2–3 well-known models per provider, from cheap/fast (free tier where available) to the strongest, plus a custom-ID field | Lecturers differ in budget; model names change often, so the list must be easy to update |
| D-17 | 2026-11-17 | The teaching-feedback prompt was written by the team (FR-7.6): question statistics, examples / clarity / mistakes, 3 keep + 3 improve, commitments as tasks, brief, and "say so rather than invent" | Focuses on what a lecturer can act on next week. Forbidding guesses keeps the AI honest on poor transcripts, e.g. when speakers are not labelled |
| D-18 | 2026-11-17 | Teaching feedback is always in Hebrew; the prompt gives Hebrew section headings. Every AI report names its model (FR-7.6a) | First real test (Gemini 3.5 Flash-Lite, real lecture transcript) answered in English although asked for "the language of the transcript". Small models copy the language of the headings. The team will use the model it has, so the prompt must compensate. Naming the model makes results comparable in the Tools Report |
| D-19 | 2026-11-23 | Homework review from GitHub links (FR-7.15) moved from Should to Won't (now) | Two days before the deadline, the documents had priority. Review from uploaded files already demonstrates feature 5 |
| D-20 | 2026-11-23 | A live relay of the check-in code (E13) is an accepted risk | Codes already stop *replay* (recordings, photos). Stopping a live *relay* would need location checks that the web cannot do reliably. The effort for a cheater is high, and the lecturer can compare counts |
| D-21 | 2026-11-23 | QR codes use a saved **public address** instead of the page's own address (FR-4.6a) | On one network the laptop could not open the tunnel address, so it ran on `localhost`, and QR codes for `localhost` cannot work on phones. With a saved address, the QR works even where the laptop is blocked, which reduces demo risk R-2 |
| D-22 | 2026-11-23 | Students get their own AI review with a **qualitative** comparison to up to **5** recent submissions. There is **no number** for students (no "% similar") | This is the team's vision, like the teaching feedback: the AI sees the assignment and other work, and explains in words. 5 peers is enough to compare and keeps the request small. The prompt forbids revealing others' work, which would otherwise let a student copy through the review |
| D-23 | 2026-11-23 | An **optional deadline**. Late submissions are accepted and flagged, not blocked. Resubmitting replaces the work and shows the latest date; versions are future work | KISS. The lecturer decides what "late" means for grading |
| D-25 | 2026-12-29 | **One database connection per thread**, and waitress instead of Flask's development server | The load test showed that threads sharing one SQLite connection got each other's results: 25 of 40 simulated students were marked present. SQLite stays: 200 phones work without a database server (KISS) |
| D-26 | 2026-12-29 | **Automatic schema upgrades**, with a backup, in one transaction | An old file broke opening a lecture on a teammate's laptop. ID numbers found in a first-version file are replaced by name keys (D-3) |
| D-27 | 2026-12-29 | **PIN guessing is limited** (5 wrong PINs, then a minute's wait for everyone); since D-29 the same limit applies to each account's password | A public address can be found by anyone. The limit is shared because addresses can be faked; a student could therefore delay a login, but not log out a lecturer who is already in |
| D-28 | 2026-12-29 | Recordings are transcribed by the chosen provider (Gemini, OpenAI) **in a background job**, and deleted right after | Takes minutes, longer than a web request may last. Class recordings are personal data, so they are kept only as long as needed |
| D-29 | 2026-12-29 | **Lecturer accounts, and ownership checked in one place.** Every course belongs to a lecturer; one check before every lecturer address finds the owner of the course, lecture, poll... in it. Students are separate per lecturer, even with the same name | A product serves more than one lecturer. Checking in each function is easy to forget once. Sharing students by name would let anyone add a real student's name to a new course, free it, and enter as that student. The old list of names was also open to anyone who had the address |
| D-30 | 2026-12-29 | **No emails are sent.** The email is only a sign-in name, and whoever runs the server resets a forgotten password (`tools/reset_password.py`) | Sending mail needs another service. The price: addresses are not verified, and there is no self-service reset |
| D-31 | 2026-12-29 | **The app finds the names in the lecturer's own file by rules, and shows them before saving.** No AI | A lecturer should not have to prepare a file. Rules are free, work offline and send no student data anywhere. A guess can be wrong, so a person confirms. Until now an ID column was used as the student's key; it is now ignored, as D-3 promised |
| D-32 | 2026-12-30 | **Students identify by ID number** (replaces D-3). A list without ID numbers still works by name | Two students can share a name, and a public list of names let anyone pick someone else. Now the class code shows no names, and only the student is likely to know the number. It is not a password: a friend who knows it can still register first, and the lecturer then resets the phone. The demo lists use made-up numbers with a wrong check digit, so they can't belong to a real person |
| D-33 | 2026-12-30 | **Materials and AI feedback are separate tabs** | Materials are for the class and AI reports are for the lecturer. Reports are now listed in the AI tab |
| D-34 | 2026-12-30 | **Submitting a GitHub link never depends on reading it.** The code is read as a stream, with a limit on time (25 s), not on size, and the AI gets up to 140,000 characters of code plus the names of the files that did not fit | A large project must not block a submission or fill the free server's memory. Only GitHub's own addresses are opened, so a link can't make the server read private pages |
| D-35 | 2026-12-30 | **What the program knows, it writes itself** (partial review, nobody to compare with) instead of asking the AI to say so | An AI may forget or invent. The AI is also told to write only about text it was given, but that is an instruction and not a guarantee |
| D-36 | 2026-12-30 | **Comparing only on request** (it used to be part of every review) | The first students to submit had nobody to be compared with, and not everyone wants a comparison. The review is now only about the work itself |
| D-37 | 2026-12-30 | **The assignment file is kept and shown as it is** (before, only its text was kept) | Extracted text lost tables, pictures, formulas and the layout |
| D-38 | 2026-12-30 | **Submitted files and materials are kept as they are too.** The lecturer opens the student's file. When the server is full, a submission is still accepted, but only its text is kept | The lecturer saw only a file name. A full disk must never make a student miss a deadline |
| D-39 | 2026-12-30 | **The program checks that feedback is in Hebrew.** An answer that is mostly English is sent back once to be translated | Asking was not enough: with homework in English, a comparison came back in English |
| D-40 | 2026-12-31 | **On a host that answers one request at a time, AI feedback waits while a check-in is running.** The work is saved at once, and the page asks for the feedback again by itself. A check-in counts as running only while the laptop sends codes, so a forgotten one blocks nothing | In a simulation, a check-in waited 7.5 s for an AI answer of 8 s. A sound code lives 20 s, so a longer answer would make students miss the check-in. An AI answer that started *before* the check-in still holds it up |
| D-41 | 2026-12-31 | **Guessing ID numbers is limited:** 40 wrong numbers in one class, then a minute's wait. Correct numbers don't count | On a public address anyone who has the class code could try numbers without end. Counting only mistakes lets a full hall join at the same moment |
| D-42 | 2026-12-31 | **Materials belong to the course and not to a lecture.** AI reports stay with their lecture. In the upgrade (version 9), files move to the course of their lecture, and files of a draft lecture stay hidden | A student who studies for an exam looks for "Lecture 12" and does not remember in which lecture it was uploaded. A syllabus belongs to no lecture. Moodle, which students already know, works this way |
| D-43 | 2027-01-01 | **A lecture can be deleted** with its attendance, polls, forum and AI reports. If it holds anything, the lecturer types its name first. A summary for students stays in the course materials | A lecture made by mistake stayed in the list and in the Excel file forever. Deleting attendance can't be undone, so one click is not enough |
| D-24 | 2026-11-23 | The lecturer's batch review tool (upload all files at once, similarity table) was **removed** | The assignments flow (§4.7.4) covers feature 5 for both students and lecturers: every submission and its review is kept, and the lecturer sees them all. Two tools for the same job confused users. A numeric similarity table was not wanted (D-22) |
| D-16 | 2026-11-17 | Students can **get ready before** the lecturer starts the sound (FR-4.4a), with a 2-minute limit | Real-phone test: the *Check in* button appeared only after the sound had started, so the first broadcast was missed and the flow felt clumsy. Listening early fixes this, and the time limit keeps the privacy promise (NFR-4) |

---

## 8. MoSCoW summary
| Priority | Requirements |
|---|---|
| **Must** | FR-1.1–1.3 · FR-2.1–2.3 · FR-3.1–3.4 · FR-4.1–4.12 · FR-5.1–5.3, 5.5, 5.7, 5.8 · FR-6.1–6.4 · FR-7.1, 7.1a, 7.2–7.6, 7.16–7.21 |
| **Should** | FR-1.4, 1.5 · FR-3.5 · FR-5.4, 5.6 · FR-6.5 · FR-7.7, 7.12 |
| **Could** | FR-7.1b, 7.8, 7.9, 7.10 |
| **Won't (now)** | FR-4.13 photo count · FR-4.14 pulses / check-out / continuous listening · FR-7.11 Zoom URL · Moodle integration · FR-7.22 submission versions |

**If time runs short,** these Must items move down to Should first, in this order: FR-7.1 with three providers (keep one), then FR-6.5 and FR-6.3 forum replies.

---

## 9. Open issues
- ~~**OI-1** Automatic stop of the check-in window?~~ **Resolved (D-14):** no automatic stop; the lecturer ends check-in.
- ~~**OI-2** Test the sound in the real lecture hall.~~ **Done 2026-11-23:** audible sound was received at the back of the auditorium (iPhone 17 Pro Max, empty and quiet hall); ultrasound was not. This confirms D-2. Still to watch: a full, noisy class.
- ~~**OI-3** Which models to list per provider?~~ **Resolved (D-15)**, see FR-7.1a. The teaching-feedback prompt is resolved too (D-17).
