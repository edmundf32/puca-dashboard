#!/usr/bin/env python3
"""Puca local backend: serves the dashboard and talks to the IKEA Trådfri gateway.

Uses coap-client-gnutls (Debian package libcoap3-bin); the openssl build fails the
gateway's DTLS handshake. Secrets come from ~/.config/puca/.env:
  TRADFRI_HOST, TRADFRI_ID, TRADFRI_PSK
"""
import html
import json
import os
import shutil
import stat
import subprocess
import threading
import time
import wave
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from heating import Heating
from spotify import Spotify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.expanduser(os.environ.get("PUCA_ENV", "~/.config/puca/.env"))
PORT = int(os.environ.get("PUCA_PORT", "8321"))
BIND = os.environ.get("PUCA_BIND", "0.0.0.0")  # whole home network; 127.0.0.1 for Pi only
COAP = os.environ.get("PUCA_COAP", "coap-client-gnutls")
AUDIO_CARD = os.environ.get("PUCA_AUDIO_CARD", "R51PM")  # ALSA card id of the Klipsch R-51PM
CACHE = os.path.expanduser("~/.config/puca/lights.json")  # last good reading
POLL = 15          # seconds between full light refreshes
GROUP_POLL = 300   # seconds between group (room) list refreshes


def load_env(path):
    env = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env(ENV_FILE)
CALLBACK_PORT = int(os.environ.get("PUCA_SPOTIFY_CALLBACK_PORT", "8321"))  # Pi-only listener for sign-in
spotify = Spotify(ENV.get("SPOTIFY_CLIENT_ID", ""), ENV.get("SPOTIFY_DEVICE", "Puca"), CALLBACK_PORT)
coap_lock = threading.Lock()  # the gateway dislikes parallel DTLS sessions


def coap(method, path, payload=None):
    url = "coaps://%s:5684/%s" % (ENV["TRADFRI_HOST"], path)
    cmd = [COAP, "-B", "5", "-m", method, "-u", ENV["TRADFRI_ID"], "-k", ENV["TRADFRI_PSK"]]
    if payload is not None:
        cmd += ["-e", json.dumps(payload, separators=(",", ":"))]
    cmd.append(url)
    with coap_lock:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
    lines = [l for l in out.strip().splitlines() if l.strip()]
    if method == "get":
        if not lines:
            raise IOError("no response for " + path)
        return json.loads(lines[-1])
    return None


def pct(bri):
    return max(1, round(bri / 254 * 100)) if bri else 0


class Store:
    def __init__(self):
        self.lights = {}   # id -> dict
        self.groups = {}   # id -> dict
        self.all_group = None
        self.updated = 0
        self.error = None
        self.groups_at = 0
        self.lock = threading.Lock()

    def load(self):
        """Show the last saved reading until the first refresh finishes."""
        try:
            with open(CACHE) as f:
                d = json.load(f)
            lights = {int(k): v for k, v in d["lights"].items()}
            groups = {int(k): v for k, v in d["groups"].items()}
            self.lights, self.groups, self.all_group = lights, groups, d["all_group"]
        except (OSError, ValueError, KeyError):
            pass  # no cache yet, or unreadable: start empty

    def save(self):
        with self.lock:
            data = {"lights": self.lights, "groups": self.groups, "all_group": self.all_group}
            text = json.dumps(data)
        try:
            with open(CACHE + ".tmp", "w") as f:
                f.write(text)
            os.replace(CACHE + ".tmp", CACHE)
        except OSError as e:
            print("could not save light cache:", e)

    def refresh(self):
        ids = coap("get", "15001")
        lights = {}
        for i in ids:
            d = coap("get", "15001/%d" % i)
            if "3311" in d:
                kind, st = "bulb", d["3311"][0]
            elif "3312" in d:
                kind, st = "outlet", d["3312"][0]
            else:
                continue  # remotes, sensors, blinds
            lights[i] = {
                "id": i, "name": d.get("9001", "").strip(), "kind": kind,
                "on": bool(st.get("5850")), "level": pct(st.get("5851", 0)),
                "reachable": bool(d.get("9019")),
                "tunable": "5706" in st, "hex": st.get("5706"),
            }
        if time.time() - self.groups_at > GROUP_POLL or not self.groups:
            groups, all_group = {}, None
            for g in coap("get", "15004"):
                d = coap("get", "15004/%d" % g)
                members = d.get("9018", {}).get("15002", {}).get("9003", [])
                if d.get("9001") == "SuperGroup":
                    all_group = g
                    continue
                groups[g] = {"id": g, "name": d.get("9001", "").strip(), "members": members}
            self.groups_at = time.time()
        else:
            groups, all_group = self.groups, self.all_group
        with self.lock:
            self.lights, self.groups, self.all_group = lights, groups, all_group
            self.updated, self.error = time.time(), None
        self.save()

    def snapshot(self):
        with self.lock:
            rooms, grouped = [], set()
            for g in sorted(self.groups.values(), key=lambda g: g["name"].lower()):
                ms = [self.lights[m] for m in g["members"] if m in self.lights]
                grouped.update(m["id"] for m in ms)
                rooms.append(room("group", g["id"], g["name"], ms))
            for l in sorted(self.lights.values(), key=lambda l: l["name"].lower()):
                if l["id"] not in grouped:
                    rooms.append(room("light", l["id"], l["name"], [l]))
            return {"rooms": rooms, "updated": self.updated, "error": self.error}

    def apply(self, kind, ident, on=None, level=None, hex=None):
        with self.lock:
            targets = [self.lights[m] for m in self.groups[ident]["members"] if m in self.lights] \
                if kind == "group" else [self.lights[ident]]
            for l in targets:
                if not l["reachable"]:
                    continue
                if on is not None:
                    l["on"] = on
                if level is not None and l["kind"] == "bulb":
                    l["level"], l["on"] = level, True
                if hex is not None and l["tunable"]:
                    l["hex"] = hex


