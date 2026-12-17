#!/bin/sh
# Pull latest dashboard and restart the kiosk.
set -e
git -C ~/kiosk pull
sudo systemctl restart getty@tty1
