#!/usr/bin/env bash
# Pair this PC with the LG TV again. Settings are kept.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
echo "Turn the TV ON and have its remote ready."
echo "If a prompt appears on the TV, accept it within 60 seconds."
echo
if ! python3 lgtv.py pair; then
  # The TV may refuse the old key outright, so try once as a new device.
  if [ -f client.key ]; then
    echo; echo "Trying again as a new device..."
    mv client.key client.key.old
    if python3 lgtv.py pair; then rm -f client.key.old
    else mv client.key.old client.key; FAILED=1; fi
  else FAILED=1; fi
fi
echo
if [ -n "${FAILED:-}" ]; then echo "Pairing FAILED. Check the TV is on and connected to the network."
else echo "Done. The TV is paired."; fi
read -rp "Press Enter to close."
