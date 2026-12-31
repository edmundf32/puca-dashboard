"""Heating state: schedule / boost / off. The ESP32-C3 relay polls /api/heating/relay."""
import json
import os
import re
import threading
import time

FILE = os.path.expanduser("~/.config/puca/heating.json")
SCHEDULE = [{"from": "06:30", "to": "08:30"}, {"from": "17:00", "to": "22:30"}]


def clean(slots):
    """Check a schedule from the screen and return it sorted."""
    if not isinstance(slots, list) or len(slots) > 4:
        raise ValueError("bad schedule")
    out = []
    for s in slots:
        a, b = (s.get("from"), s.get("to")) if isinstance(s, dict) else (None, None)
        for t in (a, b):
            if not (isinstance(t, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d|24:00", t)):
                raise ValueError("bad time")
        if a >= b:
            raise ValueError("off time must be after on time")
        out.append({"from": a, "to": b})
    return sorted(out, key=lambda s: s["from"])


def reading(value, low, high):
    """A sensor value from the ESP32, or None if missing or nonsense."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


class Heating:
    def __init__(self, path=FILE):
        self.path, self.lock, self.seen = path, threading.Lock(), 0
        self.actual = None  # what the ESP32 last said its relay is set to
        self.temp = self.humidity = None  # last sensor reading from the ESP32
        self.mode, self.boost_until = "off", 0  # off until someone chooses otherwise
        self.schedule = SCHEDULE
        try:
            with open(path) as f:
                d = json.load(f)
            self.mode, self.boost_until = d["mode"], d["boost_until"]
            self.schedule = clean(d.get("schedule", SCHEDULE))
        except (OSError, ValueError, KeyError):
            pass

    def _expire(self):
        if self.mode == "boost" and time.time() >= self.boost_until:
            self.mode = "schedule"

    def _on(self):
        self._expire()
        now = time.strftime("%H:%M")
        return self.mode == "boost" or (
            self.mode == "schedule" and any(s["from"] <= now < s["to"] for s in self.schedule))

    def set(self, mode):
        if mode not in ("schedule", "boost", "off"):
            raise ValueError("bad mode")
        with self.lock:
            self.mode = mode
            self.boost_until = time.time() + 3600 if mode == "boost" else 0
            self._save()

    def set_schedule(self, slots):
        slots = clean(slots)
        with self.lock:
            self.schedule = slots
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            json.dump({"mode": self.mode, "boost_until": self.boost_until,
                       "schedule": self.schedule}, f)

    def relay(self, actual=None, temp=None, humidity=None):
        with self.lock:
            self.seen = time.time()
            self.actual = actual
            self.temp = reading(temp, -40, 80)  # DHT22 limits
            self.humidity = reading(humidity, 0, 100)
            on = self._on()  # also expires a finished boost
            return {"on": on, "mode": self.mode}

    def state(self):
        with self.lock:
            on = self._on()
            online = time.time() - self.seen < 30
            return {"mode": self.mode, "on": on, "schedule": self.schedule,
                    "confirmed": self.actual if online else None,
                    "temp": self.temp if online else None,
                    "humidity": self.humidity if online else None,
                    "boost_left": max(0, int(self.boost_until - time.time())),
                    "relay_online": online}
