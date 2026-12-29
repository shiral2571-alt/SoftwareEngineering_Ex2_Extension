# Running in the cloud

A cloud host gives the tool one fixed `https://` address: no tunnel, and the lecturer's laptop can be off.

**Status:** the app and its Docker setup are ready. It has **not been deployed yet**, because that needs a personal account.

## Settings (environment variables)
| Name | Meaning |
|---|---|
| `DB_PATH` | Where the database file is kept. It must be on a disk that survives restarts |
| `PUBLIC_URL` | **Set it.** The site's address, e.g. `https://yourname.pythonanywhere.com`; the QR codes of all lecturers point there |
| `SQLITE_JOURNAL` | `DELETE` when the disk is a network disk (PythonAnywhere); leave empty otherwise |
| `BACKGROUND_JOBS` | `0` when the host doesn't allow threads (PythonAnywhere); leave empty otherwise |

Run **one process** only: login limits and running jobs are kept in memory.

## Option A: PythonAnywhere (free account, SQLite is kept)
1. Create a free account. Don't enter a credit card.
2. Open a **Bash console**:
   ```bash
   git clone https://github.com/shiral2571-alt/SoftwareEngineering_Ex2_Extension.git tool
   python3 -m venv ~/venv
   ~/venv/bin/pip install --no-cache-dir -r tool/requirements-cloud.txt
   ```
3. **Web → Add a new web app → Manual configuration**, with the same Python version as the console's `python3`. Set *Virtualenv* to `/home/yourname/venv` and *Source code* to `/home/yourname/tool`.
4. Replace the content of the **WSGI configuration file** (it is not in the repository):
   ```python
   import os, sys
   os.environ["PUBLIC_URL"] = "https://yourname.pythonanywhere.com"
   os.environ["SQLITE_JOURNAL"] = "DELETE"
   os.environ["BACKGROUND_JOBS"] = "0"
   sys.path.insert(0, "/home/yourname/tool")
   from wsgi import application
   ```
5. Turn on **Force HTTPS** (phones need it for the microphone) and press **Reload**.

**Anyone who opens the address can create a lecturer account**, and sees only their own courses. The data, including AI keys that lecturers save, is in one file that whoever runs the server can read.

**A lecturer forgot the password:** in the Bash console, run `~/venv/bin/python tool/tools/reset_password.py their@email`, and pass them the new password.

**Limits of the free account:** one request at a time, so don't run AI feedback during a check-in: everyone waits until it ends. Transcribe long recordings on the laptop version. The site must be renewed every month. Outgoing connections are limited to a list of allowed sites, so press **Settings → Test connection** to see whether the AI provider can be reached.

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
