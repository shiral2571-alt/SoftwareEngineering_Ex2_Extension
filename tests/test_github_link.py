"""Homework as a GitHub link. Nothing here opens the network."""
import io
import os
import tarfile
import urllib.request

import pytest

from app import create_app, routes_student
from app.github_link import MAX_SECONDS, _code_in, _OnlyGitHub, parse_link, read_link
from app.homework import PARTIAL, SUBMISSION_CHARS
from app.llm import LLMClient
from helpers import course_of, phone, sign_up


def project(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, content in files.items():
            data = content if isinstance(content, bytes) else content.encode()
            info = tarfile.TarInfo(f"project-main/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return io.BytesIO(buf.getvalue())


@pytest.mark.parametrize("link, parts", [
    ("https://github.com/noa/hw", ("noa/hw", "tree", "HEAD", "")),
    (" github.com/noa/hw.git ", ("noa/hw", "tree", "HEAD", "")),
    ("https://www.github.com/noa/hw/tree/main/src/a?x=1#L2", ("noa/hw", "tree", "main", "src/a")),
    ("https://github.com/noa/hw/blob/main/my%20queue.py", ("noa/hw", "blob", "main", "my queue.py"))])
def test_links_that_work(link, parts):
    assert parse_link(link) == parts


@pytest.mark.parametrize("link", [
    "https://evil.example/noa/hw", "https://github.com.evil.example/noa/hw", "https://github.com@evil.example/noa/hw",
    "http://127.0.0.1/noa/hw", "file:///etc/passwd", "https://github.com/noa", "https://github.com/noa/hw/pull/3",
    "https://github.com/noa/hw/blob/main/../../x.py", "https://github.com:8080/noa/hw", "", "hello"])
def test_other_links_are_refused_before_anything_is_opened(link):
    with pytest.raises(ValueError):
        read_link(link, fetch=lambda address: pytest.fail(f"opened {address}"))


def test_redirects_stay_on_github():
    ask = lambda url: _OnlyGitHub().redirect_request(urllib.request.Request("https://github.com/a/b"), None, 302, "", {}, url)
    assert ask("https://codeload.github.com/a/b/zip/HEAD")
    for url in ("http://codeload.github.com/a", "https://evil.example/", "http://169.254.169.254/"):
        with pytest.raises(ValueError):
            ask(url)


def test_only_the_students_own_code_is_read():
    files = {"src/queue.py": "class Queue: pass", "README.md": "# My homework", "node_modules/lib/x.js": "lib",
             ".github/a.md": "hidden", "photo.png": "png", "src/huge.py": "x" * 200_000, "tests/t.py": "test"}
    opened = []
    fetch = lambda address: opened.append(address) or project(files)
    text = read_link("github.com/noa/hw", fetch)
    assert opened == ["https://github.com/noa/hw/archive/HEAD.tar.gz"]
    assert text.split("\n")[1] == "=== README.md ===" and "class Queue" in text and "=== tests/t.py ===" in text
    assert not any(word in text for word in ("node_modules", ".github/", "= photo", "xxx"))
    assert "pictures and data: photo.png" in text and "not shown above: src/huge.py" in text
    assert "README" not in read_link("https://github.com/noa/hw/tree/main/src", fetch)
    with pytest.raises(ValueError, match="No code"):
        read_link("https://github.com/noa/hw/tree/main/nothing", fetch)
    long = {f"f{i}.py": "y" * 40_000 for i in range(6)}
    text = read_link("github.com/noa/hw", lambda a: project(long))
    assert "not shown above: f3.py, f4.py, f5.py\n" in text and "3 מתוך 6 קבצים" in text.split("\n")[0] and len(text) < SUBMISSION_CHARS


def test_a_large_project_is_fine():
    """12 MB of video is skipped, and the code after it is still found."""
    big = project({"a-video.mp4": os.urandom(12_000_000), "z.py": "class Queue: pass"})
    assert len(big.getvalue()) > 10 * 1024 * 1024
    assert "class Queue" in _code_in(big, "")


def test_a_project_that_was_read_in_full_is_not_partial():
    assert not _code_in(project({"a.py": "code", "photo.png": "png"}), "").startswith(PARTIAL)
    assert "1 מתוך 2" in _code_in(project({"a.py": "code", "report.docx": "zip"}), "").split("\n")[0]


def test_when_time_runs_out_or_the_connection_breaks():
    files = {"a.py": "first", "b.py": "second", "c.bin": os.urandom(200_000)}
    times = iter([0, 1, MAX_SECONDS + 1])
    text = _code_in(project(files), "", clock=lambda: next(times))
    assert "first" in text and "second" not in text and "לא הספיק" in text.split("\n")[0]
    times = iter([0, MAX_SECONDS + 1])
    with pytest.raises(ValueError, match="Link to the folder"):
        _code_in(project(files), "", clock=lambda: next(times))
    broken = project(files).getvalue()
    assert "second" in _code_in(io.BytesIO(broken[:len(broken) // 2]), "")
    with pytest.raises(ValueError, match="could not be read"):
        _code_in(io.BytesIO(b"not a project"), "")


class FakeAI(LLMClient):
    name, asked = "Fake AI", ""

    def complete(self, system, prompt):
        FakeAI.asked = prompt
        return "עבודה טובה"


def test_the_link_is_always_saved_and_then_the_ai_reads_it(tmp_path, monkeypatch):
    app = create_app(str(tmp_path / "t.db"), llm=FakeAI())
    lecturer = sign_up(app)
    course = course_of(lecturer)
    aid = lecturer.post(f"/api/l/courses/{course['id']}/assignments", data={"title": "A", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi", course["join_code"])

    def github(answer):
        monkeypatch.setattr(routes_student, "read_link", lambda link: read_link(link, answer))

    def private(address):
        raise ValueError("make sure the project is public")

    github(private)
    sent = noa.post(f"/api/my/assignments/{aid}/submit", data={"link": "github.com/noa/hw"}).json
    assert sent["ok"] and sent["submission"]["filename"] == "https://github.com/noa/hw"
    assert "public" in sent["submission"]["review"] and FakeAI.asked == ""
    github(lambda address: project({"queue.py": "class Queue: pass", "demo.mp4": os.urandom(11_000_000)}))
    again = noa.post(f"/api/my/assignments/{aid}/review", json={}).json["submission"]  # now it is public
    assert "עבודה טובה" in again["review"] and "class Queue" in FakeAI.asked
    assert lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]["filename"] == "https://github.com/noa/hw"
