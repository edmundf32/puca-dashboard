import pytest

import heating


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0, "hm": "12:00"}
    monkeypatch.setattr(heating.time, "time", lambda: now["t"])
    monkeypatch.setattr(heating.time, "strftime", lambda fmt: now["hm"])
    return now


@pytest.fixture
def heat(tmp_path, clock):
    return heating.Heating(str(tmp_path / "heating.json"))


def test_off_until_chosen(heat):
    assert heat.relay() == {"on": False, "mode": "off"}


def test_boost_lasts_an_hour_then_follows_schedule(heat, clock):
    heat.set("boost")
    assert heat.state()["on"] and heat.state()["boost_left"] == 3600
    clock["t"] += 3601
    assert heat.relay() == {"on": False, "mode": "schedule"}


@pytest.mark.parametrize("hm,on", [("06:29", False), ("06:30", True), ("08:30", False), ("18:00", True)])
def test_schedule_edges(heat, clock, hm, on):
    heat.set("schedule")
    clock["hm"] = hm
    assert heat.state()["on"] is on


@pytest.mark.parametrize("slots", [
    "x", [{"from": "9:00", "to": "10:00"}], [{"from": "10:00", "to": "09:00"}],
    [{"from": "01:00", "to": "02:00"}] * 5,
])
def test_bad_schedules_are_refused(heat, slots):
    with pytest.raises(ValueError):
        heat.set_schedule(slots)


def test_settings_survive_a_restart(heat):
    heat.set_schedule([{"from": "17:00", "to": "18:00"}, {"from": "07:00", "to": "08:00"}])
    heat.set("schedule")
    again = heating.Heating(heat.path)
    assert again.mode == "schedule"
    assert [s["from"] for s in again.schedule] == ["07:00", "17:00"]


def test_relay_report_is_dropped_when_it_goes_quiet(heat, clock):
    heat.relay(True)
    assert heat.state()["confirmed"] is True
    clock["t"] += 31
    assert heat.state()["confirmed"] is None and not heat.state()["relay_online"]


def test_sensor_reading_reaches_the_screen(heat, clock):
    heat.relay(False, "21.5", "48.0")
    assert (heat.state()["temp"], heat.state()["humidity"]) == (21.5, 48.0)
    clock["t"] += 31
    assert heat.state()["temp"] is None


@pytest.mark.parametrize("bad", [None, "", "nan", "inf", "999"])
def test_bad_sensor_values_are_dropped(heat, bad):
    heat.relay(False, bad, bad)
    assert heat.state()["temp"] is None and heat.state()["humidity"] is None
