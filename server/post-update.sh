#!/bin/sh
# Run by update.sh after git pull (always the freshly pulled copy).
# Applies Pi-side fixes, then restarts the backend and the kiosk.

# Klipsch R-51PM (262a:180b): the kernel's HID driver polling its button
# interface makes the USB link reset every ~1.4 s and kills audio.
# 1) permanent: tell usbhid to ignore it (takes effect from next boot)
QUIRK=usbhid.quirks=0x262a:0x180b:0x4
CMDLINE=/boot/firmware/cmdline.txt
if [ -f "$CMDLINE" ] && ! grep -q "$QUIRK" "$CMDLINE"; then
  sudo sed -i "1 s/\$/ $QUIRK/" "$CMDLINE"
  echo "Added $QUIRK to $CMDLINE (active after next reboot)"
fi
# 2) now: detach usbhid from the speaker if it is attached
for d in /sys/bus/usb/devices/*; do
  [ "$(cat "$d/idVendor" 2>/dev/null)" = 262a ] && [ "$(cat "$d/idProduct" 2>/dev/null)" = 180b ] || continue
  for i in "$d":*; do
    if [ "$(basename "$(readlink "$i/driver" 2>/dev/null)")" = usbhid ]; then
      basename "$i" | sudo tee /sys/bus/usb/drivers/usbhid/unbind >/dev/null
      echo "Detached usbhid from $(basename "$i")"
    fi
  done
done

# Soloist gives up if it starts before the network is ready: it stays "running"
# but never logs in. Make it wait until Spotify answers.
UNITDIR="$HOME/.config/systemd/user"
if [ -f "$UNITDIR/soloist.service" ]; then
  mkdir -p "$UNITDIR/soloist.service.d"
  cat > "$UNITDIR/soloist.service.d/wait-network.conf" <<'CONF'
[Service]
ExecStartPre=/bin/sh -c 'until curl -s -m 5 -o /dev/null https://accounts.spotify.com; do sleep 3; done'
CONF
  XDG_RUNTIME_DIR="/run/user/$(id -u)" systemctl --user daemon-reload
fi

if systemctl list-unit-files puca-lights.service >/dev/null 2>&1; then
  sudo systemctl restart puca-lights
fi
sudo systemctl restart getty@tty1
