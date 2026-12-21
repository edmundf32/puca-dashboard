#!/bin/sh
# Pull latest dashboard, then run the freshly pulled post-update steps
# (Pi fixes, restart backend and kiosk).
set -e
git -C ~/kiosk pull
exec sh ~/kiosk/server/post-update.sh
