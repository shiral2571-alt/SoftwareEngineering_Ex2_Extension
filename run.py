"""Start the teaching tool:  py run.py   (then open http://localhost:5000)"""
import os

from waitress import serve

from app import create_app

app = create_app(os.environ.get("DB_PATH", "teaching_tool.db"))

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", 5000))
    print(f"\n  Open:               http://localhost:{port}")
    if app.extensions["services"].accounts.unclaimed():
        print("  Your old courses:   create an account with the server PIN "
              + ("(from LECTURER_PIN)" if os.environ.get("LECTURER_PIN") else app.config["LECTURER_PIN"]))
    print(f"  Phones need HTTPS:  cloudflared tunnel --url http://localhost:{port}\n", flush=True)
    # A production server with a fixed number of threads; extra phones wait in line instead of being refused.
    # clear_untrusted_proxy_headers=False: the app reads X-Forwarded-Proto to mark the phone's cookie as Secure.
    serve(app, host=host, port=port, threads=int(os.environ.get("THREADS", 16)), connection_limit=1000, backlog=1024,
          clear_untrusted_proxy_headers=False, max_request_body_size=250 * 1024 * 1024)
