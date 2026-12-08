"""Morning posts: retries when the network is bad, without posting twice."""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from snowbot.post_retry import post_image_with_retries


class FakeClient:
    """Each step can be told to fail; send_image can 'succeed' but still raise (a timeout)."""

    def __init__(self, world):
        self.world = world

    def login(self, handle, password):
        if self.world["login_fails"]:
            self.world["login_fails"] -= 1
            raise ConnectionError("Temporary failure in name resolution")

    def get_author_feed(self, actor, limit):
        return SimpleNamespace(feed=[SimpleNamespace(post=p) for p in self.world["posts"]])

    def send_image(self, text, image, image_alt, image_aspect_ratio):
        if self.world["send_fails"]:
            self.world["send_fails"] -= 1
            raise TimeoutError("upload timed out")
        uri = f"at://post/{len(self.world['posts'])}"
        self.world["posts"].append(SimpleNamespace(
            uri=uri, record=SimpleNamespace(
                text=text, created_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))))
        if self.world["timeout_after_send"]:
            self.world["timeout_after_send"] -= 1
            raise TimeoutError("read timed out")       # Bluesky got it, we didn't hear back
        return SimpleNamespace(uri=uri)


def _world(**kw):
    w = {"login_fails": 0, "send_fails": 0, "timeout_after_send": 0, "posts": []}
    w.update(kw)
    return w


def _post(world, waits=(60, 120, 300)):
    slept, logs = [], []
    uri = post_image_with_retries("bot", "pw", "Snow!", b"png", "alt", (1600, 900), waits=waits,
                                  log=logs.append, sleep=slept.append,
                                  client_factory=lambda: FakeClient(world))
    return uri, slept, logs


def test_posts_on_first_try_without_waiting():
    world = _world()
    uri, slept, _ = _post(world)
    assert uri == "at://post/0" and slept == [] and len(world["posts"]) == 1


def test_retries_through_a_network_outage():
    world = _world(login_fails=2, send_fails=1)
    uri, slept, logs = _post(world)
    assert len(world["posts"]) == 1 and uri == "at://post/0"
    assert slept == [60, 120, 300]
    assert sum("failed" in l for l in logs) == 3


def test_timeout_after_bluesky_accepted_does_not_post_twice():
    world = _world(timeout_after_send=1)
    uri, slept, logs = _post(world)
    assert len(world["posts"]) == 1 and uri == "at://post/0"
    assert any("went through" in l for l in logs)


def test_an_old_post_with_the_same_text_does_not_count():
    world = _world(login_fails=1)
    world["posts"].append(SimpleNamespace(uri="at://old", record=SimpleNamespace(
        text="Snow!", created_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())))
    uri, _, _ = _post(world)
    assert uri != "at://old" and len(world["posts"]) == 2


def test_gives_up_after_the_last_retry():
    world = _world(login_fails=99)
    with pytest.raises(RuntimeError, match="Gave up after 4 attempts"):
        _post(world)
    assert world["posts"] == []


def _resort_script():
    path = Path(__file__).parent.parent / "scripts" / "post_resort_summary.py"
    spec = importlib.util.spec_from_file_location("post_resort_summary", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resort_feeds_that_return_nothing_are_fetched_again(monkeypatch):
    mod = _resort_script()
    calls = {"n": 0}

    class FlakyFeeds:
        def fetch(self, name, state):
            calls["n"] += 1
            return None if name == "Snowbird" and calls["n"] < 4 else f"report {name}"

        def fetch_lift_trail(self, name, state):
            return None

    monkeypatch.setattr(mod, "ResortFeedClient", FlakyFeeds)
    monkeypatch.setattr(mod, "fetch_all", lambda client: {
        k: (client.fetch(*k), client.fetch_lift_trail(*k)) for k in mod.FEEDS_FOR_TEST})
    monkeypatch.setattr(mod, "FEEDS_FOR_TEST", [("Copper Mountain", "CO"), ("Snowbird", "UT")], raising=False)
    slept = []
    reports = mod.fetch_with_retries(waits=(60, 180, 300), sleep=slept.append)
    assert reports[("Snowbird", "UT")][0] == "report Snowbird"
    assert slept == [60, 180]
