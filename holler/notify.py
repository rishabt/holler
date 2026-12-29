"""Push notifications through ntfy (ntfy.sh or self-hosted)."""

import json
import logging
import urllib.request

from .config import Config

log = logging.getLogger("holler")


def send(config: Config, title: str, message: str, link: str | None = None) -> None:
    """Best effort: a failed push is logged and never fails the job."""
    log.info("%s: %s %s", title, message, link or "")
    if not config.ntfy_topic:
        return
    payload = {"topic": config.ntfy_topic, "title": title, "message": message}
    if link:
        payload["click"] = link
    headers = {"Content-Type": "application/json"}
    if config.ntfy_token:
        headers["Authorization"] = f"Bearer {config.ntfy_token}"
    request = urllib.request.Request(
        config.ntfy_url, data=json.dumps(payload).encode(), headers=headers
    )
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except (OSError, ValueError) as e:
        log.warning("Push failed: %s", e)
