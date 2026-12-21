#!/bin/sh
# One-time setup of the Pi's own Spotify player ("Puca", librespot via Raspotify)
# on the Klipsch, plus the dashboard's Spotify client ID.
#   sh ~/kiosk/server/install-spotify.sh <spotify-client-id>
set -e
ID="$1"
[ -n "$ID" ] || { echo "usage: $0 <spotify-client-id>"; exit 1; }

# 1) Pin the USB sound card (the Klipsch) to ALSA card 5, so the player's device never moves.
echo 'options snd-usb-audio index=5' | sudo tee /etc/modprobe.d/puca-usb-audio.conf >/dev/null
if [ ! -e /proc/asound/card5 ]; then
  if sudo modprobe -r snd-usb-audio && sudo modprobe snd-usb-audio; then sleep 2; fi
fi
if [ -e /proc/asound/card5 ]; then echo "Klipsch is ALSA card 5"; else echo "Card 5 not there yet: reboot once after this script"; fi

# 2) Install Raspotify (official installer) if needed.
command -v librespot >/dev/null || curl -sL https://dtcooper.github.io/raspotify/install.sh | sh

# 3) Configure it: name Puca, Klipsch output, remember the login.
CONF=/etc/raspotify/conf
sudo sed -i -e 's/^LIBRESPOT_DISABLE_CREDENTIAL_CACHE=/#&/' -e '/^# puca settings$/,$d' "$CONF"
sudo tee -a "$CONF" >/dev/null <<'X'
# puca settings
LIBRESPOT_NAME="Puca"
LIBRESPOT_DEVICE="plughw:5"
LIBRESPOT_BITRATE=320
LIBRESPOT_INITIAL_VOLUME=60
X
sudo systemctl restart raspotify

# 4) Dashboard: Spotify client ID for the Music screen.
ENVF=~/.config/puca/.env
sed -i '/^SPOTIFY_CLIENT_ID=/d' "$ENVF"
echo "SPOTIFY_CLIENT_ID=$ID" >> "$ENVF"
sudo systemctl restart puca-lights

sleep 3
echo "raspotify: $(systemctl is-active raspotify)  puca-lights: $(systemctl is-active puca-lights)"
