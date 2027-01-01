# Running in the cloud

A cloud host gives the tool one fixed `https://` address: no tunnel, and the lecturer's laptop can be off.

**Status:** online since 2026-12-29 at https://soundcheck.pythonanywhere.com (option A). Checked that day:
- The sound check-in works there with a real phone.
- The page opens in about 0.5 s; 40 page loads at once all succeeded, the slowest in 1.4 s.
- `http://` addresses are sent to `https://`.

**Checked on 2026-12-31 and 2027-01-01:** check-in by sound and by QR with real devices, two of them together; the times in the Excel file.

**Not checked yet:** a whole class of real phones on the cloud version.

## Settings (environment variables)
| Name | Meaning |
|---|---|
| `DB_PATH` | Where the database file is kept. It must be on a disk that survives restarts |
| `PUBLIC_URL` | **Set it.** The site's address, e.g. `https://yourname.pythonanywhere.com`; the QR codes of all lecturers point there |
| `SQLITE_JOURNAL` | `DELETE` when the disk is a network disk (PythonAnywhere); leave empty otherwise |
| `MAX_DB_MB` | Stop keeping uploaded files when the database reaches this size (150 on PythonAnywhere); leave empty for no limit |
| `BACKGROUND_JOBS` | `0` when the host doesn't allow threads (PythonAnywhere); leave empty otherwise |

Run **one process** only: login limits and running jobs are kept in memory.

## Option A: PythonAnywhere (free account, SQLite is kept)
1. Create a free *Beginner* account at [pythonanywhere.com](https://www.pythonanywhere.com). Don't enter a credit card. The username becomes the address: `https://username.pythonanywhere.com`.
2. **Web → Add a new web app → Manual configuration → Python 3.13.**
3. **Consoles → Bash**, and paste:
   ```bash
   git clone https://github.com/shiral2571-alt/SoftwareEngineering_Ex2_Extension.git tool && bash tool/tools/setup_cloud.sh
   ```
   It installs the packages, writes the settings and checks that the app starts.
4. **Web:** turn on **Force HTTPS** (phones need it for the microphone) and press **Reload**.

**Update to the newest version:** `git -C tool pull && bash tool/tools/setup_cloud.sh`. Accounts and courses are kept in `~/teaching_tool.db`, outside the code. Run both parts: the script also writes the server's settings. If the database changes, a full copy is kept next to it (`teaching_tool.v….bak`). What to expect on the screen, and how to go back, is in the [review log](REVIEW_LOG.md).

**Anyone who opens the address can create a lecturer account**, and sees only their own courses. The data, including AI keys that lecturers save, is in one file that whoever runs the server can read.

**A lecturer forgot the password:** in the Bash console, run `DB_PATH=~/teaching_tool.db ~/venv/bin/python tool/tools/reset_password.py their@email`, and pass them the new password.

**Limits of the free account:** one request at a time. AI feedback therefore waits while a check-in is running (D-40), but at any other time everyone waits until an AI answer ends, so don't ask for feedback just before a check-in. Transcribe long recordings on the laptop version. The site must be renewed every month (a button in the Web tab), so check it **shortly before the presentation**. There are 512 MB of disk; the installation takes about 90 MB. Outgoing connections are limited to a list of allowed sites, so press **Settings → Test connection** to see whether the AI provider can be reached.

## Option B: any host that runs Docker
```bash
docker build -t teaching-tool .
docker run -p 8000:8000 -e PUBLIC_URL=https://your-address -v teaching-data:/data teaching-tool
```
The host must provide HTTPS and a permanent disk for `/data`. Free plans often have no permanent disk, and then attendance is lost on every restart.

## After deploying
1. Create a lecturer account and a course on a laptop. Open the Join QR on a phone **on mobile data**, register and check in once by sound and once by QR.
2. Check that a restart (Reload) keeps the data.
3. Keep `start_demo.cmd` ready as a backup for the class.
