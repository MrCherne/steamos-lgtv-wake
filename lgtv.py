#!/usr/bin/env python3
"""LG webOS TV wake/input control. Standard library only, no root needed.
SPDX-License-Identifier: MIT

usage: lgtv.py pair | on | boot | off | hdmi | test | status | watch-guide | watch-wake
"""
import base64
import fcntl
import glob
import json
import os
import re
import select
import socket
import ssl
import struct
import sys
import threading
import time
from pathlib import Path

APP = Path(os.environ.get("LGTV_DIR") or Path(__file__).resolve().parent)
KEY_FILE = APP / "client.key"
MAC_FILE = APP / "tv_mac"
LOCK_FILE = APP / ".on.lock"
SYS = os.environ.get("LGTV_SYSFS", "/sys")
DEV = os.environ.get("LGTV_DEV", "/dev")

DEFAULTS = {
    "input_id": "HDMI_1",
    "guide_button_code": 316,
    "trigger_on_wake": True,
    "trigger_on_guide_button": True,
    "trigger_on_controller_connect": True,
    "hdmi_force_seconds": 10,
    "hdmi_force_interval": 2,
    "wake_on_lan": True,
    "network_wait_seconds": 30,
}


def log(*a):
    print(*a, flush=True)


def config():
    c = dict(DEFAULTS)
    c.update(json.loads((APP / "config.json").read_text()))
    if not c.get("tv_ip"):
        sys.exit("tv_ip is missing from config.json")
    return c


class TVError(Exception):
    pass


class NotPaired(TVError):
    pass


# Unsigned manifest. Newer webOS firmware rejects the widely copied LG test
# signature ("403 Pairing rejected: blacklisted certificate detected"), so the
# permissions are simply listed here and approved with the on-screen prompt.
MANIFEST = {
    "appVersion": "1.1",
    "manifestVersion": 1,
    "permissions": [
        "LAUNCH", "LAUNCH_WEBAPP", "APP_TO_APP", "CLOSE",
        "TEST_OPEN", "TEST_PROTECTED", "CONTROL_AUDIO", "CONTROL_DISPLAY",
        "CONTROL_INPUT_JOYSTICK", "CONTROL_INPUT_MEDIA_RECORDING",
        "CONTROL_INPUT_MEDIA_PLAYBACK", "CONTROL_INPUT_TV", "CONTROL_POWER",
        "CONTROL_TV_SCREEN", "READ_APP_STATUS", "READ_CURRENT_CHANNEL",
        "READ_INPUT_DEVICE_LIST", "READ_NETWORK_STATE", "READ_RUNNING_APPS",
        "READ_TV_CHANNEL_LIST", "WRITE_NOTIFICATION_TOAST", "READ_POWER_STATE",
        "READ_COUNTRY_INFO", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD",
        "READ_INSTALLED_APPS", "READ_SETTINGS",
    ],
}


