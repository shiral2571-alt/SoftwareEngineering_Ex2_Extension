"""Finds the students (name and ID number) in a list as lecturers really have it: exported from Moodle or the university system,
with a title above the table, columns in any order, several sheets, or no column titles at all (D-31).

It returns names and ID numbers only. Emails, phones and everything else in the file are never kept (D-32).
"""
import csv
import io
import re

MAX_ROWS, HEADER_ROWS = 5000, 30

FULL = re.compile(r"(full |student'?s? |participant )?name|student|name of student|"
                  r"שם מלא.*|שם ה?(סטודנט|תלמיד|לומד|משתתף).*|שם (פרטי )?ו(שם )?משפחה|שם משפחה ו(שם )?פרטי|סטודנט|שם")
FIRST = re.compile(r"(first|given) ?name|first|(שם )?פרטי")
LAST = re.compile(r"(last|family) ?name|surname|last|(שם )?משפחה")
GENERIC = {"name", "שם"}  # next to a last-name column, these mean the first name
IDENTITY = re.compile(r"id|id number|student (id|number)|e-?mail( address)?|ת\.? ?ז\.?|תעודת זהות|מספר (זהות|סטודנט)|"
                      r"מס'? (זהות|סטודנט)|דוא\"?ל|מייל|אימייל|כתובת (דוא\"?ל|מייל|אימייל)")
NATIONAL_ID = re.compile(r"id|id number|ת\.? ?ז\.?|תעודת זהות|מספר זהות|מס'? זהות")
STUDENT_NUMBER = re.compile(r"student (id|number)|מספר סטודנט|מס'? סטודנט")
TOTAL = re.compile(r"(grand )?total|סה\"?כ|סך הכל", re.I)
WORD_NAME = re.compile(r"[^\W\d_][^\W\d_'’׳״\".-]*(?:[ '’׳״\".-]+[^\W\d_]+['’׳.]?){0,5}")


def _text(cell) -> str:
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)  # Excel may keep an ID number as 123456782.0
    return " ".join(str(cell).split()) if cell is not None else ""


def clean_id(text: str) -> str:
    """'12345678-2' → '123456782'. Excel drops leading zeros, so they are added back. Not an ID number → ''.

    The check digit is not verified: some universities use their own numbers, and the demo numbers are wrong on
    purpose, so that they can't belong to a real person.
    """
    digits = re.sub(r"[\s.-]", "", text)
    return digits.zfill(9) if re.fullmatch(r"[0-9]{5,9}", digits) and digits.strip("0") else ""


def _header(cell: str) -> str:
    """'First name (Hebrew):' → 'first name'"""
    cell = re.sub(r"\(.*?\)|[*:]", " ", cell.lower().replace("_", " ").replace("״", '"').replace("׳", "'"))
    return " ".join(cell.split())


def _name_columns(row: list[str]) -> list[int] | None:
    """The columns to join into a name, if this row holds column titles."""
    titles = [_header(c) for c in row]
    find = lambda pattern: next((i for i, t in enumerate(titles) if t and pattern.fullmatch(t)), None)
    full, first, last = find(FULL), find(FIRST), find(LAST)
    if first is not None and last is not None:
        return [first, last]
    if full is not None and last is not None and titles[full] in GENERIC:
        return [full, last]
    return [full] if full is not None else None


def is_header(cells: list[str]) -> bool:
    titles = [_header(c) for c in cells]
    return bool(_name_columns(cells)) and all(any(p.fullmatch(t) for p in (FULL, FIRST, LAST, IDENTITY)) for t in titles)


def _guess_columns(rows: list[list[str]]) -> list[int] | None:
    """No column titles: names are words without digits, and almost all of them are different from each other
    (unlike a department or a city)."""
    full, single = [], []
    for i in range(max(map(len, rows), default=0)):
        cells = [r[i] for r in rows if i < len(r) and r[i]]
        names = [c for c in cells if WORD_NAME.fullmatch(c)]
        if not names or len(names) < .8 * len(cells) or len(names) < .5 * len(rows):
            continue
        different = len(set(names)) / len(names)
        if len(names) > 3 and different < .5:
            continue
        several_words = sum(" " in n or "," in n for n in names) / len(names)
        (full if several_words >= .5 else single).append((different, -i))
    if full:
        return [-max(full)[1]]
    if len(single) >= 2:
        return sorted(-i for _, i in sorted(single, reverse=True)[:2])
    return [-single[0][1]] if single else None