def room(kind, ident, name, members):
    live = [m for m in members if m["reachable"]]
    lit = [m for m in live if m["on"]]
    dim = [m["level"] for m in lit if m["kind"] == "bulb"]
    tones = [m["hex"] for m in (lit or live) if m["tunable"] and m["hex"]]
    return {
        "kind": kind, "id": ident, "name": name[:1].upper() + name[1:],
        "on": bool(lit), "level": round(sum(dim) / len(dim)) if dim else (100 if lit else 0),
        "lit": len(lit), "total": len(members), "offline": len(members) - len(live),
        "tunable": any(m["tunable"] for m in members), "hex": tones[0] if tones else None,
        "lights": [dict(m, name=m["name"][:1].upper() + m["name"][1:])
                   for m in sorted(members, key=lambda m: m["name"].lower())],
    }


store = Store()
store.load()
heating = Heating()


def poller():
    while True:
        try:
            store.refresh()
        except Exception as e:  # keep serving the last good state
            store.error = str(e)
        time.sleep(POLL)


SESSION = os.path.expanduser("~/.local/share/soloist")    # Soloist keeps its Spotify login here
MINE = os.path.expanduser("~/.config/puca/soloist-login")  # copy taken while signed in as us
player_lock = threading.Lock()


def soloist(*args):
    subprocess.run(["systemctl", "--user", *args, "soloist"], timeout=60, check=True,
                   env=dict(os.environ, XDG_RUNTIME_DIR="/run/user/%d" % os.getuid()))


def copy_session(src, dst):
    def skip(folder, names):  # sockets and pipes cannot be copied; crash dumps are not needed
        out = []
        for n in names:
            mode = os.lstat(os.path.join(folder, n)).st_mode
            if n.startswith("crash") or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                out.append(n)
        return out
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=skip)
    os.chmod(dst, 0o700)


def save_login():
    """Call only while Spotify lists Puca on our account, i.e. it is signed in as us."""
    try:
        if time.time() - os.path.getmtime(MINE + ".saved") < 86400 and os.path.isdir(MINE):
            return
    except OSError:
        pass
    with player_lock:
        copy_session(SESSION, MINE + ".new")
        if spotify.device() is None:
            return  # someone took it while we were copying
        shutil.rmtree(MINE, ignore_errors=True)
        os.rename(MINE + ".new", MINE)
        open(MINE + ".saved", "w").close()
        print("saved the player's Spotify login", flush=True)


def take_back_player():
    """Restart Soloist with our saved login. Returns False if none is saved yet."""
    with player_lock:
        if not os.path.isdir(MINE):
            soloist("--no-block", "restart")
            return False
        soloist("stop")
        try:
            copy_session(MINE, SESSION)
        finally:
            soloist("--no-block", "start")
        return True


def restart_player():
    with player_lock:
        soloist("--no-block", "restart")


