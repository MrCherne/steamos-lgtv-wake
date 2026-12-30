#!/usr/bin/env bash
# Remove the services and scripts, including your settings and pairing key.
set -euo pipefail
for s in boot-lgtv-on guide-lgtv-watch wake-lgtv-watch; do
  systemctl --user disable --now "$s.service" 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/$s.service"
done
systemctl --user daemon-reload
rm -f "$HOME/Desktop/Pair-LG-TV.desktop"
rm -rf "$HOME/scripts/lgtvcontrol"
echo "Removed."
