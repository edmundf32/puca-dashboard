"""Spotify Web API control of the Pi's own player (Spotify Soloist, device "Puca").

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
        self.names = {}  # context uri -> name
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
            "context": (p.get("context") or {}).get("uri"), "uri": item.get("uri"),
            "track": item and {
                "title": item.get("name"),
                "artist": ", ".join(a["name"] for a in item.get("artists", [])) or album.get("publisher", ""),
                "album": album.get("name"), "art": imgs[0]["url"] if imgs else None,
            } or None,
        }

    def _here(self):
        d = self.device()
        if not d:
            raise RuntimeError("%s player is offline (is soloist running and signed in?)" % self.device_name)
        return d["id"]

    def command(self, action, body):
        if action == "play":
            dev = self._here()
            payload = None
            if body.get("context"):
                payload = {"context_uri": body["context"]}
                if body.get("uri"):  # start the playlist/album at this track
                    payload["offset"] = {"uri": body["uri"]}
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


    def queue(self):
        """What's playing now and what plays next, plus where it is playing from."""
        q = self.call("GET", "/me/player/queue") or {}
        p = self.call("GET", "/me/player") or {}
        ctx = (p.get("context") or {}).get("uri")
        cur = q.get("currently_playing")
        return {
            "context": ctx and {"uri": ctx, "kind": ctx.split(":")[1], "name": self._name(ctx)},
            "current": cur and track(cur),
            "next": [track(x) for x in (q.get("queue") or []) if x][:30],
        }

    def _name(self, uri):
        if uri not in self.names:
            kind, ident = uri.split(":")[1:3]
            try:
                if kind == "playlist":
                    self.names[uri] = self.call("GET", "/playlists/" + ident, {"fields": "name"}).get("name")
                elif kind == "album":
                    self.names[uri] = self.call("GET", "/albums/" + ident).get("name")
                else:
                    self.names[uri] = None
            except RuntimeError:
                self.names[uri] = None
        return self.names[uri]

    def tracks(self, uri):
        """The tracks of a playlist or album, for the playlist view."""
        parts = uri.split(":")
        if len(parts) != 3 or parts[0] != "spotify" or parts[1] not in ("playlist", "album") \
                or not parts[2].isalnum():
            raise ValueError("bad uri")
        kind, ident = parts[1], parts[2]
        if kind == "album":
            a = self.call("GET", "/albums/" + ident) or {}
            imgs = a.get("images") or []
            out = [track(dict(t, album=a)) for t in (a.get("tracks") or {}).get("items", []) if t]
            info = {"name": a.get("name"), "sub": ", ".join(x["name"] for x in a.get("artists", [])),
                    "art": imgs[-1]["url"] if imgs else None, "total": (a.get("tracks") or {}).get("total")}
        else:
            p = self.call("GET", "/playlists/" + ident) or {}
            imgs = p.get("images") or []
            box = p.get("items") or p.get("tracks") or {}
            info = {"name": p.get("name"), "sub": (p.get("owner") or {}).get("display_name", ""),
                    "art": imgs[-1]["url"] if imgs else None, "total": box.get("total")}
            entries = box.get("items")  # the playlist object carries its first 100 items
            if entries is None:
                entries = (self.call("GET", "/playlists/%s/items" % ident, {"limit": 100}) or {}).get("items", [])
            out = []
            for e in entries:
                t = (e or {}).get("item") or (e or {}).get("track")
                if t and t.get("uri"):
                    out.append(track(t))
        self.names[uri] = info["name"]
        return dict(info, uri=uri, kind=kind, tracks=out)


def track(x):
    album = x.get("album") or x.get("show") or {}
    imgs = album.get("images") or x.get("images") or []
    return {"uri": x.get("uri"), "name": x.get("name"),
            "sub": ", ".join(a["name"] for a in x.get("artists", [])) or album.get("publisher", ""),
            "art": imgs[-1]["url"] if imgs else None, "dur": x.get("duration_ms", 0)}


def simple(x, kind):
    imgs = x.get("images") or (x.get("album") or {}).get("images") or []
    sub = ", ".join(a["name"] for a in x.get("artists", [])) if kind != "playlist" \
        else (x.get("owner") or {}).get("display_name", "")
    return {"kind": kind, "uri": x.get("uri"), "name": x.get("name"), "sub": sub,
            "art": imgs[-1]["url"] if imgs else None}
