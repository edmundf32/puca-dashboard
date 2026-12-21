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

## Phone / PC app

The backend listens on the whole home network: open `http://puca.local/`.
On iPhone, Safari → Share → Add to Home Screen gives a full-screen Puca app.
Set `PUCA_BIND=127.0.0.1` in the service to restrict it to the Pi.
