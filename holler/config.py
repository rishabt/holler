"""Load and validate holler.toml. Secrets come from the environment only."""

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MIN_TOKEN_LENGTH = 32

# Used when the config file doesn't define any agents.
DEFAULT_AGENTS = {
    "claude": {
        "command": [
            "claude", "-p", "{prompt}",
            "--permission-mode", "acceptEdits",
            "--allowedTools",
            "Bash(npm test:*),Bash(pytest:*),Bash(git diff:*),Bash(git log:*)",
        ]
    }
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Repo:
    name: str
    path: Path
    agent: str
    base: str | None = None  # None: the repo's default branch
    url: str | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    token: str
    repos: dict[str, Repo]
    agents: dict[str, list[str]]
    host: str = "127.0.0.1"
    port: int = 8787
    data_dir: Path = Path("data")
    max_parallel: int = 2
    timeout_minutes: float = 30
    ntfy_url: str = "https://ntfy.sh"
    ntfy_topic: str | None = None
    ntfy_token: str | None = field(default=None, repr=False)


def load(path: str | Path) -> Config:
    quick_repos = os.environ.get("HOLLER_REPOS", "")
    try:
        raw = tomllib.loads(Path(path).read_text())
    except FileNotFoundError:
        if not quick_repos:
            raise ConfigError(f"Set HOLLER_REPOS, or create a config file at {path}.")
        raw = {}
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}")

    token = os.environ.get("HOLLER_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH:
        raise ConfigError(
            f"HOLLER_TOKEN must be at least {MIN_TOKEN_LENGTH} characters. "
            "Make one with: openssl rand -hex 32"
        )

    agents = {}
    for name, entry in (raw.get("agents") or DEFAULT_AGENTS).items():
        command = entry.get("command")
        if not isinstance(command, list) or "{prompt}" not in command:
            raise ConfigError(
                f'agents.{name}.command must be a list with "{{prompt}}" as one item'
            )
        agents[name] = command

    server = raw.get("server", {})
    ntfy = raw.get("ntfy", {})
    data_dir = Path(
        os.environ.get("HOLLER_DATA", server.get("data_dir", "data"))
    ).expanduser().resolve()

    default_agent = next(iter(agents))
    repos = {}
    for name, entry in raw.get("repos", {}).items():
        agent = entry.get("agent", default_agent)
        if agent not in agents:
            raise ConfigError(f"repos.{name} uses unknown agent '{agent}'")
        if "path" not in entry:
            raise ConfigError(f"repos.{name} needs a path")
        repos[name] = Repo(
            name=name,
            path=Path(entry["path"]).expanduser().resolve(),
            agent=agent,
            base=entry.get("base"),
            url=entry.get("url"),
            aliases=tuple(entry.get("aliases", [])),
        )
    repo_dir = Path(os.environ.get("HOLLER_REPO_DIR", data_dir / "repos"))
    for full_name in filter(None, (r.strip() for r in quick_repos.split(","))):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", full_name):
            raise ConfigError(f"HOLLER_REPOS: '{full_name}' should look like owner/repo")
        name = full_name.split("/")[1]
        if name in (".", ".."):
            raise ConfigError(f"HOLLER_REPOS: '{full_name}' is not a repo")
        if name in repos:
            if repos[name].url == f"https://github.com/{full_name}.git":
                continue  # the config file has more detail, so it wins
            raise ConfigError(f"Two repos are called '{name}'. Rename one in the config file.")
        repos[name] = Repo(
            name=name,
            path=repo_dir / name,
            agent=default_agent,
            url=f"https://github.com/{full_name}.git",
        )
    if not repos:
        raise ConfigError("Set HOLLER_REPOS, or add a [repos.<name>] section.")

    return Config(
        token=token,
        repos=repos,
        agents=agents,
        host=os.environ.get("HOLLER_HOST", server.get("host", "127.0.0.1")),
        port=int(server.get("port", 8787)),
        data_dir=data_dir,
        max_parallel=int(server.get("max_parallel", 2)),
        timeout_minutes=float(server.get("timeout_minutes", 30)),
        ntfy_url=ntfy.get("url", "https://ntfy.sh").rstrip("/"),
        ntfy_topic=os.environ.get("NTFY_TOPIC") or ntfy.get("topic"),
        ntfy_token=os.environ.get("NTFY_TOKEN"),
    )
