"""Long tasks that run after the request has ended, e.g. transcribing a recording (D-28).

The page gets a job number at once and asks for its state every few seconds. Jobs live in memory: if the
server restarts, an unfinished job is lost and the lecturer uploads the recording again.
Some hosts (e.g. PythonAnywhere) don't allow background threads: with BACKGROUND_JOBS=0 the task runs inside
the request instead, which is fine for short recordings.
"""
import os
import secrets
import threading


class JobRunner:
    KEEP = 50  # finished jobs to remember

    def __init__(self, background: bool | None = None):
        self.background = os.environ.get("BACKGROUND_JOBS", "1") != "0" if background is None else background
        self._jobs: dict[str, dict] = {}
        self._owners: dict[str, int | None] = {}
        self._lock = threading.Lock()

    def start(self, task, owner: int | None = None) -> str:
        """`task(progress)` does the work and returns the result; `progress(text)` tells the user what is happening."""
        job_id = secrets.token_urlsafe(12)
        with self._lock:
            finished = [k for k, j in self._jobs.items() if j["state"] != "running"]
            for k in finished[:max(0, len(self._jobs) - self.KEEP + 1)]:
                del self._jobs[k], self._owners[k]
            self._jobs[job_id] = {"state": "running", "step": "Starting…"}
            self._owners[job_id] = owner
        if self.background:
            threading.Thread(target=self._run, args=(job_id, task), daemon=True).start()
        else:
            self._run(job_id, task)
        return job_id

    def _run(self, job_id: str, task) -> None:
        def update(**fields):
            with self._lock:
                self._jobs[job_id] = {**self._jobs[job_id], **fields}
        try:
            update(result=task(lambda text: update(step=text)), state="done")
        except Exception as e:  # shown to the lecturer; a failed job must never look like it is still running
            update(state="failed", error=str(e) or e.__class__.__name__)

    def owner_of(self, job_id: str) -> int | None:
        with self._lock:
            return self._owners.get(job_id)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None
