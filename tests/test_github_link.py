"""Homework as a GitHub link. Nothing here opens the network."""
import io
import urllib.request
import zipfile

import pytest

from app import create_app, routes_student
from app.github_link import _OnlyGitHub, parse_link, read_link
from app.llm import OfflineClient
from helpers import course_of, phone, sign_up


def project(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"project-main/{name}", text)
    return buf.getvalue()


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
    link, text = read_link("github.com/noa/hw", fetch)
    assert (link, opened) == ("https://github.com/noa/hw", ["https://github.com/noa/hw/archive/HEAD.zip"])
    assert text.startswith("=== README.md ===") and "class Queue" in text and "=== tests/t.py ===" in text
    assert not any(word in text for word in ("lib", "hidden", "png", "xxx"))
    assert "README" not in read_link("https://github.com/noa/hw/tree/main/src", fetch)[1]
    with pytest.raises(ValueError, match="No code"):
        read_link("https://github.com/noa/hw/tree/main/nothing", fetch)
    long = {f"f{i}.py": "y" * 20_000 for i in range(5)}
    assert "3 more files" in read_link("github.com/noa/hw", lambda a: project(long))[1]


def test_submitting_a_link(tmp_path, monkeypatch):
    app = create_app(str(tmp_path / "t.db"), llm=OfflineClient())
    lecturer = sign_up(app)
    course = course_of(lecturer)
    aid = lecturer.post(f"/api/l/courses/{course['id']}/assignments", data={"title": "A", "text": "task"}).json["id"]
    noa = phone(app, "Noa Levi", course["join_code"])
    send = lambda **data: noa.post(f"/api/my/assignments/{aid}/submit", data=data)
    assert send().status_code == 400 and send(link="https://evil.example/a/b").status_code == 400
    assert lecturer.get(f"/api/l/assignments/{aid}").json["submissions"] == []
    monkeypatch.setattr(routes_student, "read_link", lambda link: read_link(link, lambda a: project({"a.py": "code"})))
    assert send(link="github.com/noa/hw").json["ok"]
    assert lecturer.get(f"/api/l/assignments/{aid}").json["submissions"][0]["filename"] == "https://github.com/noa/hw"
