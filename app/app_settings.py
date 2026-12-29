"""General app settings kept on the server (separate from the AI settings in llm.py).

Public address for phones (SRS FR-4.6a, D-21): the HTTPS address that phones can reach (e.g. the
Cloudflare tunnel). Every QR code uses it, so the lecturer's laptop can keep using `localhost` —
even on a network where the laptop itself cannot open the tunnel address. An address given to the server
(PUBLIC_URL, e.g. by the start script or the cloud host) is used for everyone; otherwise each lecturer sets their
own, so nobody can send another lecturer's students to a different site (D-29).
"""
import secrets
import sqlite3
from urllib.parse import urlparse


def clean_url(url: str) -> str:
    """Keep just the origin (https://host). Phones need HTTPS for the microphone."""
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Use the https:// address that phones can open (e.g. the tunnel link)")
    return f"https://{parsed.netloc}"


class AppSettings:
    def __init__(self, db: sqlite3.Connection, server_url: str = ""):
        self.db, self.server_url = db, clean_url(server_url)

    def secret_key(self) -> str:
        """Signs the login cookies. Kept in the database, so a restart does not log the lecturer out."""
        self.db.execute("INSERT OR IGNORE INTO settings(key, value) VALUES ('secret_key', ?)", (secrets.token_hex(32),))
        return self.db.execute("SELECT value FROM settings WHERE key = 'secret_key'").fetchone()["value"]

    def public_url(self, lecturer_id: int) -> str:
        if self.server_url:
            return self.server_url
        r = self.db.execute("SELECT value FROM settings WHERE key = ?", (f"lecturer/{lecturer_id}/public_url",)).fetchone()
        return r["value"] if r else ""

    def set_public_url(self, lecturer_id: int, url: str) -> str:
        """Empty clears it."""
        url = clean_url(url)
        self.db.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (f"lecturer/{lecturer_id}/public_url", url))
        return url
