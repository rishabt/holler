"""End-to-end tests: real HTTP, real git, a fake agent, a fake gh and a fake ntfy."""

import base64
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from holler import config as config_module
from holler.config import Config, ConfigError, Repo
from holler.router import is_cancel, is_status, match_repos
from holler.server import App, make_server

TOKEN = "t" * 32

FAKE_AGENT = """
import os, sys, time
prompt = sys.argv[1]
task = prompt.split("Task:")[1].split("\\n")[0].split()
if "nothing" in task: print("Too unclear."); sys.exit()
if "explode" in task: sys.exit(3)
if "hang" in task: time.sleep(60)
open("env.txt", "w").write("\\n".join(os.environ))
open("prompt.txt", "w").write(prompt)
print("thinking...\\n\\nFixed the test.")
"""

FAKE_GH = """#!/bin/sh
echo "https://example.com/pr/1"
"""


def repo(name, *aliases):
    return Repo(name=name, path=Path("/x"), agent="a", aliases=aliases)


class RouterTest(unittest.TestCase):
    repos = {r.name: r for r in (repo("billing"), repo("billing-api"), repo("dashboard", "dash"))}

    def test_matching(self):
        cases = {
            "in the billing repo fix the test": ["billing"],
            "in billing API fix the test": ["billing-api"],
            "fix the dash header": ["dashboard"],
            "fix the dash board header": ["dashboard"],
            "fix the dashbord header": ["dashboard"],
            "fix the login page": [],
            "copy the dashboard link into billing": ["billing", "dashboard"],
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(match_repos(text, self.repos), expected)

    def test_commands(self):
        self.assertTrue(is_status("Agent status."))
        self.assertTrue(is_status("What\u2019s running?"))
        self.assertFalse(is_status("fix the status page in billing"))
        self.assertTrue(is_cancel("Never mind."))
        self.assertFalse(is_cancel("cancel button is broken in billing"))


class ConfigTest(unittest.TestCase):
    def test_example_config_loads(self):
        example = Path(__file__).parent.parent / "config/holler.example.toml"
        with mock.patch.dict(os.environ, {"HOLLER_TOKEN": TOKEN}):
            self.assertTrue(config_module.load(example).repos)

    def test_short_token_is_refused(self):
        example = Path(__file__).parent.parent / "config/holler.example.toml"
        with mock.patch.dict(os.environ, {"HOLLER_TOKEN": "short"}):
            with self.assertRaises(ConfigError):
                config_module.load(example)


    def test_repos_from_environment_need_no_file(self):
        env = {"HOLLER_TOKEN": TOKEN, "HOLLER_REPOS": "me/billing, me/dash.js", "HOLLER_REPO_DIR": "/r"}
        with mock.patch.dict(os.environ, env):
            loaded = config_module.load("/missing.toml")
        self.assertEqual(list(loaded.repos), ["billing", "dash.js"])
        self.assertEqual(loaded.repos["billing"].url, "https://github.com/me/billing.git")
        self.assertIn("claude", loaded.agents)

    def test_bad_repo_lists_are_refused(self):
        for value in ("billing", "me/..", "a/x,b/x", ""):
            env = {"HOLLER_TOKEN": TOKEN, "HOLLER_REPOS": value}
            with self.subTest(value), mock.patch.dict(os.environ, env):
                with self.assertRaises(ConfigError):
                    config_module.load("/missing.toml")


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = Path(self.tmp.name)

        self.git(root, "init", "-q", "--bare", "-b", "trunk", "origin.git")
        self.git(root, "clone", "-q", "origin.git", "seed")
        (root / "seed/readme").write_text("hi")
        self.git(root / "seed", "add", "-A")
        self.git(root / "seed", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "first")
        self.git(root / "seed", "push", "-q", "origin", "HEAD:trunk")

        (root / "agent.py").write_text(FAKE_AGENT)
        (root / "bin").mkdir()
        (root / "bin/gh").write_text(FAKE_GH)
        (root / "bin/gh").chmod(0o755)
        env = {"PATH": f"{root}/bin:{os.environ['PATH']}", "GH_TOKEN": "x", "HOLLER_TOKEN": TOKEN}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

        self.pushes = pushes = []

        class Ntfy(BaseHTTPRequestHandler):
            def do_POST(self):
                pushes.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        ntfy = self.serve(HTTPServer(("127.0.0.1", 0), Ntfy))
        repos = {
            n: Repo(name=n, path=root / "clones" / n, agent="fake", url=str(root / "origin.git"))
            for n in ("billing", "dashboard")
        }
        self.app = App(Config(
            token=TOKEN, repos=repos, port=0, data_dir=root / "data",
            agents={"fake": [sys.executable, str(root / "agent.py"), "{prompt}"]},
            timeout_minutes=2 / 60, ntfy_url=ntfy, ntfy_topic="topic",
        ))
        self.addCleanup(self.app.close)
        self.url = self.serve(make_server(self.app))

    def serve(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
        ).stdout

    def say(self, text, job_id="", token=TOKEN, raw=None):
        request = urllib.request.Request(
            self.url + "/say",
            data=raw or json.dumps({"text": text, "job_id": job_id}).encode(),
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def wait_push(self, count=1):
        deadline = time.time() + 15
        while len(self.pushes) < count:
            self.assertLess(time.time(), deadline, "no push arrived")
            time.sleep(0.02)
        return self.pushes[count - 1]

    def branches(self):
        return self.git(self.root / "origin.git", "branch", "--format=%(refname:short)").split()

    def test_task_becomes_pull_request(self):
        trunk_before = self.git(self.root / "origin.git", "rev-parse", "trunk")
        reply = self.say("in billing fix the $(touch pwned) webhook test")
        self.assertEqual(reply["reply"], "Started on billing. I'll ping you.")
        push = self.wait_push()
        self.assertEqual(push["title"], "billing: done")
        self.assertEqual(push["message"], "PR is ready. Fixed the test.")
        self.assertEqual(push["click"], "https://example.com/pr/1")

        branch = f"holler/{reply['job_id']}"
        self.assertIn(branch, self.branches())
        self.assertEqual(self.git(self.root / "origin.git", "rev-parse", "trunk"), trunk_before)
        files = self.git(self.root / "origin.git", "ls-tree", "--name-only", branch).split()
        self.assertNotIn("pwned", files)
        agent_env = self.git(self.root / "origin.git", "show", f"{branch}:env.txt").split()
        self.assertNotIn("GH_TOKEN", agent_env)
        self.assertNotIn("HOLLER_TOKEN", agent_env)
        self.assertEqual(list((self.root / "data/worktrees").iterdir()), [])
        self.assertIn("Last one, billing: done", self.say("agent status")["reply"])

    def test_asks_which_repo_then_starts_once(self):
        first = self.say("fix the login page")
        self.assertEqual((first["reply"], first["ask"]), ("Which repo: billing or dashboard?", "yes"))
        self.assertEqual(self.say("uh", first["job_id"])["ask"], "yes")
        self.assertEqual(self.say("dashboard", first["job_id"])["ask"], "no")
        self.assertEqual(self.wait_push()["title"], "dashboard: done")
        self.assertIn("settled", self.say("dashboard", first["job_id"])["reply"])
        self.assertEqual(len(self.branches()), 2)

    def test_cancel_question(self):
        first = self.say("fix the login page")
        self.assertEqual(self.say("never mind", first["job_id"])["reply"], "Okay, cancelled.")

    def test_failures_are_reported(self):
        self.say("explode billing")
        self.assertIn("exited with an error", self.wait_push(1)["message"])
        self.say("hang billing")
        self.assertIn("timed out", self.wait_push(2)["message"])
        self.say("do nothing in billing")
        self.assertIn("No changes made. Too unclear.", self.wait_push(3)["message"])
        self.assertEqual(self.branches(), ["trunk"])

    def test_two_jobs_at_once_on_one_repo(self):
        self.say("billing one")
        self.say("billing two")
        self.wait_push(2)
        self.assertEqual({p["title"] for p in self.pushes}, {"billing: done"})
        self.assertEqual(len(self.branches()), 3)

    def test_aws_proxy(self):
        """Run the Lambda code from the template against the real server."""
        template = (Path(__file__).parent.parent / "deploy/aws/template.yaml").read_text()
        code = template.split("ZipFile: |\n")[1].split("\n  Api:")[0]
        scope = {}
        exec(textwrap.dedent(code), scope)

        def call(body, token=TOKEN, encoded=False):
            return scope["handler"]({
                "rawPath": "/say", "body": body, "isBase64Encoded": encoded,
                "headers": {"authorization": f"Bearer {token}"},
                "requestContext": {"http": {"method": "POST"}},
            }, None)

        body = '{"text": "status"}'
        with mock.patch.dict(os.environ, {"TARGET": self.url}):
            self.assertIn("Nothing running", call(body)["body"])
            self.assertEqual(call(base64.b64encode(body.encode()).decode(), encoded=True)["statusCode"], 200)
            self.assertEqual(call(body, token="wrong")["statusCode"], 401)
        with mock.patch.dict(os.environ, {"TARGET": "http://127.0.0.1:1"}):
            self.assertEqual(call(body)["statusCode"], 502)

    def test_bad_requests(self):
        for kwargs, status in [
            ({"token": "wrong"}, 401),
            ({"raw": b"nope"}, 400),
            ({"raw": b"[1]"}, 400),
            ({"raw": b'{"text": 5}'}, 400),
            ({"raw": b"x" * 20000}, 413),
        ]:
            with self.subTest(status=status), self.assertRaises(urllib.error.HTTPError) as caught:
                self.say("billing", **kwargs)
            self.assertEqual(caught.exception.code, status)
            caught.exception.close()


if __name__ == "__main__":
    unittest.main()
