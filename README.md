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
git -C ~/kiosk pull && sudo systemctl restart getty@tty1
```
