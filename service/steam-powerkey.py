#!/usr/bin/env python3
import glob
import os
import re
import select
import socket
import struct
import subprocess
import sys
import time

EV_KEY = 1
KEY_POWER = 116
LONG_PRESS = 1.0
WAKE_KEY_WINDOW_SECONDS = 0.5
WAKE_KEY_MAX_HOLD_SECONDS = 5.0
SUSPEND_GAP_THRESHOLD = 1.0

RUNTIME_DIR = os.environ.get("STEAM_POWERKEY_RUNTIME") or os.path.join(
    os.path.expanduser("~"), "homebrew", "data", "steam-powerkey"
)
ACTION_FILE = os.path.join(RUNTIME_DIR, "action")
PID_FILE = os.path.join(RUNTIME_DIR, "input.pid")
SOCKET_FILE = os.path.join(RUNTIME_DIR, "input.sock")
STEAM_PID_FILES = [
    os.path.join(os.path.expanduser("~"), ".steam", "steam.pid"),
    os.path.join(os.path.expanduser("~"), ".local", "share", "Steam", "steam.pid"),
]


def log(msg):
    print(f"steam-powerkey: {msg}", flush=True)


def _resume_gap_detected(wall_delta, mono_delta):
    return wall_delta - mono_delta > SUSPEND_GAP_THRESHOLD


def acquire_singleton():
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return False
    except (OSError, ValueError):
        pass
    try:
        os.makedirs(os.path.dirname(PID_FILE), exist_ok=True)
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    return True


def release_singleton():
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
        if pid == os.getpid():
            os.unlink(PID_FILE)
    except (OSError, ValueError):
        pass


def _event_from_block(block):
    handlers = re.search(r"Handlers=(.*)", block)
    if not handlers:
        return None
    events = re.findall(r"event(\d+)", handlers.group(1))
    if not events:
        return None
    return f"/dev/input/event{events[0]}"


def _supports_key_power(block):
    match = re.search(r"^B:\s*KEY=([0-9a-fA-F ]+)$", block, re.M)
    if not match:
        return False
    words = [int(word, 16) for word in match.group(1).strip().split()]
    word_bits = struct.calcsize("L") * 8
    reversed_words = list(reversed(words))
    index, bit = divmod(KEY_POWER, word_bits)
    return index < len(reversed_words) and bool(
        reversed_words[index] & (1 << bit)
    )


def find_power_device():
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().strip().split("\n\n")
        for block in blocks:
            name = re.search(r'Name="([^"]+)"', block)
            if (
                name
                and re.search(r"(power|pwr|pon)", name.group(1), re.I)
                and _supports_key_power(block)
            ):
                event = _event_from_block(block)
                if event:
                    return event
        for block in blocks:
            if _supports_key_power(block):
                event = _event_from_block(block)
                if event:
                    return event
    except OSError:
        pass
    for pattern in ("*pwrkey-event", "*power-event", "*pwrbtn-event", "*button-event"):
        for path in glob.glob("/dev/input/by-path/" + pattern):
            if os.path.exists(path):
                return os.path.realpath(path)
    return "/dev/input/event0"


def steam_big_picture_pid():
    for pid_file in STEAM_PID_FILES:
        try:
            with open(pid_file) as f:
                pid = int(f.read().strip())
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ")
            if b"-steamdeck" in cmd or b"-gamepadui" in cmd:
                return pid
        except (OSError, ValueError):
            continue
    return None


def send_action(action):
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(1.0)
        sock.connect(SOCKET_FILE)
        sock.sendall((action + "\n").encode())
        sock.close()
        log(f"sent {action}")
        return True
    except OSError as exc:
        log(f"socket send failed: {exc}")
        return False


def write_action(action):
    if send_action(action):
        return
    try:
        os.makedirs(RUNTIME_DIR, exist_ok=True)
        temp = ACTION_FILE + ".tmp"
        with open(temp, "w") as f:
            f.write(f"{action}\n{time.time():.3f}\n")
        os.replace(temp, ACTION_FILE)
        log(f"action {action} (file fallback)")
    except OSError as exc:
        log(f"failed to write action: {exc}")


