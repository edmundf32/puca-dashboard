#!/bin/sh
# Pull latest dashboard, restart the backend (if installed) and the kiosk.
set -e
git -C ~/kiosk pull
if systemctl list-unit-files puca-lights.service >/dev/null 2>&1; then
  sudo systemctl restart puca-lights
fi
sudo systemctl restart getty@tty1
