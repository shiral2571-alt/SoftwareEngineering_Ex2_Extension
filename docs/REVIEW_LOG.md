# Review log: branch `polish-before-presentation`

For Shira, and for the Claude that works with her. It lists every problem we found while going over the tool before the presentation, and what was changed. New items are added at the end of the list.

- **Started from:** `main` at `8e94d5a` (2026-12-30).
- **Goal:** make the existing features excellent. No new features.
- **Not touched:** `main`, the live site and its database. The database goes from version 8 to **9** (item 13). The app does it by itself at the first start and keeps a full copy next to the file (`teaching_tool.v8-….bak`).

## What to do: from this branch to the live site
Do it when no lecture is running, and before Saturday evening, so there is time to fix things before the presentation on Sunday, 2027-01-03.

**1. On Shira's computer: merge.** `main` has not moved since this branch started (checked 2026-12-31), so there should be no conflicts. If you have changes that are not on GitHub yet, commit them first and read "Notes for Claude" below, mainly about the database version.
```bash
git checkout main
git pull
git merge origin/polish-before-presentation
python -m pytest -q
git push
```
The tests should end with `184 passed` (more, if you added tests). Push only if they pass.

**2. On the server: update.** PythonAnywhere → Consoles → Bash:
```bash
git -C ~/tool pull && bash ~/tool/tools/setup_cloud.sh
```
- Both parts are needed. The script also sets the clock, and without it the Excel times stay 2 hours early (item 5).
- During step 3/3 one new line should appear: `Upgrading ... from schema 8 to 9; the original is kept as ...teaching_tool.v8-<date>.bak`. **Write down that file name**: it is the backup of all the data.
- It should end with `Done. Your address: ...`. Then press **Reload** in the Web tab.
- If it stops with an error, don't delete anything. Give the full text to Claude.

**3. On the live site: check.** Refresh pages that were already open.
- Materials: the files that were in the lectures are now in the course's list. Files from a draft lecture are hidden until you press "Only you".
- A new Excel file shows the right time, also for Raz's check-in from 2026-12-31.
- A check-in by sound and one by QR, with two or three phones together.
- One AI feedback with a real key, if it will be shown in the presentation.

**4. Only if something went wrong: go back.** Everything saved after the update is lost. In the same Bash console, with the file name from step 2:
```bash
git -C ~/tool checkout 8e94d5a
cp ~/teaching_tool.v8-<date>.bak ~/teaching_tool.db
bash ~/tool/tools/setup_cloud.sh
```
Then press **Reload**. The old version can't open the new database, so the `cp` line is required. To return to the new version later: `git -C ~/tool checkout main`, and then step 2 again.

Steps 2 and 4 were rehearsed on 2026-12-31 on a copy of the project in a temporary folder on Raz's computer, not on PythonAnywhere: install `main`, update, go back, update again. The data was kept each time.

## What was changed
Items 1–11 are in commit `8a954a6`, item 12 in `72c385f`, item 13 in `d2d66cc`, item 14 in `6c98ff6`.

### Bugs
| # | The problem | What was changed | Where |
|---|---|---|---|
| 1 | **The Excel download failed (error 500)** if a lecture's title had one of `: ? * [ ] \`, e.g. "Lecture 2: UML". Excel does not allow them in a sheet's name. An invisible control character in a post would break it too | These characters become `-` in the sheet's name; the full title stays in the Overview. Control characters are removed | `app/export.py` |
| 2 | **Setting Present / Late / Absent by hand:** the table was rebuilt every 2.5 s, which closed the menu while the lecturer was choosing | The table is rebuilt only when its data changed, and an open menu holds it still for up to 10 s. If saving fails, a message is shown. Polls, forum and materials are also redrawn only on change (`changed()`) | `lecturer.html`, `sound.js` |
| 3 | **Open question in a poll:** every 3 s the text field lost its focus, so a phone's keyboard would close in the middle of an answer | The questions are not rebuilt while the student writes. If an answer was not accepted (e.g. the poll was closed), the student is told | `student.html` |
| 4 | **AI feedback froze the whole site.** The free host answers one request at a time: in a simulation a check-in waited 7.5 s for an AI answer of 8 s. A sound code lives 20 s, so a longer answer would make students miss the check-in | On a host without threads (`BACKGROUND_JOBS=0`), AI waits while a check-in is running. Homework is saved at once, and the page asks for the feedback again every 15 s. Lecturer AI buttons answer "A check-in is running". A check-in that somebody forgot to end blocks nothing (D-40) | `Services.ai_must_wait`, `AttendanceService.is_live`, both route files, `student.html` |
| 5 | **Times in the Excel file:** nothing set the time zone, so on a server that runs in UTC they are 2–3 hours early. Found in the code, and then **seen on the live site**: 2 hours early (Raz, 2026-12-31) | The setup script sets `Asia/Jerusalem`. The saved times are correct and only the file showed them wrong, so older check-ins are also right in a file downloaded after the update | `tools/setup_cloud.sh` |
| 6 | **ID numbers could be guessed without a limit** by anyone with the class code (100 tries in a row passed) | After 40 wrong numbers in one class, a minute's wait. Correct numbers don't count, so a full hall can join at once. During that minute new students of the class wait too (D-41) | `app/login.py`, `app/routes_student.py` |

