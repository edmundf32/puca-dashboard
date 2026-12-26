"""Heating state: schedule / boost / off. The ESP32-C3 relay polls /api/heating/relay."""
import json
import os
import threading
import time

FILE = os.path.expanduser("~/.config/puca/heating.json")
SCHEDULE = [{"from": "06:30", "to": "08:30"}, {"from": "17:00", "to": "22:30"}]


class Heating:
    def __init__(self, path=FILE):
        self.path, self.lock, self.seen = path, threading.Lock(), 0
        self.mode, self.boost_until = "off", 0  # off until someone chooses otherwise
        try:
            with open(path) as f:
                d = json.load(f)
            self.mode, self.boost_until = d["mode"], d["boost_until"]
        except (OSError, ValueError, KeyError):
            pass

    def _expire(self):
        if self.mode == "boost" and time.time() >= self.boost_until:
            self.mode = "schedule"

    def _on(self):
        self._expire()
        now = time.strftime("%H:%M")
        return self.mode == "boost" or (
            self.mode == "schedule" and any(s["from"] <= now < s["to"] for s in SCHEDULE))

    def set(self, mode):
        if mode not in ("schedule", "boost", "off"):
            raise ValueError("bad mode")
        with self.lock:
            self.mode = mode
            self.boost_until = time.time() + 3600 if mode == "boost" else 0
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as f:
                json.dump({"mode": self.mode, "boost_until": self.boost_until}, f)

    def relay(self):
        with self.lock:
            self.seen = time.time()
            on = self._on()  # also expires a finished boost
            return {"on": on, "mode": self.mode}

    def state(self):
        with self.lock:
            on = self._on()
            return {"mode": self.mode, "on": on, "schedule": SCHEDULE,
                    "boost_left": max(0, int(self.boost_until - time.time())),
                    "relay_online": time.time() - self.seen < 30}
