"""Starts and stops a meeting's containers. This is the only code that talks to Docker (4 and 10)."""

from __future__ import annotations

import json
import logging
import os
import time

import docker
from docker.errors import APIError, NotFound

from ccp_common import messages

log = logging.getLogger("runner")

# The runner can start these images and no others.
IMAGES = {"agent": "ccp-agent", "showcase": "ccp-showcase", "egress": "ccp-egress"}
LABEL = "ccp.meeting"
ROLE = "ccp.role"
MAX_RESTARTS = 2
START_GRACE_S = 90  # before the first heartbeat is due
STOP_GRACE_S = 150  # the agent saves the board and writes the summary before it leaves
NOTES_ONLY_S = 300

COMMON = {
    "detach": True,
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
    "read_only": True,
    "restart_policy": {"Name": "no"},
    "log_config": {"type": "json-file", "config": {"max-size": "10m", "max-file": "2"}},
}
# Settings the agent takes from the runner's own environment, which comes from .env.
PASS_ON = ("REDIS_URL", "JITSI_URL", "JITSI_XMPP_DOMAIN", "AGENT_IGNORE_TLS_ERRORS", "LOG_LEVEL")


class Pods:
    def __init__(self, client: docker.DockerClient, redis, emit, agent_env: dict[str, str], clock=time.time):
        self.docker, self.redis, self.emit = client, redis, emit
        self.agent_env, self.clock = agent_env, clock
        self.network = os.environ.get("AGENT_NETWORK", "ccp_agents")
        self.tag = os.environ.get("CCP_VERSION", "latest")

    # The runner may restart too, so what it knows about a pod is in Redis.
    def _key(self, meeting: str) -> str:
        return f"ccp:pod:{meeting}"

    def _containers(self, meeting: str | None = None) -> list:
        label = LABEL if meeting is None else f"{LABEL}={meeting}"
        return self.docker.containers.list(all=True, filters={"label": label})

    def start(self, meeting: str, config: dict, token: str, notes_only: bool = False) -> None:
        if any(c.labels.get(ROLE) == "agent" and c.status == "running" for c in self._containers(meeting)):
            log.info("meeting %s already has an agent", meeting)
            return
        self.remove(meeting)
        self.redis.hset(
            self._key(meeting), mapping={"restarts": 0, "since": self.clock(), "notes_only": int(notes_only)}
        )
        self.redis.expire(self._key(meeting), 12 * 3600)
        self.redis.delete(messages.heartbeat_key(meeting))
        env = {**self.agent_env, "MEETING_ID": meeting, "CCP_CONFIG": json.dumps(config)}
        if notes_only:
            self._run("agent", meeting, self.network, {**env, "NOTES_ONLY": "1"}, mem_limit="512m", nano_cpus=10**9)
            return
        browser = "browser" in config.get("abilities", [])
        if browser:
            self._start_showcase(meeting, config)
        agent = self._run(
            "agent",
            meeting,
            self.network,
            {**env, "CCP_TOKEN": token},
            start=not browser,
            mem_limit="2500m",
            nano_cpus=int(2.5 * 10**9),
            shm_size="1g",
            volumes={"ccp-clip-cache": {"bind": "/clip-cache", "mode": "rw"}},
        )
        if browser:
            self.docker.networks.get(self._pod_network(meeting)).connect(agent, aliases=["agent"])
            agent.start()

    def _pod_network(self, meeting: str) -> str:
        return f"ccp-pod-{meeting}"

    def _start_showcase(self, meeting: str, config: dict) -> None:
        # "internal" means that Docker gives this network no route to anywhere else.
        network = self.docker.networks.create(self._pod_network(meeting), internal=True, labels={LABEL: meeting})
        env = {
            "MEETING_ID": meeting,
            "REDIS_URL": self.agent_env["REDIS_URL"],
            "ALLOWED_SITES": json.dumps(config.get("sites", [])),
        }
        egress = self._run("egress", meeting, self.network, env, start=False, mem_limit="128m", nano_cpus=5 * 10**8)
        network.connect(egress, aliases=["egress"])
        egress.start()
        if self.agent_env.get("SHOWCASE_MODE") == "same-container":
            return
        # Its only network is the pod's, and it gets no token and no keys.
        showcase = self._run(
            "showcase", meeting, network.name, {"EGRESS_PROXY_URL": "http://egress:3128"},
            start=False, mem_limit="1500m", nano_cpus=int(1.5 * 10**9), shm_size="1g",
        )  # fmt: skip
        network.disconnect(showcase)
        network.connect(showcase, aliases=["showcase"])
        showcase.start()

    def _run(self, role: str, meeting: str, network: str, env: dict, start: bool = True, **limits):
        container = self.docker.containers.create(
            f"{IMAGES[role]}:{self.tag}",
            name=f"ccp-{role}-{meeting}",
            environment=env,
            network=network,
            labels={LABEL: meeting, ROLE: role},
            tmpfs={"/tmp": "size=512m,mode=1777"},
            init=True,
            pids_limit=1000 if role != "egress" else 100,
            **limits,
            **COMMON,
        )
        if start:
            container.start()
        return container

    def stop(self, meeting: str) -> None:
        """The panel has told the agent to leave. It gets time to save, then the pod goes."""
        if self._containers(meeting):
            self.redis.hset(self._key(meeting), "stop_by", self.clock() + STOP_GRACE_S)

    def remove(self, meeting: str) -> None:
        for container in self._containers(meeting):
            try:
                container.remove(force=True, v=True)
            except NotFound:
                pass
        for network in self.docker.networks.list(filters={"label": f"{LABEL}={meeting}"}):
            try:
                network.remove()
            except APIError as exc:
                log.warning("network %s: %s", network.name, exc)
        self.redis.delete(self._key(meeting))

    def tick(self) -> None:
        found: dict[str, dict] = {}
        for container in self._containers():
            found.setdefault(container.labels[LABEL], {})[container.labels.get(ROLE)] = container
        for meeting, pod in found.items():
            try:
                self._check(meeting, pod.get("agent"))
            except (APIError, NotFound) as exc:
                log.error("meeting %s: %s", meeting, exc)

    def _check(self, meeting: str, agent) -> None:
        if agent is None:
            log.warning("meeting %s has containers but no agent", meeting)
            return self.remove(meeting)
        known = self.redis.hgetall(self._key(meeting))
        now, stop_by = self.clock(), float(known.get("stop_by", 0))
        notes_only = known.get("notes_only") == "1"
        age = now - float(known.get("since", 0))
        if agent.status == "running":
            if stop_by:
                if now > stop_by:
                    log.warning("meeting %s: the agent took too long to leave", meeting)
                    self.remove(meeting)
                return
            if notes_only:
                if age > NOTES_ONLY_S:
                    self.remove(meeting)
                return
            if age < START_GRACE_S or self.redis.exists(messages.heartbeat_key(meeting)):
                return
            log.error("meeting %s: no heartbeat", meeting)
            agent.kill()
        elif agent.status in ("created", "restarting", "removing") and age < START_GRACE_S:
            return
        elif agent.attrs["State"].get("ExitCode") == 0 or stop_by or notes_only:
            log.info("meeting %s: the agent has left", meeting)
            return self.remove(meeting)
        self._again(meeting, agent, int(known.get("restarts", 0)))

    def _again(self, meeting: str, agent, restarts: int) -> None:
        if restarts >= MAX_RESTARTS:
            log.error("meeting %s: giving up", meeting)
            self.emit(meeting, "failed", f"The agent stopped {restarts + 1} times. The meeting carries on without it.")
            return self.remove(meeting)
        self.redis.hset(self._key(meeting), mapping={"restarts": restarts + 1, "since": self.clock()})
        self.emit(meeting, "restarting")
        log.warning("meeting %s: restart %d", meeting, restarts + 1)
        # The container keeps its settings and token. The notes so far come from Redis.
        agent.restart(timeout=1)
