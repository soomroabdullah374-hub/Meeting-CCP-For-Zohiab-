"""Takes start and stop commands from Redis. It accepts nothing else (section 13)."""

from __future__ import annotations

import logging
import os
import signal
import time
from datetime import UTC, datetime

import docker
import redis
from docker.errors import DockerException

from ccp_common import messages
from ccp_common.config import ENV_NAMES

from .pods import PASS_ON, Pods

log = logging.getLogger("runner")
TOO_OLD_S = 90  # the panel has given up on this start by then


def agent_env() -> dict[str, str]:
    """Only what the agent needs. The panel's own secrets stay out."""
    names = {*ENV_NAMES, *PASS_ON}
    return {name: os.environ[name] for name in names if os.environ.get(name)}


def handle(pods: Pods, emit, message: dict) -> None:
    kind, meeting, data = message["type"], str(message["meeting_id"]), message["data"]
    if not meeting.isdigit():
        raise ValueError("bad meeting id")
    if kind == "agent.stop":
        pods.stop(meeting)
    elif kind == "agent.start":
        age = (datetime.now(UTC) - datetime.fromisoformat(message["at"])).total_seconds()
        if age > TOO_OLD_S:
            log.warning("meeting %s: dropped a start command from %ds ago", meeting, age)
            return
        try:
            pods.start(meeting, data["config"], data.get("token", ""), bool(data.get("notes_only")))
        except DockerException as exc:
            log.error("meeting %s: %s", meeting, exc)
            pods.remove(meeting)
            if not data.get("notes_only"):
                emit(meeting, "failed", "The agent's containers could not start. See the runner's log.")
    else:
        raise ValueError(f"unknown command {kind}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_timeout=10)

    def emit(meeting: str, state: str, reason: str = "") -> None:
        event = messages.envelope("agent.status", meeting, {"state": state, "reason": reason})
        r.xadd(messages.EVENTS_STREAM, messages.encode(event))

    pods = Pods(docker.from_env(timeout=60), r, emit, agent_env())
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    log.info("ready")
    last_tick = 0.0
    while running:
        try:
            try:
                r.xgroup_create(messages.RUNNER_STREAM, messages.RUNNER_GROUP, id="0", mkstream=True)
            except redis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise
            while running:
                reply = r.xreadgroup(
                    messages.RUNNER_GROUP, "runner", {messages.RUNNER_STREAM: ">"}, count=1, block=1000
                )
                for entry_id, fields in reply[0][1] if reply else []:
                    # Deleted before anything else: a start command carries the agent's token.
                    r.xack(messages.RUNNER_STREAM, messages.RUNNER_GROUP, entry_id)
                    r.xdel(messages.RUNNER_STREAM, entry_id)
                    try:
                        handle(pods, emit, messages.decode(fields))
                    except (ValueError, KeyError) as exc:
                        log.error("refused a command: %s", exc)
                if time.monotonic() - last_tick > 3:
                    pods.tick()
                    last_tick = time.monotonic()
        except redis.RedisError as exc:
            log.warning("redis: %s", exc)
            time.sleep(2)
        except DockerException as exc:
            log.error("docker: %s", exc)
            time.sleep(5)


if __name__ == "__main__":
    main()