# ---------------------------------------------------------------- TV connection
class TV:
    """One registered SSAP session (JSON over WebSocket)."""

    def __init__(self, ip, timeout=4, pairing=False):
        self.buf = b""
        self.n = 0
        self.sock = self._open(ip, timeout)
        try:
            self._register(pairing)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _open(self, ip, timeout):
        # Newer TVs want TLS on 3001, older ones only have plain 3000.
        last = None
        for port, tls in ((3001, True), (3000, False)):
            s = None
            try:
                s = socket.create_connection((ip, port), timeout=timeout)
                if tls:
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False   # TV certificates are self-signed
                    ctx.verify_mode = ssl.CERT_NONE
                    s = ctx.wrap_socket(s)
                s.settimeout(timeout)
                key = base64.b64encode(os.urandom(16)).decode()
                s.sendall((f"GET / HTTP/1.1\r\nHost: {ip}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n").encode())
                head = b""
                while b"\r\n\r\n" not in head:
                    d = s.recv(4096)
                    if not d:
                        raise OSError("closed during handshake")
                    head += d
                head, self.buf = head.split(b"\r\n\r\n", 1)
                if b" 101" not in head.split(b"\r\n")[0]:
                    raise OSError("TV refused the WebSocket")
                return s
            except OSError as e:
                last = e
                if s:
                    s.close()
                if isinstance(e, TimeoutError):
                    break   # host is down; port 3000 will not answer either
        raise last

    def _read(self, n):
        while len(self.buf) < n:
            d = self.sock.recv(65536)
            if not d:
                raise OSError("TV closed the connection")
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, op, data):
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            h = bytes([0x80 | op, 0x80 | n])
        elif n < 65536:
            h = bytes([0x80 | op, 0xFE]) + struct.pack(">H", n)
        else:
            h = bytes([0x80 | op, 0xFF]) + struct.pack(">Q", n)
        self.sock.sendall(h + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

    def _recv(self):
        msg = b""
        while True:
            a, b = self._read(2)
            n = b & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            data = self._read(n)
            op = a & 0x0F
            if op == 8:
                raise OSError("TV closed the connection")
            if op == 9:
                self._frame(10, data)
            elif op in (0, 1, 2):
                msg += data
                if a & 0x80:
                    return json.loads(msg)

    def _register(self, pairing):
        payload = {"forcePairing": False, "pairingType": "PROMPT", "manifest": MANIFEST}
        if KEY_FILE.exists():
            payload["client-key"] = KEY_FILE.read_text().strip()
        elif not pairing:
            raise NotPaired("not paired with the TV yet; run: lgtv.py pair")
        self._frame(1, json.dumps({"type": "register", "id": "reg", "payload": payload}).encode())
        while True:
            m = self._recv()
            p = m.get("payload") or {}
            if m.get("type") == "registered":
                key = p.get("client-key")
                if key and (not KEY_FILE.exists() or KEY_FILE.read_text().strip() != key):
                    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "w") as f:
                        f.write(key + "\n")
                return
            if m.get("type") == "error":
                raise NotPaired(f"TV refused pairing: {m.get('error')}")
            if p.get("pairingType") == "PROMPT":
                if not pairing:
                    raise NotPaired("TV no longer accepts the saved key; run: lgtv.py pair")
                log(">>> Look at the TV and choose Yes/OK with the TV remote (60 seconds)")
                self.sock.settimeout(60)

    def call(self, uri, payload=None):
        self.n += 1
        mid = f"r{self.n}"
        self._frame(1, json.dumps({"type": "request", "id": mid, "uri": "ssap://" + uri,
                                   "payload": payload or {}}).encode())
        while True:
            m = self._recv()
            if m.get("id") == mid:
                if m.get("type") == "error":
                    raise TVError(f"{uri}: {m.get('error')}")
                return m.get("payload") or {}

    def power(self):
        try:
            p = self.call("com.webos.service.tvpower/power/getPowerState")
        except TVError:
            return "Active"     # older webOS has no such call, but it answered, so it is on
        if p.get("processing"):
            return "Changing"
        return p.get("state") or "Active"

    def on_input(self, input_id):
        want = "com.webos.app." + input_id.lower().replace("_", "")
        try:
            return self.call("com.webos.applicationManager/getForegroundAppInfo").get("appId") == want
        except TVError:
            return False

    def switch(self, input_id):
        self.call("tv/switchInput", {"inputId": input_id})


# ----------------------------------------------------------------- Wake-on-LAN
def learn_mac(ip):
    """Remember the TV's MAC address while it is reachable."""
    try:
        for line in Path("/proc/net/arp").read_text().splitlines()[1:]:
            f = line.split()
            if f[0] == ip and f[3] != "00:00:00:00:00:00":
                if not MAC_FILE.exists() or MAC_FILE.read_text().strip() != f[3]:
                    MAC_FILE.write_text(f[3] + "\n")
                return f[3]
    except OSError:
        pass
    return None


def tv_mac(cfg):
    if cfg.get("tv_mac"):
        return cfg["tv_mac"]
    return MAC_FILE.read_text().strip() if MAC_FILE.exists() else None


