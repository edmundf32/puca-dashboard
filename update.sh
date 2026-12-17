#!/bin/sh
# Pull latest dashboard, restart the backend and the kiosk.
set -e
git -C ~/kiosk pull
sudo systemctl restart puca-lights 2>/dev/null || true
sudo systemctl restart getty@tty1
