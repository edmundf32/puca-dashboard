"""Spotify Web API control of the Pi's own player (librespot via Raspotify).

One-time setup: a Spotify developer app (Development Mode, Premium) with redirect
URI http://127.0.0.1:8321/spotify/callback; its Client ID goes in ~/.config/puca/.env
as SPOTIFY_CLIENT_ID. Sign-in uses PKCE (no client secret) and must happen on the
Pi's own screen, because Spotify only allows http redirects to 127.0.0.1.
The refresh token is kept in ~/.config/puca/spotify.json (mode 600).
"""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
SCOPES = " ".join([
    "user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
    "playlist-read-private", "playlist-read-collaborative",
])
TOKEN_FILE = os.path.expanduser(os.environ.get("PUCA_SPOTIFY_TOKEN", "~/.config/puca/spotify.json"))


class Spotify:
    def __init__(self, client_id, device_name, callback_port):
        self.client_id = client_id
        self.device_name = device_name
        # Spotify only accepts http redirects to 127.0.0.1 with an explicit port
        self.redirect = "http://127.0.0.1:%d/spotify/callback" % callback_port
        self.lock = threading.Lock()
        self.pending = {}  # state -> code_verifier
        self.tok = {}
        try:
            with open(TOKEN_FILE) as f:
                self.tok = json.load(f)
        except (OSError, ValueError):
            pass

    # ---- sign-in (PKCE) ----
    def login_url(self):
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        self.pending = {state: verifier}  # only the latest attempt is valid
        return ACCOUNTS + "/authorize?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": self.redirect,
            "scope": SCOPES, "state": state, "code_challenge_method": "S256",
            "code_challenge": challenge,
        })

    def callback(self, query):
        q = urllib.parse.parse_qs(query)
        if "error" in q:
            raise RuntimeError("Spotify sign-in refused: " + q["error"][0])
        verifier = self.pending.pop(q.get("state", [""])[0], None)
        if not verifier:
            raise RuntimeError("sign-in expired, tap Sign in again")
        self._token({"grant_type": "authorization_code", "code": q["code"][0],
                     "redirect_uri": self.redirect, "code_verifier": verifier})

    def _token(self, form):
        form["client_id"] = self.client_id
        req = urllib.request.Request(ACCOUNTS + "/api/token", urllib.parse.urlencode(form).encode(),
                                     {"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                t = json.load(r)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:200]
            if e.code == 400 and form["grant_type"] == "refresh_token":
                self.tok = {}
                self._save()
            raise RuntimeError("Spotify token error %d: %s" % (e.code, detail))
        self.tok = {
            "access": t["access_token"], "expires": time.time() + t.get("expires_in", 3600) - 60,
            "refresh": t.get("refresh_token") or self.tok.get("refresh"),
        }
        self._save()

    def _save(self):
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        fd = os.open(TOKEN_FILE + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.tok, f)
        os.replace(TOKEN_FILE + ".part", TOKEN_FILE)

    @property
    def authorized(self):
        return bool(self.tok.get("refresh"))

    def _access(self):
        with self.lock:
            if not self.authorized:
                raise RuntimeError("not signed in")
            if time.time() >= self.tok.get("expires", 0):
                self._token({"grant_type": "refresh_token", "refresh_token": self.tok["refresh"]})
            return self.tok["access"]

    # ---- Web API ----
    def call(self, method, path, params=None, body=None):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode() if body is not None else (b"" if method in ("PUT", "POST") else None)
        req = urllib.request.Request(url, data, method=method, headers={
            "Authorization": "Bearer " + self._access(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read())["error"]["message"]
            except Exception:
                msg = e.reason
            raise RuntimeError("Spotify %d: %s" % (e.code, msg))

    def device(self):
        devs = (self.call("GET", "/me/player/devices") or {}).get("devices", [])
        for d in devs:
            if d.get("name") == self.device_name:
                return d
        return None

    def state(self):
        if not self.client_id:
            return {"configured": False}
        if not self.authorized:
            return {"configured": True, "authorized": False}
        p = self.call("GET", "/me/player", {"additional_types": "episode"}) or {}
        item = p.get("item") or {}
        album = item.get("album") or item.get("show") or {}
        imgs = album.get("images") or item.get("images") or []
        dev = p.get("device") or {}
        here = dev.get("name") == self.device_name
        return {
            "configured": True, "authorized": True,
            "device": dev.get("name"), "here": here,
            "online": here or self.device() is not None,
            "playing": bool(p.get("is_playing")),
            "volume": dev.get("volume_percent"),
            "progress": p.get("progress_ms", 0), "duration": item.get("duration_ms", 0),
            "track": item and {
                "title": item.get("name"),
                "artist": ", ".join(a["name"] for a in item.get("artists", [])) or album.get("publisher", ""),
                "album": album.get("name"), "art": imgs[0]["url"] if imgs else None,
            } or None,
        }

    def _here(self):
        d = self.device()
        if not d:
            raise RuntimeError("%s player not found: it needs a one-time pairing (select it once in a Spotify app), or check: systemctl --user status soloist" % self.device_name)
        return d["id"]

    def command(self, action, body):
        if action == "play":
            dev = self._here()
            payload = None
            if body.get("context"):
                payload = {"context_uri": body["context"]}
            elif body.get("uri"):
                payload = {"uris": [body["uri"]]}
            self.call("PUT", "/me/player/play", {"device_id": dev}, payload)
        elif action == "pause":
            self.call("PUT", "/me/player/pause")
        elif action == "next":
            self.call("POST", "/me/player/next")
        elif action == "prev":
            self.call("POST", "/me/player/previous")
        elif action == "volume":
            self.call("PUT", "/me/player/volume", {"volume_percent": max(0, min(100, int(body["value"])))})
        elif action == "here":
            self.call("PUT", "/me/player", body={"device_ids": [self._here()], "play": True})
        else:
            raise ValueError("bad action")

    def playlists(self):
        items = (self.call("GET", "/me/playlists", {"limit": 50}) or {}).get("items", [])
        return [simple(p, "playlist") for p in items if p]

    def search(self, q):
        r = self.call("GET", "/search", {"q": q, "type": "track,playlist,album", "limit": 10}) or {}
        out = []
        for kind in ("track", "album", "playlist"):
            out += [simple(x, kind) for x in (r.get(kind + "s") or {}).get("items", []) if x]
        return out


def simple(x, kind):
    imgs = x.get("images") or (x.get("album") or {}).get("images") or []
    sub = ", ".join(a["name"] for a in x.get("artists", [])) if kind != "playlist" \
        else (x.get("owner") or {}).get("display_name", "")
    return {"kind": kind, "uri": x.get("uri"), "name": x.get("name"), "sub": sub,
            "art": imgs[-1]["url"] if imgs else None}