def wake_packet(cfg):
    mac = tv_mac(cfg)
    if not (cfg["wake_on_lan"] and mac):
        return
    pkt = b"\xff" * 6 + bytes.fromhex(re.sub("[^0-9a-fA-F]", "", mac)) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        targets = {"255.255.255.255", cfg["tv_ip"]}
        for _, name in socket.if_nameindex():
            try:    # SIOCGIFBRDADDR: broadcast address of each network
                r = fcntl.ioctl(s, 0x8919, struct.pack("256s", name.encode()[:15]))
                targets.add(socket.inet_ntoa(r[20:24]))
            except OSError:
                pass
        for t in targets - {"0.0.0.0"}:
            try:
                s.sendto(pkt, (t, 9))
            except OSError:
                pass    # network not back yet after resume; the caller retries


# --------------------------------------------------------------------- actions
def turn_on(cfg):
    """Wake the TV and get it onto our input. True on success."""
    lock = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return True     # another trigger is already doing it
    try:
        return _turn_on(cfg)
    finally:
        lock.close()


def _turn_on(cfg):
    inp = cfg["input_id"]
    deadline = time.monotonic() + cfg["network_wait_seconds"] + 30
    was_off = False
    while time.monotonic() < deadline:
        try:
            with TV(cfg["tv_ip"]) as tv:
                learn_mac(cfg["tv_ip"])
                state = tv.power()
                if state == "Screen Off":
                    tv.call("com.webos.service.tvpower/power/turnOnScreen")
                    state = "Active"
                if state == "Active":
                    if not was_off and tv.on_input(inp):
                        return True
                    tv.switch(inp)
                    if was_off:
                        break
                    return True
        except NotPaired:
            return False
        except (OSError, TVError, ValueError):
            pass
        was_off = True
        wake_packet(cfg)
        time.sleep(1)
    else:
        return False

    # Fresh boot: the TV can jump back to its home screen, so hold the input.
    end = time.monotonic() + cfg["hdmi_force_seconds"]
    while time.monotonic() < end:
        time.sleep(max(0.5, cfg["hdmi_force_interval"]))
        try:
            with TV(cfg["tv_ip"]) as tv:
                if not tv.on_input(inp):
                    tv.switch(inp)
        except (OSError, TVError, ValueError):
            pass
    return True


def turn_off(cfg):
    with TV(cfg["tv_ip"]) as tv:
        learn_mac(cfg["tv_ip"])
        if tv.power() in ("Active", "Screen Off"):
            tv.call("system/turnOff")


def pair(cfg):
    with TV(cfg["tv_ip"], timeout=8, pairing=True):
        mac = learn_mac(cfg["tv_ip"])
    log("Paired with the TV.")
    log("TV MAC address:", mac or tv_mac(cfg) or
        'NOT FOUND - add "tv_mac": "aa:bb:cc:dd:ee:ff" to config.json')


# ------------------------------------------------------------------ controllers
VALVE = 0x28DE
SC_2026 = {0x1302, 0x1303, 0x1304, 0x1305}      # USB, Bluetooth, Puck, second dongle
SC_2015 = {0x1102, 0x1142}                      # USB, dongle


def parse_report(product, d):
    """Raw HID report -> 'down' / 'up' (Steam button), 'connect', or None."""
    if product in SC_2026:
        if len(d) >= 6 and d[0] in (0x42, 0x45, 0x47):
            return "down" if struct.unpack_from("<I", d, 2)[0] & 0x10000 else "up"
        if len(d) >= 2 and d[0] in (0x46, 0x79) and d[1] == 2:
            return "connect"
    elif product in SC_2015 and len(d) >= 16 and d[:2] == b"\x01\x00":
        if d[2] == 1:
            return "down" if struct.unpack_from("<I", d, 8)[0] & 0x2000 else "up"
        if d[2] == 3 and d[4] == 2:
            return "connect"
    return None


