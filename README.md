# puca-dashboard

Kiosk dashboard for the Raspberry Pi 4 + 7" touchscreen (cage + Chromium on tty1).

## Pi setup

```sh
sudo apt install -y git
mv ~/kiosk ~/kiosk.bak
git clone https://github.com/edmundf32/puca-dashboard.git ~/kiosk
sudo systemctl restart getty@tty1
```

## Update

```sh
~/kiosk/update.sh
```

## Lights backend (IKEA Trådfri)

`server/puca.py` serves the dashboard on port 80 (http://puca.local/; the service sets `PUCA_PORT=80`, default 8321) and controls the
Trådfri gateway with `coap-client-gnutls` (package `libcoap3-bin`; the openssl
build fails the gateway's DTLS handshake). Secrets live outside the repo in
`~/.config/puca/.env`:

```
TRADFRI_HOST=192.168.4.26
TRADFRI_ID=<identity>
TRADFRI_PSK=<key from pairing>
```

Rooms on the Lights screen are the gateway's groups (from the IKEA app), plus
any light that isn't in a group.

Install the service:

```sh
sudo cp ~/kiosk/server/puca-lights.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now puca-lights
```

The kiosk should open `http://127.0.0.1/` instead of the local file.

## Speakers (Klipsch R-51PM over USB)

The Music screen's **Test** button calls `POST /api/speaker-test`, which plays
a stereo WAV with `aplay -D plughw:<n>`: 1 s of silence (the R-51PM's amp wakes
when a stream opens and clips the first moment), then "Front Left" on the left,
then "Front Right" on the right (samples from alsa-utils). `<n>` is looked up on each press from `/proc/asound/R51PM`
(card numbers change between boots, and ALSA's `CARD=R51PM` lookup fails on this
Pi). Override the card id with `PUCA_AUDIO_CARD=...` in the service. The service user must be in
the `audio` group (knockaphuca is).

### R-51PM USB resets (fixed with a kernel option)

The R-51PM also exposes a HID (buttons) interface. On the Pi, the kernel's HID
driver polling it makes the speaker's USB link reset every ~1.4 s
(`usb 1-1.2: reset full-speed USB device` in dmesg), which kills playback
("Write error: -19, No such device"). Tell usbhid to ignore that interface by
adding `usbhid.quirks=0x262a:0x180b:0x4` to `/boot/firmware/cmdline.txt`.
`update.sh` does this (via `server/post-update.sh`) and also detaches usbhid
from the speaker right away, so no reboot is needed for it to work now.

(`0x4` = `HID_QUIRK_IGNORE`. The speaker's own buttons still work on the speaker.)

## Spotify (Music screen)

The Pi runs its own Spotify player, **Puca** (librespot via
[Raspotify](https://github.com/dtcooper/raspotify)), on the Klipsch. The Music
screen drives it through the Spotify Web API (`server/spotify.py`): now
playing, play/pause/skip, volume, your playlists and search. Needs Premium.

One-time setup:

1. developer.spotify.com → Dashboard → Create app. Redirect URI
   `http://127.0.0.1:8321/spotify/callback`, API: **Web API**. Copy the Client ID.
   (Development Mode: Premium, up to 5 users, since Feb 2026.)
2. On the Pi: `sh ~/kiosk/server/install-spotify.sh <client id>`
   (pins the Klipsch to ALSA card 5, installs Raspotify, configures it as
   "Puca" on `plughw:5`, adds `SPOTIFY_CLIENT_ID` to `~/.config/puca/.env`).
3. In the Spotify app on your phone, pick **Puca** once from the devices list.
   This signs the Pi's player in to your account; it remembers it after that.
4. On the Pi's own screen: Music → **Sign in to Spotify** (needs the USB
   keyboard). Spotify only allows http redirects to 127.0.0.1 (with a port; the
   backend also listens on 127.0.0.1:8321 for this), so it can't be done from
   a phone or PC. The token lives in `~/.config/puca/spotify.json`.

The speaker test can't play while Spotify holds the Klipsch; pause first.

## Phone / PC app

The backend listens on the whole home network: open `http://puca.local/`.
On iPhone, Safari → Share → Add to Home Screen gives a full-screen Puca app.
Set `PUCA_BIND=127.0.0.1` in the service to restrict it to the Pi.
