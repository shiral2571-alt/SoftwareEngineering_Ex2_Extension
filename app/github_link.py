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

from .textfiles import MAX_FILE_BYTES, extract_text

HOSTS = {"github.com", "codeload.github.com", "raw.githubusercontent.com"}
TIMEOUT_S = 15
CODE = (".md", ".txt", ".py", ".java", ".js", ".jsx", ".ts", ".tsx", ".c", ".h", ".cpp", ".hpp", ".cs", ".html", ".css",
        ".sql", ".kt", ".go", ".rb", ".php", ".rs", ".swift", ".sh")
NOT_THEIR_WORK = {"node_modules", "venv", "env", "dist", "build", "target", "vendor", "__pycache__"}
MAX_ONE_FILE, MAX_TEXT = 100_000, 140_000  # with the names below, a little less than the submission limit in homework.py
MAX_NAMES = 5_000      # names of files that did not fit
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
    """The project's own code as one text, README first, then code, then other documents. Libraries, hidden folders and data are left out."""
    found, kept, partial, end = [], 0, False, clock() + MAX_SECONDS
    try:
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for info in tar:
                if clock() > end or kept > MAX_KEPT:
                    partial = True
                    break
                path = PurePosixPath(*PurePosixPath(info.name).parts[1:])  # GitHub puts everything in one folder
                inside = not folder or path.is_relative_to(folder)
                if (not info.isfile() or not inside or path.suffix.lower() not in CODE or info.size > MAX_ONE_FILE
                        or any(p in NOT_THEIR_WORK or p.startswith(".") for p in path.parts)):
                    continue
                code = tar.extractfile(info).read().decode("utf-8-sig", errors="replace").strip()
                kept += len(code)
                found.append((not path.name.lower().startswith("readme"), path.suffix.lower() in (".md", ".txt"), str(path), code))
    except (tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError, OSError):
        if not found:
            raise ValueError("The project could not be read from GitHub. Press “Review again” in a minute") from None
        partial = True  # the connection broke in the middle: use the files that did arrive
    if not found:
        raise ValueError("This project is too big to read in time. Link to the folder or file with your work, or upload it"
                         if partial else "No code was found there. Check the link, or upload a file")
    text, left_out = "", []
    for _, _, path, code in sorted(found):
        part = f"=== {path} ===\n{code}\n\n"
        if len(text) + len(part) > MAX_TEXT:
            left_out.append(path)
        else:
            text += part
    if left_out or partial:  # the AI must not say that something is missing only because it wasn't shown
        text += ("(NOTE: this is a large project and only part of it is shown here. Don't say that something is missing "
                 "from the project only because it is not shown. Files not shown: "
                 + (", ".join(left_out)[:MAX_NAMES] or "unknown") + ")")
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
