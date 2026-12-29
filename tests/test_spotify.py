import pytest

from spotify import Spotify


class Fake(Spotify):
    def __init__(self, replies=None):
        super().__init__("cid", "Puca", 8321)
        self.tok = {"refresh": "r"}
        self.replies, self.calls = replies or {}, []

    def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        return self.replies.get(path)


PUCA = {"/me/player/devices": {"devices": [{"name": "Puca", "id": "p1"}]}}


def test_not_configured_and_not_signed_in():
    s = Spotify("", "Puca", 8321)
    s.tok = {}
    assert s.state() == {"configured": False}
    s.client_id = "cid"
    assert s.state() == {"configured": True, "authorized": False}


def test_offline_when_player_is_not_listed():
    assert Fake({"/me/player/devices": {"devices": []}}).state()["online"] is False
    assert Fake(PUCA).state()["online"] is True


def test_play_starts_the_list_at_the_tapped_track():
    s = Fake(PUCA)
    s.command("play", {"context": "spotify:playlist:a", "uri": "spotify:track:b"})
    assert s.calls[-1] == ("PUT", "/me/player/play", {"device_id": "p1"},
                           {"context_uri": "spotify:playlist:a", "offset": {"uri": "spotify:track:b"}})


def test_play_when_offline_says_so():
    with pytest.raises(RuntimeError, match="offline"):
        Fake().command("play", {})


def test_volume_is_limited():
    s = Fake()
    s.command("volume", {"value": 250})
    assert s.calls[-1][2] == {"volume_percent": 100}


@pytest.mark.parametrize("uri", ["", "spotify:artist:abc", "spotify:album:../me"])
def test_track_list_refuses_odd_addresses(uri):
    with pytest.raises(ValueError):
        Fake().tracks(uri)