def _clean(name: str) -> str:
    """'Levi, Noa' → 'Noa Levi'"""
    parts = [p.strip() for p in name.split(",")]
    return " ".join(reversed(parts)) if len(parts) == 2 and all(parts) else " ".join(name.split())


def _guess_id_column(rows: list[list[str]]) -> int | None:
    """No column titles: long numbers, all different, that are not mobile phones (which start with 5 in Excel)."""
    for i in range(max(map(len, rows), default=0)):
        cells = [r[i] for r in rows if i < len(r) and r[i]]
        ids = [clean_id(c) for c in cells if len(c) >= 7 and clean_id(c)]
        if (len(ids) >= .8 * len(cells) and len(ids) >= .5 * len(rows) and len(set(ids)) == len(ids)
                and not all(x.lstrip("0").startswith("5") for x in ids)):
            return i
    return None


def find_students(table) -> tuple[list[tuple[str, str]], bool]:
    """Returns ((name, ID number or '') in the order of the list, whether the columns had to be guessed)."""
    rows = [[_text(c) for c in r] for r in table[:MAX_ROWS]]
    rows = [r for r in rows if any(r)]
    columns, start = None, 0
    for n, row in enumerate(rows[:HEADER_ROWS]):
        columns = _name_columns(row)
        if columns:
            start = n + 1
            break
    guessed = columns is None
    titles = [] if guessed else [_header(c) for c in rows[start - 1]]
    ids = [i for i, t in enumerate(titles) if IDENTITY.fullmatch(t)]
    id_column = _guess_id_column(rows) if guessed else next(
        (i for kind in (NATIONAL_ID, STUDENT_NUMBER) for i, t in enumerate(titles) if kind.fullmatch(t)), None)
    columns = columns or _guess_columns(rows)
    if not columns:
        return [], guessed
    students, seen = [], set()
    for row in rows[start:]:
        cell = lambda i: row[i] if i < len(row) else ""
        name = _clean(" ".join(filter(None, map(cell, columns))) if len(columns) > 1 else cell(columns[0]))
        if not re.search(r"[^\W\d_]", name) or TOTAL.match(name) or _name_columns(row) == columns:
            continue  # empty, only a number, a summary line, or the titles repeated on a new page
        if guessed and not WORD_NAME.fullmatch(name):
            continue
        # The same person listed twice (e.g. once per group) is one student; two people with one name stay two.
        person = (name.casefold(), tuple(cell(i) for i in ids) if any(cell(i) for i in ids) else tuple(row))
        if person not in seen:
            seen.add(person)
            students.append((name, clean_id(cell(id_column)) if id_column is not None else ""))
    return students, guessed


# ------------------------------------------------------------------ reading the file itself
def _read_csv(data: bytes) -> list[list[str]]:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1255", errors="replace")  # how Excel on a Hebrew Windows saves a CSV
    lines = text.splitlines()[:HEADER_ROWS]
    delimiter = max(",;\t", key=lambda d: sum(line.count(d) for line in lines))
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def _read_xlsx(data: bytes) -> list[list[list]]:
    from openpyxl import load_workbook
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheets = []
        for ws in book.worksheets:
            if ws.sheet_state != "visible":
                continue
            ws.reset_dimensions()  # some systems write a wrong table size into the file
            sheets.append([list(r) for r in ws.iter_rows(max_row=MAX_ROWS, max_col=60, values_only=True)])
        return sheets
    except Exception as e:  # openpyxl raises many kinds of errors on a damaged file
        raise ValueError("This Excel file can't be read. Open it in Excel, save it again as .xlsx, and upload that") from e


def students_from_file(data: bytes) -> tuple[list[tuple[str, str]], bool]:
    """The kind of file is recognised by its content, because exported files often have the wrong ending."""
    if data[:4] == b"\xd0\xcf\x11\xe0" or data.lstrip(b"\xef\xbb\xbf\r\n\t ")[:1] == b"<":
        raise ValueError("This is an old or a locked Excel file. Open it in Excel, choose Save As → Excel Workbook (.xlsx) "
                         "without a password, and upload the new file")
    tables = _read_xlsx(data) if data[:2] == b"PK" else [_read_csv(data)]
    found = [find_students(t) for t in tables]
    found = [f for f in found if f[0]]
    if not found:
        raise ValueError("No names were found in this file. Check that it has a column of names, or paste them")
    with_titles = [f for f in found if not f[1]]  # a sheet with column titles is surer than a guess
    return (with_titles or found)[0]
