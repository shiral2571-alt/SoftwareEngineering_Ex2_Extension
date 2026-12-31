"""Web-based teaching tool — Flask application factory.

Routes are thin (routes_account.py, routes_student.py, routes_lecturer.py): they read the request, call a service class and
return JSON/HTML. All decisions live in the service classes, which is what the unit tests exercise.
"""
import os
import secrets
from dataclasses import dataclass

from flask import Flask, jsonify

from . import db as dbmod
from .accounts import AccountService
from .app_settings import AppSettings
from .attendance import AttendanceService
from .forum import ForumService
from .homework import AssignmentService
from .identity import DeviceRegistry
from .jobs import JobRunner
from .lectures import LectureService, MaterialService
from .llm import LLMClient, LLMSettings
from .login import LoginGuard
from .polls import PollService
from .roster import CourseRoster, CourseService


@dataclass
class Services:
    """Everything the routes need, created once per app (simple dependency injection)."""
    db: dbmod.Database
    accounts: AccountService
    courses: CourseService
    roster: CourseRoster
    devices: DeviceRegistry
    lectures: LectureService
    attendance: AttendanceService
    polls: PollService
    forum: ForumService
    materials: MaterialService
    app_settings: AppSettings
    assignments: AssignmentService
    jobs: JobRunner
    login: LoginGuard
    llm_override: object = None  # tests inject a fake LLM here

    def llm_settings(self, lecturer_id: int) -> LLMSettings:
        return LLMSettings(self.db, lecturer_id)

    def llm(self, lecturer_id: int) -> LLMClient:
        """The AI that this lecturer chose, paid by their own key."""
        return self.llm_override or self.llm_settings(lecturer_id).client()

    def ai_must_wait(self) -> bool:
        """A host without threads answers one request at a time, so an AI call would hold up a whole class that is
        checking in (D-40)."""
        return not self.jobs.background and self.attendance.is_live()


def create_app(db_path: str = "teaching_tool.db", lecturer_pin: str | None = None, llm=None) -> Flask:
    app = Flask(__name__)
    app.json.sort_keys = False  # the order of the AI providers is ours, not alphabetical
    app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
    app.config["LECTURER_PIN"] = lecturer_pin or os.environ.get("LECTURER_PIN") or f"{secrets.randbelow(10**6):06d}"

    conn = dbmod.connect(db_path)
    app.secret_key = os.environ.get("SECRET_KEY") or AppSettings(conn).secret_key()
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("HTTPS_ONLY") == "1"
    roster = CourseRoster(conn)
    svc = Services(db=conn, accounts=AccountService(conn), courses=CourseService(conn), roster=roster, devices=DeviceRegistry(conn, roster),
                   lectures=LectureService(conn), attendance=AttendanceService(conn), polls=PollService(conn),
                   forum=ForumService(conn), materials=MaterialService(conn),
                   app_settings=AppSettings(conn, os.environ.get("PUBLIC_URL", "")), assignments=AssignmentService(conn),
                   jobs=JobRunner(), login=LoginGuard(app.config["LECTURER_PIN"]),
                   llm_override=llm)
    app.extensions["services"] = svc

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def json_error(e):
        return jsonify(ok=False, error=e.description), e.code

    from . import routes_account, routes_lecturer, routes_student
    routes_account.register(app, svc)
    routes_student.register(app, svc)
    routes_lecturer.register(app, svc)
    return app
