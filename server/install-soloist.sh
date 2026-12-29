#!/bin/sh
# Replace Raspotify (librespot, blocked by Spotify's "audio key error") with
# Spotify Soloist, Spotify's official headless player, as the "Puca" device.
# Soloist needs PipeWire/PulseAudio on Linux, so this installs PipeWire too.
#   sh ~/kiosk/server/install-soloist.sh        (asks for the Soloist API key if needed)
set -e
# 2) Remove Raspotify
if dpkg -s raspotify >/dev/null 2>&1; then
  sudo systemctl disable --now raspotify || true
  sudo apt-get -y purge raspotify
fi

# 3) PipeWire (user session audio), kept running without a login
sudo apt-get -y install pipewire pipewire-pulse wireplumber pulseaudio-utils curl
sudo loginctl enable-linger "$USER"
export XDG_RUNTIME_DIR=/run/user/$(id -u)
systemctl --user enable --now pipewire pipewire-pulse wireplumber
sleep 3

# 4) Make the Klipsch the default output
SINK=$(pactl list short sinks | awk '/R-51PM|R51PM|262a/ {print $2; exit}')
if [ -n "$SINK" ]; then pactl set-default-sink "$SINK"; echo "Default output: $SINK"
else echo "WARNING: Klipsch sink not found:"; pactl list short sinks; fi

# 5) Soloist binary (official build, Linux arm64; builds expire after 90 days)
curl --fail --location -o /tmp/soloist.tar.gz https://soloist-builds.spotifycdn.com/soloist_release_arm64.tar.gz
rm -rf /tmp/soloist-x && mkdir /tmp/soloist-x && tar -xzf /tmp/soloist.tar.gz -C /tmp/soloist-x
sudo install -m 755 "$(find /tmp/soloist-x -type f -name soloist | head -1)" /usr/local/bin/soloist
rm -rf /tmp/soloist.tar.gz /tmp/soloist-x
soloist --version

# 6) Run it as a user service named Puca
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/soloist.service <<'UNIT'
[Unit]
Description=Spotify Soloist (Puca)
After=pipewire.service pipewire-pulse.service wireplumber.service
Wants=pipewire-pulse.service wireplumber.service

[Service]
ExecStart=/usr/local/bin/soloist --device-name Puca
Restart=on-failure
RestartSec=5
# exit code 10 = build expired: run install-soloist.sh again to update
RestartPreventExitStatus=10

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable soloist
# 7) API key: asked for only if Soloist does not start with a stored one
systemctl --user restart soloist
sleep 4
if ! systemctl --user is-active --quiet soloist; then
  systemctl --user stop soloist
  soloist setup-api-key
  systemctl --user restart soloist
  sleep 4
fi
echo "soloist: $(systemctl --user is-active soloist)"
sudo journalctl -t soloist -n 10 --no-pager
