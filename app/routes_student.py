"""Student (phone) routes."""
import hashlib
import hmac

from flask import abort, jsonify, redirect, render_template, request, session

from .files import stored_file
from .github_link import read_link
from .homework import review_submission
from .llm import OfflineClient
from .login import AttemptLimiter
from .textfiles import extract_text

DEVICE_COOKIE = "device"
DEVICE_COOKIE_AGE = 365 * 24 * 3600  # server-set HttpOnly cookie: survives Safari's 7-day script-storage cap


def register(app, svc):
    wrong_ids = AttemptLimiter(40, 60)  # per class. Only mistakes count, so a full hall can join at once (D-41)

    def phone():
        return request.cookies.get(DEVICE_COOKIE)

    def in_course(course_id):
        """The student this phone is in this course. The same phone can be in classes of several lecturers."""
        student = svc.devices.student_in(phone(), course_id) if course_id else None
        if student is None:
            abort(404 if svc.devices.students_on(phone()) else 401, "You are not in this class")
        return student

    def visible_lecture(lecture_id):
        """Students only see Open/Closed lectures of their own courses (FR-3.1). Returns (lecture, student)."""
        lec = svc.lectures.get(lecture_id) if lecture_id else None
        student = in_course(lec["course_id"] if lec else None)
        if lec["state"] == "draft":
            abort(404, "Lecture not found")
        return lec, student

    @app.get("/c/<code>")
    def class_page(code):
        """The address in the Join QR."""
        return render_template("student.html")

    @app.get("/api/class/<code>")
    def class_info(code):
        """How to identify in this class. Names are shown only if the list has no ID numbers, and only to someone who
        has the class code (D-29, D-32)."""
        course = svc.courses.by_code(code) or abort(404, "No class has this code. Check it, or scan the QR on the screen")
        by_id = svc.roster.uses_ids(course["id"])
        return jsonify(ok=True, code=course["join_code"], course=course["name"], by_id=by_id,
                       names=[] if by_id else [s.name for s in svc.roster.students_of(course["id"])])

    @app.post("/api/register")
    def register_phone():
        d = request.get_json(force=True)
        course = svc.courses.by_code(str(d.get("class") or "")) or abort(400, "Scan the class QR code again")
        if wrong_ids.blocked(course["join_code"]):
            abort(429, "Too many wrong ID numbers in this class. Wait a minute and try again")
        if svc.roster.uses_ids(course["id"]):
            student = svc.roster.find_by_id(course["id"], str(d.get("id_number") or ""))
            problem = "This ID number is not on the class list. Check it, or ask the lecturer"
        else:
            student = svc.roster.find_by_name(course["id"], str(d.get("name") or ""))
            problem = "Choose your name from the list"
        if student is None:
            wrong_ids.failed(course["join_code"])
            return jsonify(ok=False, error=problem), 400
        old = svc.devices.student_for(phone(), course["lecturer_id"])
        if old and old != student:  # FR-4.9: no switching names after checking someone in during an open lecture
            for lec in svc.lectures.visible_to_student(svc.roster.courses_of(old.student_id)):
                if lec["state"] == "open" and svc.attendance.status_of(lec["id"], old.student_id) == "present":
                    return jsonify(ok=False, error=f"This phone already checked in {old.name} in this lecture"), 409
        claim = svc.devices.claim(student, phone())
        if not claim.ok:
            return jsonify(ok=False, error=claim.error), 409
        resp = jsonify(ok=True, name=student.name)
        resp.set_cookie(DEVICE_COOKIE, claim.device_token, max_age=DEVICE_COOKIE_AGE, httponly=True,
                        samesite="Lax", secure=request.headers.get("X-Forwarded-Proto") == "https")
        pending = session.pop("pending_token", None)
        if pending:  # arrived by scanning the QR before registering
            svc.attendance.heard(student.student_id, pending)
        return resp

    @app.get("/api/me")
    def my_home():
        """Everything this phone takes part in. With ?class=CODE: is it registered with that class's lecturer?"""
        me = svc.devices.students_on(phone())
        course = svc.courses.by_code(request.args.get("class", ""))
        if not me or (course and not svc.devices.student_for(phone(), course["lecturer_id"])):
            return jsonify(registered=False)
        lectures = []
        for s in me:
            for lec in svc.lectures.visible_to_student(svc.roster.courses_of(s.student_id)):
                window = svc.attendance.open_window_of(lec["id"]) if lec["state"] == "open" else None
                lectures.append({"id": lec["id"], "title": lec["title"], "course": lec["course"], "state": lec["state"],
                                 "status": svc.attendance.status_of(lec["id"], s.student_id),
                                 "checkin": window["channel"] if window else None})
        lectures.sort(key=lambda lec: (lec["state"] != "open", -lec["id"]))
        return jsonify(registered=True, name=me[0].name, lectures=lectures)

    @app.get("/api/lecture/<int:lecture_id>")
    def my_lecture(lecture_id):
        lec, s = visible_lecture(lecture_id)
        window = svc.attendance.open_window_of(lecture_id) if lec["state"] == "open" else None
        return jsonify(
            id=lec["id"], title=lec["title"], state=lec["state"],
            status=svc.attendance.status_of(lecture_id, s.student_id),
            checkin=window["channel"] if window else None,
            polls=svc.polls.for_student(lecture_id, s.student_id),
            forum=svc.forum.of_lecture(lecture_id, viewer_id=s.student_id))

    @app.get("/api/my/materials")
    def my_materials():
        """The shared files and notes of all my courses."""
        courses = dict.fromkeys(cid for s in svc.devices.students_on(phone()) for cid in svc.roster.courses_of(s.student_id))
        return jsonify([{"course": svc.courses.get(cid)["name"],
                         **{k: m[k] for k in ("id", "title", "content", "file_name", "size", "at")}}
                        for cid in courses for m in svc.materials.of_course(cid, students_only=True)])

    @app.get("/api/my/materials/<int:material_id>/file")
    def my_material(material_id):
        m = svc.materials.get(material_id)
        in_course(m["course_id"] if m else None)
        return stored_file(svc.materials.file(material_id) if m["visible_to_students"] else None)

    def report(token):
        """Check in with a code that was heard or scanned."""
        course_id = svc.attendance.course_of_token(token)
        s = svc.devices.student_in(phone(), course_id) if course_id else None
        return svc.attendance.heard(s.student_id if s else "", token)

    @app.post("/api/heard")
    def heard():
        if not svc.devices.students_on(phone()):
            abort(401, "Register first")
        res = report(str(request.get_json(force=True).get("token") or ""))
        return jsonify(ok=res.ok, message=res.message)

    @app.get("/j/<token>")
    def join_by_qr(token):
        """The rotating QR encodes this URL: scanning it opens the app and checks in (FR-4.6)."""
        course = svc.courses.get(svc.attendance.course_of_token(token) or 0)
        if course and not svc.devices.student_for(phone(), course["lecturer_id"]):
            session["pending_token"] = token
            return redirect(f"/c/{course['join_code']}")
        return redirect(f"/?qr={'ok' if report(token).ok else 'fail'}")

    @app.post("/api/answer")
    def answer():
        d = request.get_json(force=True)
        opt, question_id = d.get("option"), int(d["question_id"])
        _, s = visible_lecture(svc.polls.lecture_of_question(question_id))
        ok = svc.polls.answer(question_id, s.student_id, int(opt) if opt is not None else None, d.get("text"))
        return jsonify(ok=ok)

    def delete_key(post_id):
        """Proves that a phone wrote an anonymous post. Only the phone keeps it, so the server still doesn't know who (D-8)."""
        return hmac.new(app.secret_key.encode(), f"delete post {post_id}".encode(), hashlib.sha256).hexdigest()

    @app.post("/api/lecture/<int:lecture_id>/post")
    def post(lecture_id):
        _, s = visible_lecture(lecture_id)
        d = request.get_json(force=True)
        try:
            post_id = svc.forum.post(lecture_id, s.student_id, d.get("text", ""), bool(d.get("anonymous")))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, id=post_id, delete_key=delete_key(post_id))

    @app.post("/api/post/<int:post_id>/delete")
    def delete_my_post(post_id):
        _, s = visible_lecture(svc.forum.lecture_of_post(post_id))
        key = str((request.get_json(force=True, silent=True) or {}).get("key") or "")
        if svc.forum.author_of(post_id) != s.student_id and not hmac.compare_digest(key.encode(), delete_key(post_id).encode()):
            abort(403, "You can only delete your own posts")
        svc.forum.delete_post(post_id)
        return jsonify(ok=True)

    # ------------------------------------------------------------------ homework (feature 5, FR-7.16–7.21)
    def my_assignment(assignment_id):
        a = svc.assignments.get(assignment_id)
        return a, in_course(a["course_id"] if a else None)

    def run_review(a, student):
        key, llm = (a["id"], student.student_id), svc.llm(svc.accounts.owner_of("course_id", a["course_id"]))
        if svc.ai_must_wait() and not isinstance(llm, OfflineClient):  # the work is saved; the page asks again by itself
            return {**svc.assignments.my_submission(*key), "waiting": True}
        link = svc.assignments.unread_link(*key)
        if link and not isinstance(llm, OfflineClient):  # without an AI key there is no reason to read it
            try:
                svc.assignments.save_code(*key, link, read_link(link))
            except ValueError as e:
                svc.assignments.save_review(*key, f"Your link was submitted, but the AI could not read it.\n\n{e}", llm.name)
                return svc.assignments.my_submission(*key)
        review, engine = review_submission(svc.assignments.for_ai(a["id"]), svc.assignments.submission_text(*key), llm)
        svc.assignments.save_review(a["id"], student.student_id, review, engine)
        return svc.assignments.my_submission(a["id"], student.student_id)

    @app.get("/api/my/assignments")
    def my_assignments():
        return jsonify([a for s in svc.devices.students_on(phone())
                        for a in svc.assignments.for_student(svc.roster.courses_of(s.student_id), s.student_id)])

    @app.get("/api/my/assignments/<int:assignment_id>/file")
    def my_assignment_file(assignment_id):
        my_assignment(assignment_id)
        return stored_file(svc.assignments.file(assignment_id))

    @app.post("/api/my/assignments/<int:assignment_id>/submit")
    def submit_homework(assignment_id):
        a, s = my_assignment(assignment_id)
        f, link = request.files.get("file"), request.form.get("link", "").strip()
        if not link and (not f or not f.filename):
            abort(400, "Choose your file, or paste a GitHub link")
        try:
            if link:
                svc.assignments.submit_link(assignment_id, s.student_id, link)
            else:
                data = f.read()
                svc.assignments.submit(assignment_id, s.student_id, f.filename, extract_text(f.filename, data), data)
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, submission=run_review(a, s))

    @app.post("/api/my/assignments/<int:assignment_id>/review")
    def review_again(assignment_id):
        """Ask for the review again, e.g. after the AI was unavailable, without uploading again."""
        a, s = my_assignment(assignment_id)
        if svc.assignments.my_submission(assignment_id, s.student_id) is None:
            abort(400, "Submit your work first")
        return jsonify(ok=True, submission=run_review(a, s))

    @app.post("/api/my/assignments/<int:assignment_id>/compare")
    def compare_with_others(assignment_id):
        a, s = my_assignment(assignment_id)
        if svc.ai_must_wait():
            abort(409, "A check-in is running. Try again when it ends")
        try:
            svc.assignments.compare(assignment_id, s.student_id, svc.llm(svc.accounts.owner_of("course_id", a["course_id"])))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(ok=True, submission=svc.assignments.my_submission(assignment_id, s.student_id))

    @app.post("/api/post/<int:post_id>/upvote")
    def upvote(post_id):
        _, s = visible_lecture(svc.forum.lecture_of_post(post_id))
        return jsonify(ok=True, upvoted=svc.forum.toggle_upvote(post_id, s.student_id))
