"""Lecturer (laptop / projector) routes. `lecturer_only` checks the account and who owns what (FR-1.1, FR-1.2)."""
import io
import time
from pathlib import Path

from flask import Response, abort, g, jsonify, render_template, request, send_file

from .files import stored_file
from .ai_tools import student_summary, teaching_feedback
from .export import ExcelExporter
from .lectures import LectureStateError
from .llm import LLMError, test_connection
from .recordings import MAX_RECORDING_MB, check_can_transcribe, media_type, save_temporarily, transcribe_and_review
from .name_finder import students_from_file
from .polls import Question, parse_poll_file, template_csv
from .roster import FileRosterSource, PastedRosterSource, names_without_id_twice
from .routes_account import current_lecturer, lecturer_guard
from .textfiles import extract_text

# Fictional students. Their ID numbers have a wrong check digit, so they can't belong to a real person.
SAMPLE_LIST = [f"{name}, {number}" for name, number in
               students_from_file((Path(__file__).parent.parent / "data" / "sample_roster.csv").read_bytes())[0]]


def register(app, svc):
    lecturer_only = lecturer_guard(svc)

    def my_id():
        return g.lecturer["id"]

    def lecture_or_404(lecture_id):
        lec = svc.lectures.get(lecture_id)
        if lec is None:
            abort(404, "Lecture not found")
        return lec

    def body():
        return request.get_json(force=True, silent=True) or {}

    def ai_may_run():
        if svc.ai_must_wait():
            abort(409, "A check-in is running, and the AI would hold it up. Try again when it ends")

    def uploaded_text():
        f = request.files.get("file")
        return f.read().decode("utf-8", errors="replace") if f else request.form.get("text", "")

    # ------------------------------------------------------------------ page
    @app.get("/lecturer")
    def lecturer_page():
        return render_template("lecturer.html", me=current_lecturer(svc), unclaimed=bool(svc.accounts.unclaimed()),
                               sample=SAMPLE_LIST)

    # ------------------------------------------------------------------ courses
    @app.get("/api/l/courses")
    @lecturer_only
    def courses():
        return jsonify(svc.courses.of_lecturer(my_id()))

    @app.post("/api/l/courses")
    @lecturer_only
    def course_create():
        """A course, together with its names if they were pasted."""
        d = body()
        try:
            names = PastedRosterSource(d.get("names") or "")
            names.load()  # a mistake in the list is reported before anything is created
            cid = svc.courses.create(my_id(), d.get("name", ""))
            return jsonify(ok=True, id=cid, count=svc.roster.import_into(cid, names))
        except ValueError as e:
            abort(400, str(e))

    @app.post("/api/l/names")
    @lecturer_only
    def names_read():
        """The students in an uploaded list, for the lecturer to check. Nothing is saved, and the file is not kept."""
        f = request.files.get("file") or abort(400, "Choose an Excel or CSV file")
        try:
            people, guessed = students_from_file(f.read())
        except ValueError as e:
            abort(400, str(e))
        lines = [f"{name}, {number}" if number else name for name, number in people]
        return jsonify(ok=True, names=lines, guessed=guessed, twice=names_without_id_twice(people),
                       without_id=sum(not number for _, number in people))

    @app.post("/api/l/courses/<int:course_id>/roster")
    @lecturer_only
    def roster_upload(course_id):
        f = request.files.get("file")
        pasted = request.form.get("text", "")
        if not f and not pasted.strip():
            abort(400, "Choose a CSV or Excel file, or paste the names")
        try:
            source = FileRosterSource(f.read()) if f else PastedRosterSource(pasted)
            n = svc.roster.import_into(course_id, source)
        except (ValueError, UnicodeDecodeError) as e:
            abort(400, str(e))
        return jsonify(ok=True, count=n)

    @app.get("/api/l/courses/<int:course_id>/students")
    @lecturer_only
    def students_list(course_id):
        """For the editing screen, with whole ID numbers."""
        registered, marked = svc.devices.registered_ids(), svc.attendance.marks_in(course_id)
        return jsonify([{"student_id": s.student_id, "name": s.name, "id_number": s.id_number,
                         "registered": s.student_id in registered, "marks": marked.get(s.student_id, 0)}
                        for s in svc.roster.students_of(course_id)])

    @app.post("/api/l/courses/<int:course_id>/students")
    @lecturer_only
    def students_edit(course_id):
        d = body()
        text = lambda s, key: str(s.get(key) or "")
        try:
            svc.roster.edit(course_id,
                            [(text(s, "student_id"), text(s, "name"), text(s, "id_number")) for s in d.get("changed", [])],
                            [(text(s, "name"), text(s, "id_number")) for s in d.get("added", [])],
                            [str(key) for key in d.get("removed", [])])
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/courses/<int:course_id>/rename")
    @lecturer_only
    def course_rename(course_id):
        try:
            svc.courses.rename(course_id, str(body().get("name") or ""))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/courses/<int:course_id>/delete")
    @lecturer_only
    def course_delete(course_id):
        svc.accounts.delete_course(course_id)
        return jsonify(ok=True)

    @app.get("/api/l/courses/<int:course_id>/lectures")
    @lecturer_only
    def course_lectures(course_id):
        return jsonify(svc.lectures.of_course(course_id))

    @app.post("/api/l/courses/<int:course_id>/lectures")
    @lecturer_only
    def lecture_create(course_id):
        try:
            return jsonify(ok=True, id=svc.lectures.create(course_id, body().get("title", "")))
        except ValueError as e:
            abort(400, str(e))

    @app.get("/api/l/courses/<int:course_id>/export.xlsx")
    @lecturer_only
    def export_xlsx(course_id):
        course = svc.courses.get(course_id) or abort(404, "Course not found")
        data = ExcelExporter(svc.courses, svc.roster, svc.lectures, svc.attendance, svc.polls, svc.forum, svc.assignments).build(course_id)
        return send_file(io.BytesIO(data), as_attachment=True,
                         download_name=f"{course['name']} - attendance {time.strftime('%Y-%m-%d')}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ------------------------------------------------------------------ one lecture
    @app.get("/api/l/lectures/<int:lecture_id>")
    @lecturer_only
    def lecture_state(lecture_id):
        lec = lecture_or_404(lecture_id)
        students = svc.roster.students_of(lec["course_id"])
        rows, registered = svc.attendance.sheet(lecture_id, students), svc.devices.registered_ids()
        for r, s in zip(rows, students):
            r["registered"] = r["student_id"] in registered
            r["id_number"] = s.id_number  # for the search; the page shows only the last digits (D-32)
        return jsonify(lecture=lec, checkin=svc.attendance.open_window_of(lecture_id), rows=rows,
                       polls=svc.polls.of_lecture(lecture_id), forum=svc.forum.of_lecture(lecture_id),
                       reports=svc.materials.ai_texts(lecture_id), llm=svc.llm(my_id()).name)

    @app.post("/api/l/lectures/<int:lecture_id>/state")
    @lecturer_only
    def lecture_transition(lecture_id):
        lecture_or_404(lecture_id)
        action = body().get("action")
        try:
            {"open": svc.lectures.open, "close": svc.lectures.close, "reopen": svc.lectures.reopen}[action](lecture_id)
        except KeyError:
            abort(400, "Unknown action")
        except LectureStateError as e:
            abort(409, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/lectures/<int:lecture_id>/rename")
    @lecturer_only
    def lecture_rename(lecture_id):
        svc.lectures.rename(lecture_id, body().get("title", ""))
        return jsonify(ok=True)

    @app.post("/api/l/lectures/<int:lecture_id>/delete")
    @lecturer_only
    def lecture_delete(lecture_id):
        svc.lectures.delete(lecture_id)
        return jsonify(ok=True)

    # ------------------------------------------------------------------ attendance
    @app.post("/api/l/lectures/<int:lecture_id>/checkin")
    @lecturer_only
    def checkin(lecture_id):
        d = body()
        try:
            if d.get("action") == "start":
                svc.attendance.open_window(lecture_id, d.get("channel", "sound"))
            else:
                svc.attendance.close_window(lecture_id)
        except ValueError as e:
            abort(409, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/lectures/<int:lecture_id>/token")
    @lecturer_only
    def token(lecture_id):
        try:
            return jsonify(token=svc.attendance.issue_token(lecture_id))
        except ValueError as e:
            abort(409, str(e))

    @app.post("/api/l/lectures/<int:lecture_id>/status")
    @lecturer_only
    def set_status(lecture_id):
        d, lec = body(), lecture_or_404(lecture_id)
        if not svc.roster.is_enrolled(lec["course_id"], d.get("student_id", "")):
            abort(400, "This student is not on the course list")
        try:
            svc.attendance.set_status(lecture_id, d["student_id"], d["status"])
        except (KeyError, ValueError) as e:
            abort(400, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/devices/reset")
    @lecturer_only
    def device_reset():
        student_id = body().get("student_id", "")
        if svc.accounts.owner_of("student_id", student_id) != my_id():
            abort(404, "Not found")
        svc.devices.reset(student_id)
        return jsonify(ok=True)

    # ------------------------------------------------------------------ polls
    @app.post("/api/l/lectures/<int:lecture_id>/polls")
    @lecturer_only
    def poll_create(lecture_id):
        lecture_or_404(lecture_id)
        d = body()
        try:
            qs = [Question(q.get("text", ""), q.get("kind", "choice"), q.get("options", []), q.get("correct"))
                  for q in d.get("questions", [])]
            return jsonify(ok=True, id=svc.polls.create(lecture_id, d.get("title", ""), qs, bool(d.get("show_correct"))))
        except ValueError as e:
            abort(400, str(e))

    @app.post("/api/l/lectures/<int:lecture_id>/polls/import")
    @lecturer_only
    def poll_import(lecture_id):
        lecture_or_404(lecture_id)
        f = request.files.get("file")
        if not f:
            abort(400, "Choose an xlsx or csv file")
        try:
            qs = parse_poll_file(f.filename, f.read())
            title = request.form.get("title") or Path(f.filename).stem
            pid = svc.polls.create(lecture_id, title, qs, request.form.get("show_correct") == "true")
        except (ValueError, UnicodeDecodeError) as e:
            abort(400, str(e))
        return jsonify(ok=True, id=pid, count=len(qs))

    @app.get("/api/l/polls/template.csv")
    @lecturer_only
    def poll_template():
        return Response("﻿" + template_csv(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=poll-template.csv"})

    @app.post("/api/l/polls/<int:poll_id>")
    @lecturer_only
    def poll_action(poll_id):
        d = body()
        action = d.get("action")
        if action == "launch":
            svc.polls.launch(poll_id)
        elif action == "close":
            svc.polls.close(poll_id)
        elif action == "delete":
            svc.polls.delete(poll_id)
        elif action == "show_correct":
            svc.polls.set_show_correct(poll_id, bool(d.get("value")))
        else:
            abort(400, "Unknown action")
        return jsonify(ok=True)

    # ------------------------------------------------------------------ forum
    @app.post("/api/l/lectures/<int:lecture_id>/posts")
    @lecturer_only
    def forum_post(lecture_id):
        lecture_or_404(lecture_id)
        try:
            return jsonify(ok=True, id=svc.forum.post_as_lecturer(lecture_id, str(body().get("text") or "")))
        except ValueError as e:
            abort(400, str(e))

    @app.post("/api/l/posts/<int:post_id>/reply")
    @lecturer_only
    def forum_reply(post_id):
        try:
            svc.forum.reply(post_id, body().get("text", ""))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True)

    @app.post("/api/l/posts/<int:post_id>/delete")
    @lecturer_only
    def forum_delete(post_id):
        svc.forum.delete_post(post_id)
        return jsonify(ok=True)

    @app.post("/api/l/replies/<int:reply_id>/delete")
    @lecturer_only
    def forum_delete_reply(reply_id):
        svc.forum.delete_reply(reply_id)
        return jsonify(ok=True)

    # ------------------------------------------------------------------ materials & AI
    @app.get("/api/l/courses/<int:course_id>/materials")
    @lecturer_only
    def materials_list(course_id):
        return jsonify(svc.materials.of_course(course_id))

    @app.post("/api/l/courses/<int:course_id>/materials")
    @lecturer_only
    def material_add(course_id):
        """One file or one note. The page sends several files one after the other."""
        f = request.files.get("file")
        file = (f.filename, f.read()) if f and f.filename else None
        note = request.form.get("text", "").strip()
        if not note and not (file and file[1]):
            abort(400, "The file is empty" if file else "Choose a file or write a note")
        title = request.form.get("title", "").strip() or (Path(file[0]).stem if file else "Note")
        try:
            mid = svc.materials.add(course_id, "file", title, note, request.form.get("visible") == "true", file)
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, id=mid)

    @app.post("/api/l/materials/<int:material_id>")
    @lecturer_only
    def material_update(material_id):
        d = body()
        try:
            if "title" in d:
                svc.materials.rename(material_id, str(d["title"] or ""))
            if "visible" in d:
                svc.materials.show_to_students(material_id, bool(d["visible"]))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True)

    @app.get("/api/l/materials/<int:material_id>/file")
    @lecturer_only
    def material_file(material_id):
        return stored_file(svc.materials.file(material_id))

    @app.post("/api/l/materials/<int:material_id>/delete")
    @lecturer_only
    def material_delete(material_id):
        svc.materials.delete(material_id)
        return jsonify(ok=True)

    @app.post("/api/l/lectures/<int:lecture_id>/feedback")
    @lecturer_only
    def feedback(lecture_id):
        course_id = lecture_or_404(lecture_id)["course_id"]
        ai_may_run()
        try:
            out = teaching_feedback(uploaded_text(), svc.llm(my_id()))
        except ValueError as e:
            abort(400, str(e))
        svc.materials.add(course_id, "report", "Teaching feedback (lecturer only)", out["report"], lecture_id=lecture_id)
        return jsonify(ok=True, **out)

    @app.post("/api/l/lectures/<int:lecture_id>/recording")
    @lecturer_only
    def recording(lecture_id):
        """Audio or video → transcript → teaching feedback, as a background job (FR-7.8)."""
        course_id = lecture_or_404(lecture_id)["course_id"]
        ai_may_run()
        request.max_content_length = MAX_RECORDING_MB * 1024 * 1024
        llm = svc.llm(my_id())
        f = request.files.get("file")
        if not f or not f.filename:
            abort(400, "Choose a recording")
        try:
            check_can_transcribe(llm)
            kind = media_type(f.filename)
        except ValueError as e:
            abort(400, str(e))
        path, title = save_temporarily(f), f.filename

        def task(progress):
            out = transcribe_and_review(path, kind, llm, progress)
            svc.materials.add(course_id, "transcript", f"Transcript of {title} (lecturer only)", out.pop("transcript"),
                              lecture_id=lecture_id)
            svc.materials.add(course_id, "report", "Teaching feedback (lecturer only)", out["report"], lecture_id=lecture_id)
            return out
        return jsonify(ok=True, job=svc.jobs.start(task, owner=my_id()))

    @app.get("/api/l/jobs/<job_id>")
    @lecturer_only
    def job_state(job_id):
        return jsonify(svc.jobs.get(job_id))

    @app.post("/api/l/lectures/<int:lecture_id>/summary")
    @lecturer_only
    def summary(lecture_id):
        lec = lecture_or_404(lecture_id)
        ai_may_run()
        try:
            out = student_summary(uploaded_text(), svc.llm(my_id()))
        except ValueError as e:
            abort(400, str(e))
        svc.materials.add(lec["course_id"], "summary", f"Summary: {lec['title']}", out["report"],
                          visible=request.form.get("visible") == "true", lecture_id=lecture_id)
        return jsonify(ok=True, **out)

    # ------------------------------------------------------------------ assignments (feature 5, FR-7.16–7.21)
    def assignment_form():
        """(title, instructions, deadline, file). Typed instructions, a file, or both."""
        f = request.files.get("file")
        deadline = float(request.form["deadline"]) if request.form.get("deadline") else None
        file = (f.filename, f.read()) if f and f.filename else None
        return request.form.get("title", ""), request.form.get("text", ""), deadline, file

    @app.get("/api/l/courses/<int:course_id>/assignments")
    @lecturer_only
    def assignments_list(course_id):
        return jsonify(svc.assignments.of_course(course_id))

    @app.post("/api/l/courses/<int:course_id>/assignments")
    @lecturer_only
    def assignment_create(course_id):
        try:
            aid = svc.assignments.create(course_id, *assignment_form())
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, id=aid, ai_can_read=svc.assignments.ai_can_read(aid))

    @app.post("/api/l/assignments/<int:assignment_id>")
    @lecturer_only
    def assignment_update(assignment_id):
        try:
            svc.assignments.update(assignment_id, *assignment_form(), request.form.get("remove_file") == "true")
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, ai_can_read=svc.assignments.ai_can_read(assignment_id))

    @app.get("/api/l/assignments/<int:assignment_id>/file")
    @lecturer_only
    def assignment_download(assignment_id):
        return stored_file(svc.assignments.file(assignment_id))

    @app.get("/api/l/assignments/<int:assignment_id>")
    @lecturer_only
    def assignment_detail(assignment_id):
        a = svc.assignments.get(assignment_id) or abort(404, "Assignment not found")
        submissions = svc.assignments.submissions(assignment_id)
        sent = {s["student_id"] for s in submissions}
        return jsonify(assignment=a, submissions=submissions,
                       missing=[s.name for s in svc.roster.students_of(a["course_id"]) if s.student_id not in sent])

    @app.get("/api/l/assignments/<int:assignment_id>/submission-file")
    @lecturer_only
    def submission_file(assignment_id):
        return stored_file(svc.assignments.submitted_file(assignment_id, request.args.get("student", "")))

    @app.post("/api/l/assignments/<int:assignment_id>/compare")
    @lecturer_only
    def assignment_compare(assignment_id):
        ai_may_run()
        a = svc.assignments.get(assignment_id) or abort(404, "Assignment not found")
        try:
            text = svc.assignments.compare(assignment_id, str(body().get("student_id", "")),
                                           svc.llm(svc.accounts.owner_of("course_id", a["course_id"])), for_lecturer=True)
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, comparison=text)

    @app.post("/api/l/assignments/<int:assignment_id>/delete")
    @lecturer_only
    def assignment_delete(assignment_id):
        svc.assignments.delete(assignment_id)
        return jsonify(ok=True)

    # ------------------------------------------------------------------ public address for phones (FR-4.6a)
    @app.get("/api/l/public-url")
    @lecturer_only
    def public_url_get():
        return jsonify(public_url=svc.app_settings.public_url(my_id()), fixed=bool(svc.app_settings.server_url))

    @app.post("/api/l/public-url")
    @lecturer_only
    def public_url_set():
        if svc.app_settings.server_url:
            abort(409, "This server's address is fixed")
        try:
            return jsonify(ok=True, public_url=svc.app_settings.set_public_url(my_id(), body().get("public_url", "")))
        except ValueError as e:
            abort(400, str(e))

    # ------------------------------------------------------------------ AI settings (FR-7.1–7.3)
    @app.get("/api/l/settings")
    @lecturer_only
    def settings_get():
        return jsonify(svc.llm_settings(my_id()).public_view())

    @app.post("/api/l/settings")
    @lecturer_only
    def settings_save():
        d = body()
        try:
            svc.llm_settings(my_id()).save(d.get("provider", ""), d.get("model", ""), d.get("api_key") or None)
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, **svc.llm_settings(my_id()).public_view())

    @app.post("/api/l/settings/clear-key")
    @lecturer_only
    def settings_clear():
        svc.llm_settings(my_id()).clear_key()
        return jsonify(ok=True)

    @app.post("/api/l/settings/test")
    @lecturer_only
    def settings_test():
        try:
            reply = test_connection(svc.llm_settings(my_id()).client())
        except ImportError as e:
            return jsonify(ok=False, error=f"Missing Python package: {e.name}. Run: py -m pip install -r requirements.txt")
        except (LLMError, Exception) as e:  # bad key, unknown model, no internet — report, don't crash
            return jsonify(ok=False, error=f"{e.__class__.__name__}: {str(e)[:300]}")
        return jsonify(ok=True, reply=reply[:100])
