"""The home page, signing up and signing in, and the lecturer's own account."""
from functools import wraps

from flask import abort, g, jsonify, render_template, request, session

from .login import AttemptLimiter
from .routes_student import DEVICE_COOKIE


def current_lecturer(svc):
    if "lecturer" not in g:
        g.lecturer = svc.accounts.signed_in(session.get("lecturer_id"), session.get("lecturer_key"))
    return g.lecturer


def lecturer_guard(svc):
    """The decorator of every lecturer route: signed in, and owner of whatever the address points to (D-29)."""
    def lecturer_only(f):
        @wraps(f)
        def wrapper(**ids):
            me = current_lecturer(svc)
            if me is None:
                abort(401, "Sign in first")
            for kind, value in ids.items():
                owner = svc.jobs.owner_of(value) if kind == "job_id" else svc.accounts.owner_of(kind, value)
                if owner != me["id"]:
                    abort(404, "Not found")  # the same answer for "not yours" and "doesn't exist"
            return f(**ids)
        return wrapper
    return lecturer_only


def register(app, svc):
    lecturer_only = lecturer_guard(svc)
    logins, signups = AttemptLimiter(5, 60), AttemptLimiter(30, 60)

    def fields(*names):
        d = request.get_json(force=True, silent=True)
        d = d if isinstance(d, dict) else {}
        return [str(d.get(n) or "") for n in names]

    def sign_in(lecturer_id):
        account = svc.accounts.get(lecturer_id)
        session.permanent = True
        session["lecturer_id"], session["lecturer_key"] = account["id"], account["session_key"]
        return jsonify(ok=True)

    @app.get("/")
    def home_page():
        """Phones that already joined a class get the class app; everyone else gets the product's home page."""
        if svc.devices.students_on(request.cookies.get(DEVICE_COOKIE)):
            return render_template("student.html")
        return render_template("landing.html", lecturer=current_lecturer(svc))

    @app.post("/api/auth/signup")
    def sign_up():
        name, email, password, pin = fields("name", "email", "password", "pin")
        if not signups.allow("all"):
            abort(429, "Many people are signing up right now. Try again in a minute")
        old_courses = None
        if pin:
            result = svc.login.try_pin(pin)
            if result != "ok":
                abort(400, "Wrong server PIN" if result == "wrong" else "Too many wrong PINs. Wait a minute and try again")
            old_courses = svc.accounts.unclaimed()
        try:
            return sign_in(svc.accounts.sign_up(name, email, password, old_courses))
        except ValueError as e:
            abort(400, str(e))

    @app.post("/api/auth/login")
    def log_in():
        email, password = fields("email", "password")
        key = email.strip().lower()[:200]
        if not logins.allow(key):
            abort(429, "Too many attempts for this account. Wait a minute and try again")
        account = svc.accounts.check(email, password)
        if account is None:
            abort(401, "Wrong email or password")
        logins.succeeded(key)
        return sign_in(account["id"])

    @app.post("/api/auth/logout")
    def log_out():
        session.pop("lecturer_id", None)
        session.pop("lecturer_key", None)
        return jsonify(ok=True)

    def confirm_password(password):
        key = "confirm:" + g.lecturer["email"]
        if not logins.allow(key):
            abort(429, "Too many attempts. Wait a minute and try again")
        if svc.accounts.check(g.lecturer["email"], password) is None:
            abort(400, "The current password is wrong")
        logins.succeeded(key)

    @app.post("/api/l/account/password")
    @lecturer_only
    def change_password():
        old, new = fields("old", "new")
        confirm_password(old)
        try:
            svc.accounts.set_password(g.lecturer["email"], new)
        except ValueError as e:
            abort(400, str(e))
        return sign_in(g.lecturer["id"])  # this browser stays signed in; the others don't

    @app.post("/api/l/account/delete")
    @lecturer_only
    def delete_account():
        confirm_password(*fields("password"))
        svc.accounts.delete_account(g.lecturer["id"])
        return log_out()
