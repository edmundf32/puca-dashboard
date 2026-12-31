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

The Pi runs **Spotify Soloist** (Spotify's official headless player) as the
Connect device **Puca**, through PipeWire to the Klipsch. The Music screen
drives it through the Spotify Web API (`server/spotify.py`): now playing,
play/pause/skip, volume, your playlists and search. Needs Premium.

(Raspotify/librespot was tried first: Spotify refuses its decryption keys for
newer accounts, "audio key error", librespot issue #1649, so every track skips.)

One-time setup:

1. developer.spotify.com → Dashboard → Create app. Redirect URI
   `http://127.0.0.1:8321/spotify/callback`, API: **Web API**. Copy the Client ID.
   (Development Mode: Premium, up to 5 users; sign-in lasts 180 days.)
2. `sh ~/kiosk/server/install-spotify.sh <client id>` (adds `SPOTIFY_CLIENT_ID`;
   its Raspotify part is replaced by step 3).
3. Dashboard → **Spotify Soloist API Key** → generate. Then on the Pi:
   `sh ~/kiosk/server/install-soloist.sh` and paste the key when asked (stored in
   `~/.config/puca/soloist.env`, mode 600). This removes Raspotify, installs
   PipeWire, makes the Klipsch the default output, downloads
   `soloist_release_arm64.tar.gz` from soloist-builds.spotifycdn.com and runs it
   as the user service `soloist` (`systemctl --user status soloist`).
4. Pick **Puca** once in the Spotify app on your phone (pairs it to your account).
5. Sign the Music screen in: on the Pi screen (Music → Sign in), or from a PC with
   `ssh -L 8321:127.0.0.1:8321 knockaphuca@<pi>` and http://127.0.0.1:8321/spotify/login.

**Soloist builds expire after 90 days** (the service stops with exit code 10).
Re-run `sh ~/kiosk/server/install-soloist.sh` to download the current build.

The speaker test plays through PipeWire when it's running (`paplay`), otherwise
straight to ALSA.

## Phone / PC app

The backend listens on the whole home network: open `http://puca.local/`.
On iPhone, Safari → Share → Add to Home Screen gives a full-screen Puca app.
Set `PUCA_BIND=127.0.0.1` in the service to restrict it to the Pi.

## Heating (ESP32-C3 relay)

The relay replaces the tado on the boiler's two switching wires (COM and NO).
The C3 polls `/api/heating/relay` every 5 s and switches off if Puca is silent
for 2 minutes. Schedule, boost and off only. A DHT22 on the C3 reports temperature and
humidity for display; it does not control the boiler.

1. Copy `firmware/heating-relay/secrets.example.h` to `secrets.h`, add Wi-Fi details.
2. Install "DHT sensor library" by Adafruit (with its dependencies), then flash `heating-relay.ino` (board: ESP32C3 Dev Module).
3. Wiring: relay D to GPIO 5, + to 5V, - to G.
4. OLED (SPI): VCC 3.3, GND G, SCL 4, SDA 6, RES 7, DC 3, CS 8. SSD1331, driven directly; no display library needed.
5. DHT22: + to 3.3, - to G, out to GPIO 10.