def find_devices():
    """{path: Valve product id, or None for an ordinary gamepad}"""
    out = {}
    for p in glob.glob(f"{SYS}/class/hidraw/hidraw*"):
        try:
            m = re.search(r"HID_ID=\w+:(\w+):(\w+)", Path(p, "device/uevent").read_text())
        except OSError:
            continue
        if m and int(m[1], 16) == VALVE and int(m[2], 16) in SC_2026 | SC_2015:
            out[f"{DEV}/{os.path.basename(p)}"] = int(m[2], 16)
    for p in glob.glob(f"{SYS}/class/input/event*"):
        try:
            words = Path(p, "device/capabilities/key").read_text().split()
        except OSError:
            continue
        bits = 0
        for w in words:
            bits = bits << 64 | int(w, 16)
        # Real gamepads only (BTN_SOUTH), so a stray code never matches a keyboard.
        if bits >> 0x130 & 1:
            out[f"{DEV}/input/{os.path.basename(p)}"] = None
    return out


def watch_guide(cfg):
    if not cfg["trigger_on_guide_button"]:
        while True:
            time.sleep(3600)
    ev = struct.Struct("llHHi")
    fds, down = {}, {}
    next_scan = 0.0

    def fire():
        threading.Thread(target=turn_on, args=(cfg,), daemon=True).start()

    while True:
        now = time.monotonic()
        if now >= next_scan:
            next_scan = now + 3
            have = {p for p, _ in fds.values()}
            for path, product in find_devices().items():
                if path in have:
                    continue
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue
                fds[fd] = (path, product)
        if not fds:
            time.sleep(3)
            continue
        for fd in select.select(list(fds), [], [], 3)[0]:
            path, product = fds[fd]
            try:
                while True:
                    d = os.read(fd, 256 if product else ev.size * 64)
                    if not d:
                        raise OSError("gone")
                    if product:
                        what = parse_report(product, d)
                        if what == "connect":
                            if cfg["trigger_on_controller_connect"]:
                                fire()
                        elif what:
                            if what == "down" and not down.get(fd):
                                fire()
                            down[fd] = what == "down"
                    else:
                        for _, _, t, code, val in ev.iter_unpack(d[:len(d) // ev.size * ev.size]):
                            if t == 1 and val == 1 and code == cfg["guide_button_code"]:
                                fire()
            except BlockingIOError:
                pass
            except OSError:
                os.close(fd)
                del fds[fd]
                down.pop(fd, None)
        time.sleep(0.05)    # the kernel buffers reports; this keeps CPU use near zero


def watch_wake(cfg):
    if not cfg["trigger_on_wake"]:
        while True:
            time.sleep(3600)

    # BOOTTIME counts time asleep and MONOTONIC does not, so a jump means resume.
    def slept():
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)

    last = slept()
    while True:
        time.sleep(1)
        cur = slept()
        if cur - last > 1:
            turn_on(config())
        last = cur


def status(cfg):
    log("TV:", cfg["tv_ip"], "input:", cfg["input_id"], "MAC:", tv_mac(cfg), "paired:", KEY_FILE.exists())
    devs = find_devices()
    for path, product in sorted(devs.items()):
        ok = "readable" if os.access(path, os.R_OK) else "NO PERMISSION"
        log(" ", path, f"Steam Controller {product:04x}" if product else "gamepad", ok)
    if not any(devs.values()):
        log("  no Steam Controller found")


def main():
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    cfg = config()
    if cmd in ("on", "boot"):
        sys.exit(0 if turn_on(cfg) else 1)
    elif cmd == "hdmi":
        with TV(cfg["tv_ip"]) as tv:
            tv.switch(cfg["input_id"])
    elif cmd == "test":
        turn_off(cfg)
        time.sleep(15)
        sys.exit(0 if turn_on(cfg) else 1)
    elif cmd in ("off", "pair", "status", "watch-guide", "watch-wake"):
        {"off": turn_off, "pair": pair, "status": status,
         "watch-guide": watch_guide, "watch-wake": watch_wake}[cmd](cfg)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main()
    except (OSError, TVError) as e:
        sys.exit(f"ERROR: {e}")
    except KeyboardInterrupt:
        pass
