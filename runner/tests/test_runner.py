from datetime import UTC, datetime, timedelta

import fakeredis
import pytest

from ccp_common import messages
from ccp_runner import main, pods
from ccp_runner.pods import LABEL, ROLE, Pods

CONFIG = {"abilities": ["speak"], "sites": []}
WITH_BROWSER = {"abilities": ["speak", "browser"], "sites": [{"host": "example.com", "port": 443}]}


class Container:
    def __init__(self, world, image, name, network, labels, **options):
        self.world, self.image, self.name, self.labels, self.options = world, image, name, labels, options
        self.networks, self.status, self.attrs, self.starts = [network], "created", {"State": {"ExitCode": 0}}, 0

    def start(self):
        self.status, self.starts = "running", self.starts + 1

    def restart(self, timeout):
        self.start()

    def kill(self):
        self.crash(137)

    def crash(self, code=1):
        self.status, self.attrs = "exited", {"State": {"ExitCode": code}}

    def remove(self, **_):
        self.world.all.remove(self)


class Network:
    def __init__(self, world, name, internal=False, labels=None):
        self.world, self.name, self.internal, self.labels = world, name, internal, labels or {}

    def connect(self, container, aliases=()):
        container.networks.append(self.name)

    def disconnect(self, container):
        container.networks.remove(self.name)

    def remove(self):
        self.world.nets.remove(self)


class FakeDocker:
    def __init__(self):
        self.all, self.nets = [], []
        self.containers = self.networks = self

    def create(self, name_or_image, **kw):
        if "internal" in kw:
            self.nets.append(Network(self, name_or_image, **kw))
            return self.nets[-1]
        self.all.append(Container(self, name_or_image, **kw))
        return self.all[-1]

    def get(self, name):
        return next(n for n in self.nets if n.name == name)

    def list(self, all=False, filters=None):
        key, _, value = filters["label"].partition("=")
        things = self.all if all else self.nets
        return [t for t in things if key in t.labels and (not value or t.labels[key] == value)]


@pytest.fixture
def world():
    class World:
        docker, redis, events, now = FakeDocker(), fakeredis.FakeRedis(decode_responses=True), [], 1000.0

    w = World()
    env = {"REDIS_URL": "redis://x", "GEMINI_API_KEY": "key"}
    w.pods = Pods(w.docker, w.redis, lambda *a: w.events.append(a), env, clock=lambda: w.now)
    w.role = lambda role: next((c for c in w.docker.all if c.labels[ROLE] == role), None)
    return w


def test_without_the_browser_only_the_agent_runs(world):
    world.pods.start("7", CONFIG, "TOKEN")
    (agent,) = world.docker.all
    assert agent.image == "ccp-agent:latest" and agent.status == "running" and not world.docker.nets
    assert agent.options["environment"]["CCP_TOKEN"] == "TOKEN"


def test_showcase_is_isolated(world):
    world.pods.start("7", WITH_BROWSER, "TOKEN")
    agent, showcase, egress = (world.role(r) for r in ("agent", "showcase", "egress"))
    assert showcase.networks == ["ccp-pod-7"] and world.docker.nets[0].internal is True
    assert set(egress.networks) == set(agent.networks) == {"ccp_agents", "ccp-pod-7"}
    for other in (showcase, egress):
        text = str(other.options["environment"])
        assert "TOKEN" not in text and "GEMINI" not in text
    for c in world.docker.all:
        assert c.options["cap_drop"] == ["ALL"] and c.options["read_only"] and c.options["mem_limit"]
        assert "docker.sock" not in str(c.options) and c.status == "running"


def test_a_second_start_changes_nothing(world):
    world.pods.start("7", CONFIG, "A")
    world.pods.start("7", CONFIG, "B")
    assert len(world.docker.all) == 1 and world.role("agent").options["environment"]["CCP_TOKEN"] == "A"


def test_a_crashed_agent_restarts_twice_then_fails(world):
    world.pods.start("7", WITH_BROWSER, "T")
    for _ in range(2):
        world.role("agent").crash()
        world.pods.tick()
        assert world.role("agent").status == "running"
    world.role("agent").crash()
    world.pods.tick()
    assert [e[1] for e in world.events] == ["restarting", "restarting", "failed"]
    assert not world.docker.all and not world.docker.nets


def test_a_silent_agent_counts_as_crashed(world):
    world.pods.start("7", CONFIG, "T")
    world.now += 60
    world.pods.tick()
    assert not world.events
    world.now += 60
    world.redis.set(messages.heartbeat_key("7"), "1")
    world.pods.tick()
    assert not world.events
    world.redis.delete(messages.heartbeat_key("7"))
    world.pods.tick()
    assert world.events == [("7", "restarting")] and world.role("agent").status == "running"


def test_a_clean_exit_removes_the_pod(world):
    world.pods.start("7", WITH_BROWSER, "T")
    world.role("agent").crash(0)
    world.pods.tick()
    assert not world.docker.all and not world.docker.nets and not world.events


def test_stop_gives_time_for_the_summary(world):
    world.pods.start("7", CONFIG, "T")
    world.pods.stop("7")
    world.now += 100
    world.pods.tick()
    assert world.role("agent")
    world.now += 60
    world.pods.tick()
    assert not world.docker.all


def test_leftovers_without_an_agent_are_removed(world):
    world.docker.create("ccp-showcase", name="x", network="n", labels={LABEL: "9", ROLE: "showcase"})
    world.pods.tick()
    assert not world.docker.all


def test_notes_only_has_no_token(world):
    world.pods.start("7", WITH_BROWSER, "", notes_only=True)
    (agent,) = world.docker.all
    assert "CCP_TOKEN" not in agent.options["environment"]


def test_only_start_and_stop_are_accepted(world):
    emit = lambda *a: world.events.append(a)  # noqa: E731
    start = messages.envelope("agent.start", 7, {"config": CONFIG, "token": "T"})
    main.handle(world.pods, emit, start)
    assert world.role("agent")
    for kind, meeting in (("agent.exec", 7), ("agent.start", "../x"), ("agent.say", 7)):
        with pytest.raises(ValueError):
            main.handle(world.pods, emit, messages.envelope(kind, meeting, {"config": CONFIG}))


def test_an_old_start_is_dropped(world):
    old = messages.envelope("agent.start", 7, {"config": CONFIG, "token": "T"})
    old["at"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    main.handle(world.pods, None, old)
    assert not world.docker.all


def test_the_panels_secrets_stay_out(monkeypatch):
    monkeypatch.setenv("JWT_APP_SECRET", "x")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "x")
    monkeypatch.setenv("AZURE_SPEECH_KEY", "yes")
    env = main.agent_env()
    assert env["AZURE_SPEECH_KEY"] == "yes" and not {"JWT_APP_SECRET", "DJANGO_SECRET_KEY"} & env.keys()


def test_images_are_fixed():
    assert set(pods.IMAGES.values()) == {"ccp-agent", "ccp-showcase", "ccp-egress"}
