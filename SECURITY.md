# Security

Holler lets anyone holding `HOLLER_TOKEN` run a coding agent on your server.
Treat the token like an SSH key.

## What it does

- Refuses to start with a token under 32 characters.
- Listens on localhost only by default. The AWS setup adds a public HTTPS
  address with request throttling; the server itself accepts only the proxy.
- Works only on repos listed in the config.
- Pushes only to `holler/<job>` branches, and never merges.
- Passes your words to the agent as one argument, never through a shell.
- Turns off git hooks for its own git commands.
- Leaves its own and GitHub's tokens out of the agent's environment.

## What it doesn't do

- **It is not a sandbox.** The agent runs as the same user as Holler, so a
  misled agent could still find Holler's credentials, including the GitHub
  token. Use Docker, and don't mount anything else into the container.
- **It can't tell a safe repo from a hostile one.** Agents read the code they
  work on, and text in it can steer them. Only list repos you trust.
- **It doesn't rate limit by itself.** On AWS, API Gateway does. Elsewhere, prefer
  a private network to the public internet.

## Before you rely on it

- Use a fine-grained GitHub token limited to the listed repos.
- Protect your base branches on GitHub, so nothing merges without review.
- Set a spending limit with your model provider.
- Keep the agent's allowed commands short. Anything that runs project code,
  tests included, can run whatever the agent wrote.
- Dictated tasks and agent summaries go to your ntfy server and into PRs. On
  ntfy.sh, anyone who guesses the topic name can read them, so make it long and
  random.

## Reporting a problem

Use GitHub's private vulnerability reporting on this repo, not a public issue.
