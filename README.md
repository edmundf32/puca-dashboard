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

`server/puca.py` serves the dashboard on http://127.0.0.1:8321/ and controls the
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

The kiosk should open `http://127.0.0.1:8321/` instead of the local file.

## Phone / PC app

The backend listens on the whole home network: open `http://<pi-ip>:8321/`.
On iPhone, Safari → Share → Add to Home Screen gives a full-screen Puca app.
Set `PUCA_BIND=127.0.0.1` in the service to restrict it to the Pi.
