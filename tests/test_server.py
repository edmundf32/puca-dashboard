import json
import threading
import urllib.error
import urllib.request

import pytest

import puca


@pytest.fixture
def url():
    server = puca.ThreadingHTTPServer(("127.0.0.1", 0), puca.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % server.server_address[1]
    server.shutdown()
    server.server_close()


def fetch(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, data, timeout=5) as r:
        return r.read()


@pytest.fixture
def systemctl(monkeypatch):
    calls = []
    monkeypatch.setattr(puca, "soloist", lambda *a: calls.append(a))
    return calls


@pytest.fixture
def lights(monkeypatch):
    sent = []
    monkeypatch.setattr(puca, "coap", lambda *a: sent.append(a))
    store = puca.Store()
    base = {"reachable": True, "on": False, "level": 0, "tunable": False, "hex": None}
    store.lights = {1: dict(base, id=1, name="lamp", kind="bulb"),
                    2: dict(base, id=2, name="plug", kind="outlet"),
                    3: dict(base, id=3, name="gone", kind="bulb", reachable=False)}
    store.groups = {9: {"id": 9, "name": "kitchen", "members": [1, 3]}}
    monkeypatch.setattr(puca, "store", store)
    return sent


def test_dashboard_is_served_but_other_files_are_not(url):
    assert b"<title>" in fetch(url + "/")
    for path in ("/server/puca.py", "/.gitignore", "/../env"):
        with pytest.raises(urllib.error.HTTPError) as e:
            fetch(url + path)
        assert e.value.code == 404


def test_rooms_and_loose_lights(url, lights):
    rooms = json.loads(fetch(url + "/api/lights"))["rooms"]
    assert [(r["name"], r["total"], r["offline"]) for r in rooms] == [("Kitchen", 2, 1), ("Plug", 1, 0)]


def test_dimming_a_room_skips_unreachable_bulbs(url, lights):
    fetch(url + "/api/set", {"kind": "group", "id": 9, "level": 50})
    assert lights == [("put", "15004/9", {"5712": 5, "5850": 1, "5851": 127})]
    assert puca.store.lights[1]["on"] and not puca.store.lights[3]["on"]


def test_restart_without_a_saved_login(url, systemctl):
    assert json.loads(fetch(url + "/api/spotify/restart", {})) == {"ok": True, "restored": False}
    assert systemctl == [("--no-block", "restart")]


def test_saved_login_is_restored(tmp_path, monkeypatch, systemctl):
    session, mine = tmp_path / "session", tmp_path / "mine"
    session.mkdir()
    monkeypatch.setattr(puca, "SESSION", str(session))
    monkeypatch.setattr(puca, "MINE", str(mine))
    monkeypatch.setattr(puca.spotify, "device", lambda: {"id": "p1"})
    (session / "login").write_text("ours")
    puca.save_login()
    (session / "login").write_text("someone else")
    assert puca.take_back_player() is True
    assert (session / "login").read_text() == "ours"
    assert systemctl == [("stop",), ("--no-block", "start")]