### Improvements to existing features
| # | The problem | What was changed | Where |
|---|---|---|---|
| 7 | During a sound check-in the projector showed only one small line of text | A big screen with a live counter and one clear instruction, for sound and QR. "Hide" or Esc closes it, and "Show on the big screen" brings it back. Before, a hidden QR came back by itself after 15 s | `lecturer.html`, `app.css` |
| 8 | In a class of 100 it was hard to find who is missing | Buttons above the table: All / Present / Late / Absent, with numbers | `lecturer.html` |
| 9 | Assignments did not show how many submitted, or who did not | "3 of 100 submitted", and a list of who has not submitted yet | `lecturer.html`, `app/routes_lecturer.py` (`missing`) |
| 10 | Student page: "Not checked in" in a lecture that is already closed; the tabs broke into two lines; the title was "Class App"; if feedback was cut off there was no button to ask for it; a lost connection left the submit button disabled | "Absent" in closed lectures; tabs in one line; the product's name; a "Get feedback" button; the button is enabled again and a message is shown | `student.html`, `app.css` |
| 11 | "Forgot your password? Ask whoever runs this server" sounded like a demo; `PROJECT.md` said the site is not deployed | New wording (there is still no self-service reset); documents updated | `lecturer.html`, `docs/` |
| 12 | A student who pressed "Join another class" had **no way back**, and the next screen ("Who are you?") had the same problem | A "‹ Back" button on both: to my lectures, or to the home page if this phone is in no class yet | `student.html` |
| 13 | **Materials were inside each lecture**, so a student had to open every lecture to find a file, and a syllabus had no place. Files were uploaded one at a time | A **Materials** tab for the whole course, next to Lectures and Assignments; on the student's home screen, a list like in Moodle. Several files at once or by dragging; sorted by name, "Lecture 9" before "Lecture 10"; rename, hide and delete. The Materials tab inside a lecture is gone. AI reports stay in the lecture's AI tab, and a summary for students goes to the course's Materials (D-42) | `app/migrations.py` (`_from_8`), `MaterialService`, both route files, both pages, `sound.js` (`materialMain`) |
| 14 | **Renaming did nothing in some browsers** (found in the browser inside the Claude app): they block the built-in `prompt()` window. It affected renaming a material or a lecture, and deleting a course | A small window of our own, `askText`. For deleting a course, the button works only after the exact name is typed | `sound.js` (`askText`), `lecturer.html`, `app.css` |

## How it was tested
- All 184 automated tests pass; 16 are new: 12 in `tests/test_reliability.py` (items 1, 4, 6 and 9) and 4 for item 13. GitHub's tests passed for `8a954a6`.
- A simulated class of 40 phones: all marked present, no failed requests.
- In a browser, on a local copy with 100 made-up students, as a lecturer and as a student. The page behaviour (items 2, 3, 7, 8, 10, 12, 14, and the screens of 13) has no automated tests.
- On the live site, still on the `main` version, Raz checked in with one real phone, once by sound and once by QR: both worked, and the time on the page was right (2026-12-31). The page shows times by the clock of whoever looks at it, so it does not show the problem in the Excel file (item 5). The time zone setting was tested on Linux with a UTC clock: right in winter and in summer.
- **After the update (2027-01-01), on the live site, by Raz:** the times in the Excel file are right; the files of the lectures are in the course's Materials; a phone and an iPad checked in together (2 of 100 marked). Before the update, on 2026-12-30, homework feedback with a real AI key worked with GitHub links; items 4 and 10 changed that flow since, so it is worth one more try.
- **Not tested:** more than two real devices together, homework feedback on the new version with a real AI key, and transcribing a recording with a real provider.

## Known limits that stay
- On the free host, an AI answer still holds up everyone when **no** check-in is running, and also when it started just before one. Don't ask for feedback right before a check-in.
- All uploaded files share 150 MB on the free host (`MAX_DB_MB`). That is enough for slides, not for videos.
- Resetting a password is still done by whoever runs the server (`tools/reset_password.py`).

## Notes for Claude
- Most of the changes are in `app/templates/lecturer.html` and `app/templates/student.html`. If `main` changed there too, read items 2, 3 and 7 before resolving a conflict.
- Both pages refresh every few seconds. A new list should start with `if (!changed(name, data)) return;`, so a refresh doesn't disturb whoever is using it.
- Don't use `prompt()`; use `askText()` from `sound.js`.
- **Don't make another database version 9.** If you have a schema change that is not pushed yet, it must become version 10, as a new step after `_from_8`.
- Addresses that changed: `/api/l/lectures/<id>/materials` → `/api/l/courses/<id>/materials`, and for students `/api/my/materials`. The lecture's answer has `reports` instead of `materials`.
- The decisions are D-40 to D-42 in the [SRS](SRS.md).
