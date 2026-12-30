"""Sending an uploaded file (an assignment, a submission, a material) to a browser."""
import io

from flask import abort, request, send_file

OPENS_IN_BROWSER = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def stored_file(found: tuple[str, bytes] | None):
    """PDFs and pictures open in the browser, or are downloaded with ?download=1. Anything else is only downloaded,
    so an uploaded file never runs as a page of this site."""
    if found is None:
        abort(404, "There is no file here")
    name, data = found
    kind = OPENS_IN_BROWSER.get("." + name.lower().rpartition(".")[2])
    response = send_file(io.BytesIO(data), mimetype=kind or "application/octet-stream", download_name=name,
                         as_attachment=not kind or request.args.get("download") == "1")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-cache"  # the file may be replaced
    return response
