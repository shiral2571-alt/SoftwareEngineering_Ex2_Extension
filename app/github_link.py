"""Homework given as a GitHub link: a public repository, a folder or one file (SRS FR-7.25).

The link itself is always saved (homework.py). Here its code is read for the AI review; if that fails, the work still counts.
A project is read as a stream, file by file, and only its code is kept. So pictures, slides and videos in it don't
matter, and a large project doesn't fill the server's memory. The limit is time, not size.
Only GitHub's own addresses are ever opened; otherwise a link could make the server read a private address.
"""
import gzip
import re
import tarfile
import time
import urllib.error
import urllib.request
import zlib
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlparse

from .homework import partial
from .textfiles import MAX_FILE_BYTES, extract_text

HOSTS = {"github.com", "codeload.github.com", "raw.githubusercontent.com"}
TIMEOUT_S = 15
CODE = (".md", ".txt", ".py", ".java", ".js", ".jsx", ".ts", ".tsx", ".c", ".h", ".cpp", ".hpp", ".cs", ".html", ".css",
        ".sql", ".kt", ".go", ".rb", ".php", ".rs", ".swift", ".sh")
DOCUMENTS = (".docx", ".doc", ".pdf", ".ipynb", ".pptx", ".xlsx")  # may be part of the work, but are not read here
NOT_THEIR_WORK = {"node_modules", "venv", "env", "dist", "build", "target", "vendor", "__pycache__"}
MAX_ONE_FILE, MAX_TEXT = 100_000, 140_000  # with the names below, a little less than the submission limit in homework.py
MAX_NAMES = 2_500      # names of files that were not read
MAX_KEPT = 5_000_000   # code held in memory while the project is read
MAX_SECONDS = 25       # then we use what was read: the free server handles one request at a time
HOW = "Paste a link like https://github.com/name/project"


def parse_link(link: str) -> tuple[str, str, str, str]:
    """Returns (owner/repository, 'tree' or 'blob', branch, path inside it)."""
    link = link.strip()
    url = urlparse(link if "://" in link else "https://" + link)
    parts = [unquote(p) for p in url.path.split("/") if p]
    if url.scheme not in ("http", "https") or url.netloc.lower() not in ("github.com", "www.github.com") or len(parts) < 2:
        raise ValueError(f"This is not a link to a GitHub project. {HOW}")
    owner, repo, kind, rest = parts[0], re.sub(r"\.git$", "", parts[1]), (parts[2:3] or ["tree"])[0], parts[3:]
    if not all(re.fullmatch(r"[\w.-]+", p) for p in (owner, repo)) or ".." in parts or kind not in ("tree", "blob"):
        raise ValueError(f"Link to the project itself, a folder or a file. {HOW}")
    return f"{owner}/{repo}", kind, rest[0] if rest else "HEAD", "/".join(rest[1:])


class _OnlyGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlparse(newurl)
        if target.scheme != "https" or target.hostname not in HOSTS:
            raise ValueError("GitHub sent this link to a different site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_address(address: str):
    """Opens a GitHub address and returns the answer, to be read as a stream."""
    request = urllib.request.Request(address, headers={"User-Agent": "teaching-tool"})
    try:
        return urllib.request.build_opener(_OnlyGitHub).open(request, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("GitHub can't show this link. Check it, and make sure the project is public") from None
        raise ValueError(f"GitHub did not answer (error {e.code}). Press “Review again” in a minute") from None
    except OSError:
        raise ValueError("GitHub can't be reached right now. Press “Review again” in a minute") from None


def _code_in(stream, folder: str, clock=time.monotonic) -> str:
    """The project's own code as one text: README first, then code, then other documents. What was not read is counted
    and written down, so that the review can say it is partial."""
    found, not_read, other, kept, stopped, end = [], [], [], 0, False, clock() + MAX_SECONDS
    try:
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for info in tar:
                if clock() > end or kept > MAX_KEPT:
                    stopped = True
                    break
                path = PurePosixPath(*PurePosixPath(info.name).parts[1:])  # GitHub puts everything in one folder
                kind = path.suffix.lower()
                if (not info.isfile() or (folder and not path.is_relative_to(folder))
                        or any(p in NOT_THEIR_WORK or p.startswith(".") for p in path.parts)):
                    continue
                if kind in DOCUMENTS or (kind in CODE and info.size > MAX_ONE_FILE):
                    not_read.append(str(path))
                elif kind not in CODE:
                    other.append(str(path))
                else:
                    code = tar.extractfile(info).read().decode("utf-8-sig", errors="replace").strip()
                    kept += len(code)
                    found.append((not path.name.lower().startswith("readme"), kind in (".md", ".txt"), str(path), code))
    except (tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError, OSError):
        if not found:
            raise ValueError("The project could not be read from GitHub. Press “Review again” in a minute") from None
        stopped = True  # the connection broke in the middle: use the files that did arrive
    if not found:
        raise ValueError("This project is too big to read in time. Link to the folder or file with your work, or upload it"
                         if stopped else "No code was found there. Check the link, or upload a file")
    text, read = "", 0
    for _, _, path, code in sorted(found):
        part = f"=== {path} ===\n{code}\n\n"
        if len(text) + len(part) > MAX_TEXT:
            not_read.append(path)
        else:
            text, read = text + part, read + 1
    names = lambda paths: ", ".join(paths)[:MAX_NAMES] or "none"
    text += (f"=== WHAT WAS NOT READ ===\nWork files not shown above: {names(not_read)}\n"
             f"Other files, such as pictures and data: {names(other)}\nHidden folders (like .github) and libraries were left out."
             + ("\nReading stopped in the middle, so there are more files that are not listed." if stopped else ""))
    if stopped:
        return partial(text, f"ה-AI קרא {read} קבצים, ולא הספיק לעבור על כל הפרויקט.")
    if not_read:
        more = f" ועוד {len(not_read) - 5}" if len(not_read) > 5 else ""
        return partial(text, f"ה-AI קרא {read} מתוך {read + len(not_read)} קבצים בפרויקט. "
                             f"לא נקראו: {', '.join(not_read[:5])}{more}.")
    return text


def read_link(link: str, fetch=open_address) -> str:
    """The linked work as text. Raises ValueError with an explanation for the student."""
    project, kind, branch, path = parse_link(link)
    where = f"https://github.com/{project}"
    if kind == "blob":
        if not path:
            raise ValueError(f"Link to the project itself, a folder or a file. {HOW}")
        with fetch(f"{where}/raw/{quote(branch)}/{quote(path)}") as answer:
            return extract_text(path, answer.read(MAX_FILE_BYTES + 1))
    with fetch(f"{where}/archive/{quote(branch)}.tar.gz") as answer:
        return _code_in(answer, path)
