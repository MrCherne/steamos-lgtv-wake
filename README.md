# SteamOS LG TV Wake

Turns on an LG webOS TV and switches it to your SteamOS PC's HDMI input when:

- the PC boots
- you press the Steam button (or a gamepad's guide button) while the PC is on
- the PC resumes from sleep

**No HDMI-CEC needed.** This effectively replaces HDMI-CEC for turning on the TV and switching inputs. It controls the TV over your network, so it works even if your graphics card or adapter doesn't support CEC. It doesn't turn the TV off when the PC sleeps, or handle volume or the TV remote.

It uses only Python's standard library, needs no root, and lives entirely in your home folder, so the read-only filesystem stays on.

The Steam Controller can also turn on the PC itself through the Puck:

- **From sleep:** built into SteamOS 3.8 and later. USB wake may need to be enabled in your BIOS.
- **From shutdown:** enable USB wake from S5 in your BIOS, if your motherboard has it, and turn off ErP/EuP.

The TV then turns on when the PC boots or wakes.

## Install

1. Turn the TV on. In its settings, allow turning on via Wi-Fi or the network.
2. Reserve the TV's IP address in your router.
3. In Desktop Mode, open Konsole and run this without sudo:

       git clone https://github.com/MrCherne/steamos-lgtv-wake
       cd steamos-lgtv-wake
       ./install.sh

4. Accept the prompt on the TV within 60 seconds.

To update, run `git pull` and `./install.sh` again. Your settings and pairing are kept.

Settings are in `~/scripts/lgtvcontrol/config.json`. Restart the PC after changing them. If the TV wakes when you do not want it to, set `trigger_on_controller_connect` to `false`.

## Commands

    python3 ~/scripts/lgtvcontrol/lgtv.py status   # TV, pairing and controllers
    python3 ~/scripts/lgtvcontrol/lgtv.py test     # turn the TV off, then on again

If the TV stops responding, use the **Pair LG TV** desktop shortcut. `./uninstall.sh` removes everything.

## Notes

- Newer LG firmware rejects the signature many tools use for pairing ("403 Pairing rejected: blacklisted certificate detected"). This project sends an unsigned request, approved on the TV.
- The background services don't log anything. Check them with `systemctl --user status guide-lgtv-watch`.
- Tested with one LG TV (c5) and a Steam Controller with its Puck.
- Should also work on Bazzite, but that has not been tested yet. After installing, run the `status` command above and check that your controller is listed as `readable`.

Based on the idea, config format and service layout of [M-Gilly/SteamOS-LGTV-Wake](https://github.com/M-Gilly/SteamOS-LGTV-Wake) (MIT). Thanks also to quickbits910 for [BazziteLGTV](https://github.com/quickbits910/BazziteLGTV), which M-Gilly's project was built on. Steam Controller report layouts come from [SDL](https://github.com/libsdl-org/SDL).

Bugs and pull requests are welcome. Include your TV model, webOS version and controller. Run the tests with `python3 -m unittest discover tests`.

## License

[MIT](LICENSE)