def watch_player(every=60, misses_allowed=3, cooldown=600):
    """Restart Soloist if Spotify stops listing it. It can stay "running" while
    signed out, which systemd cannot see."""
    misses, restarted = 0, 0
    while True:
        time.sleep(every)
        if not (spotify.client_id and spotify.authorized):
            continue
        try:
            missing = spotify.device() is None
        except Exception:
            continue  # no internet or Spotify trouble: restarting would not help
        misses = misses + 1 if missing else 0
        if not missing:
            try:
                save_login()
            except Exception as e:
                print("could not save the player login:", e, flush=True)
        if misses >= misses_allowed and time.time() - restarted >= cooldown:
            print("Spotify player missing: restarting soloist", flush=True)
            try:
                restart_player()
            except Exception as e:
                print("could not restart soloist:", e, flush=True)
            misses, restarted = 0, time.time()


speaker_lock = threading.Lock()


def audio_device():
    """plughw:<n> for AUDIO_CARD. The number is looked up each time (it can change
    between boots) from the kernel's /proc/asound/<id> -> cardN link, because
    ALSA's own by-name lookup (hw:CARD=R51PM) fails on this Pi."""
    try:
        target = os.readlink("/proc/asound/" + AUDIO_CARD)
    except OSError:
        raise RuntimeError("speaker %s not connected (off, standby or USB unplugged?)" % AUDIO_CARD)
    return "plughw:" + target.replace("card", "")


SOUNDS = "/usr/share/sounds/alsa"
LEAD_IN = 1.0   # seconds of silence first: the R-51PM's amp wakes when a stream opens
TEST_WAV = "/tmp/puca-speaker-test.wav"


def build_test_wav():
    """Stereo WAV: LEAD_IN silence, "Front Left" on the left only, a short gap,
    "Front Right" on the right only. Built once from the alsa-utils samples."""
    if os.path.exists(TEST_WAV):
        return TEST_WAV
    clips = []
    for name in ("Front_Left", "Front_Right"):
        with wave.open(os.path.join(SOUNDS, name + ".wav")) as w:
            if w.getnchannels() != 1:
                raise RuntimeError(name + ".wav is not mono")
            params = (w.getsampwidth(), w.getframerate())
            clips.append((params, w.readframes(w.getnframes())))
    (width, rate), left = clips[0]
    if clips[1][0] != (width, rate):
        raise RuntimeError("test samples differ in format")
    right = clips[1][1]
    zero = b"\0" * width

    def stereo(mono, side):
        out = bytearray()
        for i in range(0, len(mono), width):
            smp = mono[i:i + width]
            out += smp + zero if side == "L" else zero + smp
        return bytes(out)

    silence = lambda sec: zero * 2 * int(rate * sec)
    data = silence(LEAD_IN) + stereo(left, "L") + silence(0.4) + stereo(right, "R") + silence(0.3)
    tmp = TEST_WAV + ".part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(data)
    os.replace(tmp, TEST_WAV)
    return TEST_WAV


def speaker_test():
    """Play the left/right test once on the speakers. Blocks ~4 s."""
    if not speaker_lock.acquire(blocking=False):
        raise RuntimeError("test already playing")
    try:
        pulse = "/run/user/%d/pulse/native" % os.getuid()
        if os.path.exists(pulse):
            # PipeWire (for Spotify Soloist) owns the Klipsch: play through it (default sink)
            dev = "PipeWire default output"
            r = subprocess.run(["paplay", build_test_wav()], capture_output=True, text=True, timeout=30,
                               env=dict(os.environ, XDG_RUNTIME_DIR=os.path.dirname(os.path.dirname(pulse))))
        else:
            dev = audio_device()
            r = subprocess.run(["aplay", "-q", "-D", dev, build_test_wav()],
                               capture_output=True, text=True, timeout=30)
        out = (r.stderr + r.stdout).strip()
        bad = [l for l in out.splitlines() if "error" in l.lower()]
        if r.returncode != 0 or bad:
            raise RuntimeError((bad or out.splitlines() or ["aplay exit %d" % r.returncode])[-1])
        return dev
    finally:
        speaker_lock.release()


HEXES = {"f5faf6", "f1e0b5", "efd275"}  # cool, neutral, warm (Trådfri presets)


