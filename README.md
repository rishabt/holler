# Holler

Say it to Siri, get a pull request.

> **You:** "Hey Siri, run agent"
> **Siri:** "What's the task?"
> **You:** "In billing, fix the failing webhook test"
> **Siri:** "Started on billing. I'll ping you."
> *(later)* **billing: done.** PR is ready. Fixed the test.

Holler is a small self-hosted server between an Apple Shortcut and your coding
agent. It works through AirPods, a watch, a HomePod or anything else that can
run a Shortcut or send an HTTP request. It has no Python dependencies.

## How it works

```
Siri Shortcut --POST /say--> Holler --> agent in a fresh git worktree
                                |            |
             spoken reply <-----+            +--> branch --> PR --> ntfy push
```

- **Picks the repo** from its name or aliases, allowing for dictation mistakes. If it isn't sure, Siri asks you.
- **Only pushes its own branches**, named `holler/<job>`. It never merges.
- **Works with any agent** that takes a prompt, edits files and exits. The example config uses Claude Code.

## Set up your own

Everyone runs their own copy, with their own keys. Nothing goes through a shared
server.

- **[AWS](docs/aws.md)**: fill in one form and get your own HTTPS URL. Easiest.
- **Docker anywhere**: below.

Then add [the Shortcut](docs/shortcut.md) to your iPhone and paste in your URL
and token.

### Docker

1. Run `cp .env.example .env` and fill it in. Limit the GitHub token to those repos, with read and write access to **contents** and **pull requests** only.
2. Start it:
   ```sh
   docker compose up -d --build
   curl localhost:8787/health
   ```
3. Give your phone a way in. [Tailscale](https://tailscale.com) keeps it off the public internet: install it on both devices, run `tailscale serve --bg 8787`, and use the `https://` address it prints.
4. Install [ntfy](https://ntfy.sh) on your phone and subscribe to your `NTFY_TOPIC`.

For aliases, other agents or time limits, copy `config/holler.example.toml` to
`config/holler.toml` and edit it.

### Without Docker

You need Python 3.11+, git, an authenticated `gh`, and your agent's CLI.

```sh
export HOLLER_TOKEN=$(openssl rand -hex 32) NTFY_TOPIC=your-topic
export HOLLER_REPOS=you/billing,you/dashboard
python3 -m holler
```

The agent then runs as your user, with access to everything you have. Read
[SECURITY.md](SECURITY.md) first.

## What you can say

| Say | What happens |
|---|---|
| "In billing, fix the webhook test" | Starts a job |
| "Fix the login page" | Asks which repo |
| "Status" | Lists running jobs and the last result |
| "Never mind" | Drops the question |

## Limits

- Holler can't stop a job that has started. It ends when the agent finishes or hits `timeout_minutes`.
- Restarting the server marks unfinished jobs as failed.
- A failed or timed-out job discards the agent's edits. Its output stays in `data/logs`.
- It opens PRs on GitHub only.

## API

`POST /say` with `Authorization: Bearer <token>`:

```json
{"text": "fix the login page", "job_id": ""}
```
```json
{"reply": "Which repo: billing or dashboard?", "ask": "yes", "job_id": "a1b2c3d4"}
```

When `ask` is `yes`, send the answer as `text` with the same `job_id`.

## Development

```sh
python3 -m unittest discover -s tests -t .
```

MIT licensed. Not affiliated with Apple or any agent vendor.
