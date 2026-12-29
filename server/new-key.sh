#!/bin/sh
# Save a new Soloist API key and stop passing it on the command line,
# where "systemctl status" shows it.
#   sh ~/kiosk/server/new-key.sh
set -e
UNIT=~/.config/systemd/user/soloist.service
export XDG_RUNTIME_DIR=/run/user/$(id -u)

# the running player locks its data folder, so stop it first; start it again if this fails
systemctl --user stop soloist
trap 'systemctl --user start soloist' EXIT
soloist setup-api-key    # prompts for the key; nothing below runs if this fails
trap - EXIT

sed -i -e '/^EnvironmentFile=.*soloist\.env/d' -e 's/ --api-key [^ ]*//' "$UNIT"
rm -f ~/.config/puca/soloist.env
# any saved copy of the player's data may hold the old key
rm -rf ~/.config/puca/soloist-login ~/.config/puca/soloist-login.new ~/.config/puca/soloist-login.saved
systemctl --user daemon-reload
systemctl --user restart soloist
sleep 5
echo "soloist: $(systemctl --user is-active soloist)"
sudo journalctl -t soloist -n 6 --no-pager
