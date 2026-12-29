"""HTTP endpoint the Siri Shortcut talks to.

POST /say  {"text": "...", "job_id": "optional, when answering a question"}
        -> {"reply": "spoken by Siri", "ask": "yes" | "no", "job_id": "..."}
"""

import hmac
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config as config_module
from . import router
from .config import Config
from .runner import Runner
from .store import Store

log = logging.getLogger("holler")

MAX_BODY = 16 * 1024


class App:
    def __init__(self, config: Config):
        self.config = config
        self.store = Store(config.data_dir / "jobs.db")
        self.runner = Runner(config, self.store)

    def say(self, text: str, job_id: str = "") -> dict:
        text = text.strip()
        if not text:
            return _reply("I didn't catch that.")
        if job_id:
            return self._answer(text, job_id)
        if router.is_status(text):
            return _reply(self._status())
        if router.is_cancel(text):
            return _reply("Okay, nothing started.")

        matches = router.match_repos(text, self.config.repos)
        if not matches and len(self.config.repos) == 1:
            matches = list(self.config.repos)
        if len(matches) == 1:
            new_id = self.store.create(text, "queued", matches[0])
            return self._start(new_id, matches[0])
        new_id = self.store.create(text, "waiting")
        return _reply(self._which(matches), ask=True, job_id=new_id)

    def _answer(self, text: str, job_id: str) -> dict:
        job = self.store.get(job_id)
        if job is None or job["state"] != "waiting":
            return _reply("That question has already been settled.")
        if router.is_cancel(text):
            self.store.update(job_id, state="cancelled")
            return _reply("Okay, cancelled.")
        matches = router.match_repos(text, self.config.repos)
        if len(matches) != 1:
            return _reply(self._which(matches), ask=True, job_id=job_id)
        if not self.store.claim_waiting(job_id, matches[0]):
            return _reply("That one has already started.")
        return self._start(job_id, matches[0])

    def _start(self, job_id: str, repo: str) -> dict:
        self.runner.submit(job_id)
        return _reply(f"Started on {repo}. I'll ping you.", job_id=job_id)

    def _which(self, matches: list[str]) -> str:
        return f"Which repo: {_join(matches or list(self.config.repos), 'or')}?"

    def _status(self) -> str:
        active = self.store.active()
        parts = []
        if active:
            noun = "job" if len(active) == 1 else "jobs"
            parts.append(f"{len(active)} {noun} going, on {_join([j['repo'] for j in active], 'and')}.")
        else:
            parts.append("Nothing running.")
        if last := self.store.last_finished():
            parts.append(f"Last one, {last['repo']}: {last['state']}. {last['detail']}")
        return " ".join(parts)

    def close(self) -> None:
        self.runner.shutdown()
        self.store.close()


def _reply(text: str, ask: bool = False, job_id: str = "") -> dict:
    # "yes"/"no" because text is simpler to compare in a Shortcut than a boolean.
    return {"reply": text, "ask": "yes" if ask else "no", "job_id": job_id}


def _join(items: list[str], word: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def make_server(app: App) -> ThreadingHTTPServer:
    expected = f"Bearer {app.config.token}".encode()

    class Handler(BaseHTTPRequestHandler):
        timeout = 15  # drop connections that stall

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"ok": True})
            else:
                self._send(404, {"reply": "Not found."})

        def do_POST(self):
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, expected):
                return self._send(401, {"reply": "Wrong token.", "ask": "no"})
            if self.path != "/say":
                return self._send(404, {"reply": "Not found.", "ask": "no"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY:
                return self._send(413, {"reply": "Bad request size.", "ask": "no"})
            try:
                body = json.loads(self.rfile.read(length))
                text, job_id = body["text"], body.get("job_id") or ""
                if not isinstance(text, str) or not isinstance(job_id, str):
                    raise TypeError
            except (ValueError, KeyError, TypeError, AttributeError):
                return self._send(400, {"reply": "Bad request.", "ask": "no"})
            try:
                self._send(200, app.say(text, job_id))
            except Exception:
                log.exception("Request failed")
                self._send(500, {"reply": "Server error, check the log.", "ask": "no"})

        def _send(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            log.info("%s %s", self.address_string(), format % args)

    return ThreadingHTTPServer((app.config.host, app.config.port), Handler)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = sys.argv[1] if len(sys.argv) > 1 else "holler.toml"
    try:
        config = config_module.load(path)
    except config_module.ConfigError as e:
        sys.exit(f"holler: {e}")
    app = App(config)
    server = make_server(app)
    log.info("Listening on %s:%s for: %s", config.host, config.port, ", ".join(config.repos))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Stopping once running jobs finish")
    finally:
        server.server_close()
        app.close()
