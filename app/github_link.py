"""Homework given as a GitHub link: a public repository, a folder or one file (SRS FR-7.25).

The code is downloaded once, when the student submits, so later changes on GitHub don't change the submission.
Only GitHub's own addresses are ever opened; otherwise a link could make the server read a private address.
"""
import io
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlparse

from .textfiles import MAX_FILE_BYTES, extract_text

HOSTS = {"github.com", "codeload.github.com", "raw.githubusercontent.com"}
TIMEOUT_S = 15
CODE = (".md", ".txt", ".py", ".java", ".js", ".jsx", ".ts", ".tsx", ".c", ".h", ".cpp", ".hpp", ".cs", ".html", ".css",
        ".sql", ".kt", ".go", ".rb", ".php", ".rs", ".swift", ".sh")
NOT_THEIR_WORK = {"node_modules", "venv", "env", "dist", "build", "target", "vendor", "__pycache__"}
MAX_ONE_FILE, MAX_TEXT = 100_000, 55_000  # a little less than the submission limit in homework.py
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


def download(address: str) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": "teaching-tool"})
    try:
        with urllib.request.build_opener(_OnlyGitHub).open(request, timeout=TIMEOUT_S) as r:
            data = r.read(MAX_FILE_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("GitHub can't show this link. Check it, and make sure the project is public") from None
        raise ValueError(f"GitHub did not answer (error {e.code}). Try again, or upload a file") from None
    except OSError:
        raise ValueError("GitHub can't be reached right now. Try again, or upload a file") from None
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("This project is larger than 10 MB. Link to one file, or upload your files")
    return data


def _code_in(archive: bytes, folder: str) -> str:
    """The project's own code as one text, README first. Libraries, hidden folders and data are left out."""
    found = []
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for info in z.infolist():
                path = PurePosixPath(*PurePosixPath(info.filename).parts[1:])  # GitHub puts everything in one folder
                inside = not folder or path.is_relative_to(folder)
                if (info.is_dir() or not inside or path.suffix.lower() not in CODE or info.file_size > MAX_ONE_FILE
                        or any(p in NOT_THEIR_WORK or p.startswith(".") for p in path.parts)):
                    continue
                found.append((not path.name.lower().startswith("readme"), str(path), info))
            found.sort(key=lambda f: f[:2])
            text, left_out = "", 0
            for _, path, info in found:
                part = f"=== {path} ===\n{z.read(info).decode('utf-8-sig', errors='replace').strip()}\n\n"
                if len(text) + len(part) > MAX_TEXT:
                    left_out += 1
                    continue
                text += part
    except zipfile.BadZipFile:
        raise ValueError("GitHub's answer can't be read. Try again, or upload a file") from None
    if not text:
        raise ValueError("No code was found there. Check the link, or upload a file")
    return text + (f"({left_out} more files were too long to include)" if left_out else "")


def read_link(link: str, fetch=download) -> tuple[str, str]:
    """Returns (the clean link, the work as text)."""
    project, kind, branch, path = parse_link(link)
    where = f"https://github.com/{project}"
    if kind == "blob":
        if not path:
            raise ValueError(f"Link to the project itself, a folder or a file. {HOW}")
        text = extract_text(path, fetch(f"{where}/raw/{quote(branch)}/{quote(path)}"))
    else:
        text = _code_in(fetch(f"{where}/archive/{quote(branch)}.zip"), path)
    if kind == "tree" and branch == "HEAD":
        return where, text
    return f"{where}/{kind}/{quote(branch)}" + (f"/{quote(path)}" if path else ""), text
