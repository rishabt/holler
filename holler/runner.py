"""Run one job: fresh worktree -> agent -> commit -> push branch -> open PR."""

import logging
import os
import shutil
import signal
import subprocess
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import notify
from .config import Config, Repo
from .store import Store

log = logging.getLogger("holler")

# The agent has no need for these. This is hygiene, not a sandbox: see SECURITY.md.
HIDDEN_FROM_AGENT = {"HOLLER_TOKEN", "NTFY_TOKEN", "NTFY_TOPIC", "GH_TOKEN", "GITHUB_TOKEN"}

PROMPT = """\
You are working in the git repository "{repo}". The task below was dictated by \
voice, so names may be misspelled: match them to what is actually in the code.

Task: {task}

Make the smallest change that completes the task, and run the relevant tests if \
you can. Do not commit, push or open a pull request; that happens after you exit. \
If the task is too unclear to do safely, change nothing. Finish with one or two \
plain sentences saying what you did, or why you stopped."""


class JobError(Exception):
    """A failure whose message is safe and useful to speak aloud."""


class Runner:
    def __init__(self, config: Config, store: Store):
        self.config = config
        self.store = store
        self._pool = ThreadPoolExecutor(config.max_parallel, thread_name_prefix="job")
        self._git_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

    def submit(self, job_id: str) -> None:
        self._pool.submit(self._run, job_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)

    def _run(self, job_id: str) -> None:
        job = self.store.get(job_id)
        repo = self.config.repos[job["repo"]]
        self.store.update(job_id, state="running")
        try:
            summary, link = self._work(job_id, job["task"], repo)
        except JobError as e:
            self._finish(job_id, repo, "failed", str(e))
        except Exception:
            log.exception("Job %s crashed", job_id)
            self._finish(job_id, repo, "failed", "unexpected error, check the server log")
        else:
            self._finish(job_id, repo, "done", summary, link)

    def _finish(self, job_id, repo, state, detail, link=None) -> None:
        self.store.update(job_id, state=state, detail=detail)
        notify.send(self.config, f"{repo.name}: {state}", detail, link)

    def _work(self, job_id: str, task: str, repo: Repo) -> tuple[str, str | None]:
        branch = f"holler/{job_id}"
        tree = self.config.data_dir / "worktrees" / job_id
        output_log = self.config.data_dir / "logs" / f"{job_id}.log"
        output_log.parent.mkdir(parents=True, exist_ok=True)
        tree.parent.mkdir(parents=True, exist_ok=True)

        with self._git_locks[repo.name]:
            if not repo.path.exists():
                if not repo.url:
                    raise JobError("the repo folder is missing on the server")
                repo.path.parent.mkdir(parents=True, exist_ok=True)
                _git(repo.path.parent, "clone", repo.url, str(repo.path))
            base = repo.base or _default_branch(repo.path)
            _git(repo.path, "fetch", "origin", base)
            start = _git(repo.path, "rev-parse", "FETCH_HEAD")
            _git(repo.path, "worktree", "add", "-b", branch, str(tree), start)

        try:
            summary = self._run_agent(repo, task, tree, output_log)
            _git(tree, "add", "-A")
            if _git(tree, "status", "--porcelain"):
                _git(tree, "commit", "-m", _title(task), "-m", f"Started by voice. Job {job_id}.")
            if _git(tree, "rev-list", "--count", f"{start}..HEAD") == "0":
                return f"No changes made. {summary}", None
            # Explicit refspec: this can only ever create or update its own branch.
            _git(tree, "push", "origin", f"HEAD:refs/heads/{branch}")
            link = _command(
                ["gh", "pr", "create", "--base", base, "--head", branch,
                 "--title", _title(task),
                 "--body", f"**Dictated task:** {task}\n\n**Agent summary:** {summary}"],
                tree,
                f"branch {branch} is pushed, but opening the PR failed",
            ).splitlines()[-1]
            return f"PR is ready. {summary}", link
        finally:
            with self._git_locks[repo.name]:
                try:
                    _git(repo.path, "worktree", "remove", "--force", str(tree))
                except JobError:
                    shutil.rmtree(tree, ignore_errors=True)

    def _run_agent(self, repo: Repo, task: str, tree: Path, output_log: Path) -> str:
        prompt = PROMPT.format(repo=repo.name, task=task)
        command = [
            prompt if part == "{prompt}" else part
            for part in self.config.agents[repo.agent]
        ]
        env = {k: v for k, v in os.environ.items() if k not in HIDDEN_FROM_AGENT}
        try:
            process = subprocess.Popen(
                command, cwd=tree, env=env, text=True, errors="replace",
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=True,
            )
        except FileNotFoundError:
            raise JobError(f"{command[0]} is not installed on the server")
        try:
            output, _ = process.communicate(timeout=self.config.timeout_minutes * 60)
        except subprocess.TimeoutExpired:
            _kill_group(process)
            output, _ = process.communicate()
            output_log.write_text(output)
            raise JobError(f"timed out after {self.config.timeout_minutes:g} minutes")
        # Stop anything the agent left running before the tree is committed.
        _kill_group(process)
        output_log.write_text(output)
        if process.returncode != 0:
            raise JobError(f"the agent exited with an error, see log {output_log.name}")
        return _last_paragraph(output)


def _kill_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _git(cwd: Path, *args: str) -> str:
    # Hooks are off so an agent can't plant one that later runs with our credentials.
    return _command(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=holler",
         "-c", "user.email=holler@localhost", *args],
        cwd,
        f"git {args[0]} failed",
    )


def _default_branch(path: Path) -> str:
    # First line looks like: "ref: refs/heads/main\tHEAD"
    first = _git(path, "ls-remote", "--symref", "origin", "HEAD").partition("\t")[0]
    if not first.startswith("ref: refs/heads/"):
        raise JobError("couldn't tell which branch is the default")
    return first.removeprefix("ref: refs/heads/")


def _command(command: list[str], cwd: Path, failure: str) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
    try:
        result = subprocess.run(
            command, cwd=cwd, env=env, text=True, errors="replace",
            capture_output=True, stdin=subprocess.DEVNULL, timeout=300,
        )
    except FileNotFoundError:
        raise JobError(f"{failure}: {command[0]} is not installed")
    except subprocess.TimeoutExpired:
        raise JobError(f"{failure}: timed out")
    if result.returncode != 0:
        log.error("%s\n%s", failure, result.stderr.strip())
        raise JobError(failure)
    return result.stdout.strip()


def _title(task: str) -> str:
    line = " ".join(task.split())
    return line if len(line) <= 70 else line[:67].rstrip() + "..."


def _last_paragraph(output: str) -> str:
    paragraphs = [p.strip() for p in output.strip().split("\n\n") if p.strip()]
    text = " ".join(paragraphs[-1].split()) if paragraphs else "The agent gave no summary."
    return text if len(text) <= 300 else text[:297].rstrip() + "..."