def set_light(kind, ident, on=None, level=None, hex=None):
    st = {"5712": 5}  # 0.5 s fade
    if on is not None:
        st["5850"] = 1 if on else 0
    if level is not None:
        st["5850"] = 1
        st["5851"] = max(1, min(254, round(level * 254 / 100)))
    if hex is not None:
        if hex not in HEXES:
            raise ValueError("bad colour")
        st["5706"] = hex
    if kind == "group":
        coap("put", "15004/%d" % ident, st)
    else:
        l = store.lights[ident]
        if l["kind"] == "outlet":
            st = {"5850": 1 if (on or level) else 0}
        coap("put", "15001/%d" % ident, {"3311" if l["kind"] == "bulb" else "3312": [st]})
    store.apply(kind, ident, on, level, hex)


STATIC = {
    "/index.html": "text/html; charset=utf-8",
    "/manifest.webmanifest": "application/manifest+json",
    "/icons/icon-180.png": "image/png",
    "/icons/icon-192.png": "image/png",
    "/icons/icon-512.png": "image/png",
}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, url):
        self.send_response(302)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        path = "/index.html" if path == "/" else path
        if path in STATIC:
            with open(os.path.join(ROOT, path.lstrip("/")), "rb") as f:
                return self.send(200, f.read(), STATIC[path])
        if path == "/api/lights":
            return self.send(200, store.snapshot())
        if path == "/api/heating":
            return self.send(200, heating.state())
        if path == "/api/heating/relay":
            said = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
            return self.send(200, heating.relay({"1": True, "0": False}.get(said.get("actual")),
                                                said.get("temp"), said.get("humidity")))
        try:
            if path == "/spotify/login":
                if not spotify.client_id:
                    raise RuntimeError("SPOTIFY_CLIENT_ID missing from ~/.config/puca/.env")
                return self.redirect(spotify.login_url())
            if path == "/spotify/callback":
                spotify.callback(query)
                # relative: works on the Pi screen and through an SSH tunnel from a PC
                return self.send(200, b"<!doctype html><meta http-equiv=refresh content='3;url=/?view=music'>"
                                      b"<p style='font:22px sans-serif'>Signed in to Spotify. You can close this page.</p>",
                                 "text/html; charset=utf-8")
            if path == "/api/spotify":
                return self.send(200, spotify.state())
            if path == "/api/spotify/playlists":
                return self.send(200, {"items": spotify.playlists()})
            if path == "/api/spotify/queue":
                return self.send(200, spotify.queue())
            if path == "/api/spotify/tracks":
                return self.send(200, spotify.tracks(urllib.parse.parse_qs(query).get("uri", [""])[0]))
            if path == "/api/spotify/search":
                q = urllib.parse.parse_qs(query).get("q", [""])[0].strip()
                return self.send(200, {"items": spotify.search(q) if q else []})
        except Exception as e:
            if path.startswith("/spotify/"):
                return self.send(500, ("<p style='font:20px sans-serif'>Spotify sign-in failed: %s "
                                       "<a href='/?view=music'>Back</a></p>" % html.escape(str(e))).encode(),
                                 "text/html; charset=utf-8")
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/heating":
                if "schedule" in body:
                    heating.set_schedule(body["schedule"])
                else:
                    heating.set(body.get("mode"))
                return self.send(200, heating.state())
            elif self.path == "/api/set":
                kind, ident = body["kind"], int(body["id"])
                if kind not in ("group", "light"):
                    raise ValueError("bad kind")
                on = body.get("on")
                level = body.get("level")
                set_light(kind, ident, None if on is None else bool(on),
                          None if level is None else int(level), body.get("hex"))
            elif self.path == "/api/spotify/restart":
                return self.send(200, {"ok": True, "restored": take_back_player()})
            elif self.path.startswith("/api/spotify/"):
                spotify.command(self.path.rsplit("/", 1)[1], body)
                return self.send(200, spotify.state())
            elif self.path == "/api/speaker-test":
                dev = speaker_test()
                return self.send(200, {"ok": True, "device": dev})
            elif self.path == "/api/all-off":
                if store.all_group is not None:
                    coap("put", "15004/%d" % store.all_group, {"5850": 0})
                for l in list(store.lights.values()):
                    store.apply("light", l["id"], on=False)
            else:
                return self.send(404, {"error": "not found"})
            self.send(200, store.snapshot())
        except Exception as e:
            self.send(500, {"error": str(e)})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=watch_player, daemon=True).start()
    if CALLBACK_PORT != PORT:  # Spotify sign-in lands here (127.0.0.1 only)
        cb = ThreadingHTTPServer(("127.0.0.1", CALLBACK_PORT), Handler)
        threading.Thread(target=cb.serve_forever, daemon=True).start()
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
