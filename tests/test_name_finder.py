"""Student lists as lecturers really have them. All the people are fictional."""
import io

import pytest
from openpyxl import Workbook

from app import create_app
from app.llm import OfflineClient
from app.name_finder import find_names, names_from_file
from helpers import sign_up


def xlsx(*sheets, hidden=()):
    wb = Workbook()
    wb.remove(wb.active)
    for i, rows in enumerate(sheets):
        ws = wb.create_sheet(f"S{i}")
        for r in rows:
            ws.append(r)
        if i in hidden:
            ws.sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


MOODLE = [["First name", "Last name", "ID number", "Email address", "Department"],
          ["Noa", "Levi", 123456782, "noa@x.example", "CS"], ["Daniel", "Cohen", 987654321, "dan@x.example", "CS"]]
HEBREW = [["אוניברסיטה לדוגמה"], ["רשימת סטודנטים - מבוא להנדסת תוכנה", None, "סמסטר א"], [],
          ["מס'", "ת.ז.", "שם משפחה", "שם פרטי", "חוג"],
          [1, "012345678", "לוי", "נועה", "מדעי המחשב"], [2, "023456789", "בן-דוד", "עדי", "מדעי המחשב"],
          [None, None, 'סה"כ', None, 2]]


@pytest.mark.parametrize("rows, names", [
    (MOODLE, ["Noa Levi", "Daniel Cohen"]),
    (HEBREW, ["נועה לוי", "עדי בן-דוד"]),                                       # a title above, last name first, a total below
    ([["שם", "שם משפחה"], ["נועה", "לוי"]], ["נועה לוי"]),                       # "name" next to a last name is a first name
    ([["#", "Student Name:"], [1, "Levi, Noa"], [2, "Daniel  Cohen"]], ["Noa Levi", "Daniel Cohen"]),
    ([["שם הסטודנט/ית", "קבוצה"], ["נועה לוי", 1], ["שם הסטודנט/ית", "קבוצה"], ["עדי כהן", 2]], ["נועה לוי", "עדי כהן"]),
    ([["name"], ["S1"], ["S2"]], ["S1", "S2"]),
])
def test_lists_with_column_titles(rows, names):
    assert names_from_file(xlsx(rows)) == (names, False)


def test_lists_without_column_titles_are_guessed():
    rows = [[100000001, "Noa Levi", "Computer Science"], [100000002, "Daniel O'Brien", "Computer Science"],
            [100000003, "Maya Mizrahi", "Computer Science"], [100000004, "Omer Katz", "Computer Science"]]
    assert find_names(rows) == (["Noa Levi", "Daniel O'Brien", "Maya Mizrahi", "Omer Katz"], True)
    assert find_names([["נועה", "לוי", "a@b.c"], ["עדי", "כהן", "d@e.f"]]) == (["נועה לוי", "עדי כהן"], True)


def test_the_same_person_twice_and_two_people_with_one_name():
    rows = [["ID", "Name", "Group"], [1, "Noa Levi", "A"], [1, "Noa Levi", "B"], [2, "Noa Levi", "A"]]
    assert find_names(rows)[0] == ["Noa Levi", "Noa Levi"]  # two different people; the repeated one is dropped


def test_the_right_sheet_is_chosen():
    notes, grades = [["Exam", "Date"], ["A", "1.2"]], [["name"], ["Old Student"]]
    assert names_from_file(xlsx(grades, notes, MOODLE, hidden=(0,)))[0] == ["Noa Levi", "Daniel Cohen"]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1255", "utf-16"])
@pytest.mark.parametrize("separator", [",", ";", "\t"])
def test_csv_as_excel_saves_it(encoding, separator):
    text = "\r\n".join(separator.join(r) for r in [["ת.ז", "שם פרטי", "שם משפחה"], ["1", "נועה", "לוי"]])
    assert names_from_file(text.encode(encoding))[0] == ["נועה לוי"]


@pytest.mark.parametrize("data, message", [
    (b"\xd0\xcf\x11\xe0old", "Save As"), (b"<html><table>", "Save As"), (b"PK broken", "can't be read"),
    (b"id,email\n1,a@b.c\n", "No names"), (b"", "No names")])
def test_problems_are_explained(data, message):
    with pytest.raises(ValueError, match=message):
        names_from_file(data)


def test_upload_shows_names_and_saves_nothing_else(tmp_path):
    app = create_app(str(tmp_path / "t.db"), llm=OfflineClient())
    lecturer = sign_up(app, course=None)
    r = lecturer.post("/api/l/names", data={"file": (io.BytesIO(xlsx(HEBREW)), "list.xlsx")})
    assert r.json == {"ok": True, "names": ["נועה לוי", "עדי בן-דוד"], "guessed": False, "twice": []}
    assert lecturer.get("/api/l/courses").json == []
    cid = lecturer.post("/api/l/courses", json={"name": "C", "names": "\n".join(r.json["names"])}).json["id"]
    again = lecturer.post(f"/api/l/courses/{cid}/roster", data={"file": (io.BytesIO(xlsx(HEBREW)), "list.xlsx")})
    assert again.json["count"] == 2 and lecturer.get("/api/l/courses").json[0]["students"] == 2  # the same students
    stored = "\n".join(app.extensions["services"].db.connection.iterdump())
    assert "נועה לוי" in stored and "012345678" not in stored  # ID numbers never reach the database