def listen():
    device = find_power_device()
    log(f"listening on {device}")
    try:
        fd = os.open(device, os.O_RDONLY)
    except OSError as exc:
        log(f"failed to open {device}: {exc}")
        return
    press_start = None
    long_fired = False
    last_wall = time.time()
    last_mono = time.monotonic()
    wake_pending_until = 0.0
    suppress_wake_key = False
    wake_release_deadline = 0.0
    try:
        while steam_big_picture_pid() is not None:
            try:
                ready, _, _ = select.select([fd], [], [], 0.1)
                now_wall = time.time()
                now_mono = time.monotonic()
                wall_delta = now_wall - last_wall
                mono_delta = now_mono - last_mono
                gap = wall_delta - mono_delta
                if _resume_gap_detected(wall_delta, mono_delta):
                    wake_pending_until = now_mono + WAKE_KEY_WINDOW_SECONDS
                    suppress_wake_key = False
                    wake_release_deadline = 0.0
                    press_start = None
                    long_fired = False
                    log(
                        "resume detected (wall-monotonic gap "
                        f"{gap:.1f}s); looking for wake power key"
                    )
                last_wall = now_wall
                last_mono = now_mono
                if ready:
                    data = os.read(fd, 24 * 64)
                    for offset in range(0, len(data) - 23, 24):
                        _sec, _usec, ev_type, code, value = struct.unpack_from(
                            "qqHHi", data, offset
                        )
                        if ev_type != EV_KEY or code != KEY_POWER:
                            continue
                        now = time.monotonic()
                        if wake_pending_until and now > wake_pending_until:
                            wake_pending_until = 0.0
                        if suppress_wake_key:
                            if value == 0:
                                suppress_wake_key = False
                                wake_release_deadline = 0.0
                                log("wake power key released")
                            continue
                        if wake_pending_until and now <= wake_pending_until:
                            if value == 0:
                                wake_pending_until = 0.0
                                continue
                            suppress_wake_key = True
                            wake_release_deadline = now + WAKE_KEY_MAX_HOLD_SECONDS
                            wake_pending_until = 0.0
                            log("suppressed wake power key")
                            continue
                        if value == 1 and press_start is None:
                            press_start = now
                            long_fired = False
                        elif value == 0 and press_start is not None:
                            if not long_fired:
                                write_action("menu")
                            press_start = None
                if suppress_wake_key and time.monotonic() > wake_release_deadline:
                    suppress_wake_key = False
                    wake_release_deadline = 0.0
                    log("wake power key release timeout")
                if press_start is not None and not long_fired:
                    if time.monotonic() - press_start >= LONG_PRESS:
                        write_action("power")
                        long_fired = True
            except (OSError, InterruptedError) as exc:
                log(f"input read error: {exc}")
                break
    finally:
        os.close(fd)
        log("stopped listening")


def main():
    if not acquire_singleton():
        log("another input instance is running")
        return
    try:
        log(f"waiting for Steam Big Picture (runtime {RUNTIME_DIR})")
        while True:
            pid = steam_big_picture_pid()
            if pid is None:
                time.sleep(2.0)
                continue
            log(f"Steam Big Picture detected (pid {pid})")
            subprocess.run(
                [
                    "systemd-inhibit",
                    "--what=handle-power-key",
                    "--who=decky-steam-powerkey",
                    "--why=Power key opens the Steam menu",
                    "--mode=block",
                    "/usr/bin/python3",
                    os.path.abspath(__file__),
                    "--listen",
                ],
                check=False,
            )
            time.sleep(1.0)
    finally:
        release_singleton()


if __name__ == "__main__":
    if "--listen" in sys.argv:
        listen()
    elif "--test-menu" in sys.argv:
        write_action("menu")
    elif "--test-power" in sys.argv:
        write_action("power")
    else:
        main()