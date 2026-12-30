#!/usr/bin/env bash
# Install or update for the current user. No sudo needed.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Run this without sudo."; exit 1; }

SRC="$(dirname "$(readlink -f "$0")")"
APP="$HOME/scripts/lgtvcontrol"
UNITS="$HOME/.config/systemd/user"
SERVICES=(boot-lgtv-on.service guide-lgtv-watch.service wake-lgtv-watch.service)

mkdir -p "$APP" "$UNITS" "$HOME/Desktop"
if [ ! -f "$APP/config.json" ]; then
  read -rp "TV IP address: " ip
  python3 -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$ip" 2>/dev/null || { echo "That is not a valid IP address."; exit 1; }
  read -rp "HDMI input this PC uses [HDMI_1]: " input
  sed -e "s/192\.168\.1\.50/$ip/" -e "s/HDMI_1/${input:-HDMI_1}/" "$SRC/config.example.json" > "$APP/config.json"
fi
install -m 755 "$SRC/lgtv.py" "$SRC/lgtv-pair.sh" "$APP/"
install -m 644 "$SRC"/systemd/*.service "$UNITS/"

cat > "$HOME/Desktop/Pair-LG-TV.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Pair LG TV
Exec=$APP/lgtv-pair.sh
Icon=video-television
Terminal=true
DESKTOP
chmod +x "$HOME/Desktop/Pair-LG-TV.desktop"

[ -f "$APP/client.key" ] || "$APP/lgtv-pair.sh"
[ -f "$APP/client.key" ] || { echo "Not paired. Check tv_ip in $APP/config.json and run this again."; exit 1; }

systemctl --user daemon-reload
systemctl --user enable "${SERVICES[@]}"
systemctl --user restart "${SERVICES[@]}"
python3 "$APP/lgtv.py" status
