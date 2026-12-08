import asyncio
import os
import pwd
import signal
import subprocess
import time

import decky_plugin

try:
    from decky import emit as decky_emit
except Exception:
    decky_emit = getattr(decky_plugin, "emit", None)

PLUGIN_DIR = getattr(decky_plugin, "DECKY_PLUGIN_DIR", None) or os.environ.get(
    "DECKY_PLUGIN_DIR"
)
RUNTIME_DIR = getattr(
    decky_plugin, "DECKY_PLUGIN_RUNTIME_DIR", None
) or os.environ.get("DECKY_PLUGIN_RUNTIME_DIR")
USER_HOME = getattr(decky_plugin, "DECKY_USER_HOME", None) or os.environ.get(
    "DECKY_USER_HOME"
)
USER_STAT = os.stat(USER_HOME)
USER_UID = USER_STAT.st_uid
USER_GID = USER_STAT.st_gid
USER_NAME = pwd.getpwuid(USER_UID).pw_name
USER_RUNTIME = f"/run/user/{USER_UID}"

UNIT_DIR = os.path.join(USER_HOME, ".config", "systemd", "user")
UNIT_NAME = "steam-powerkey.service"
UNIT_PATH = os.path.join(UNIT_DIR, UNIT_NAME)
WANTS_DIR = os.path.join(UNIT_DIR, "default.target.wants")
WANTS_PATH = os.path.join(WANTS_DIR, UNIT_NAME)
UNIT_TEMPLATE = os.path.join(PLUGIN_DIR, "service", "steam-powerkey.service")
SERVICE_SCRIPT = os.path.join(PLUGIN_DIR, "service", "steam-powerkey.py")
PYTHON = "/usr/bin/python3"

ACTION_FILE = os.path.join(RUNTIME_DIR, "action")
PID_FILE = os.path.join(RUNTIME_DIR, "input.pid")
SOCKET_FILE = os.path.join(RUNTIME_DIR, "input.sock")


def log(msg):
    decky_plugin.logger.info(f"steam-powerkey: {msg}")


def chown_user(path):
    try:
        os.chown(path, USER_UID, USER_GID, follow_symlinks=False)
    except (OSError, NotImplementedError):
        pass


def ensure_user_owner(path, parents=False):
    chown_user(path)
    if not parents:
        return
    stop = USER_HOME.rstrip(os.sep)
    current = os.path.dirname(path)
    while current and current != stop and current.startswith(stop + os.sep):
        chown_user(current)
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent


def userctl(*args):
    env = os.environ.copy()
    env["XDG_RUNTIME_DIR"] = USER_RUNTIME
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={USER_RUNTIME}/bus"
    attempts = [
        ["systemctl", "--user", *args],
        ["systemctl", f"--machine={USER_NAME}@.host", "--user", *args],
    ]
    last = None
    for cmd in attempts:
        try:
            result = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception as exc:
            log(f"{' '.join(cmd)} exception: {exc}")
            continue
        last = result
        if result.returncode == 0:
            return result
    return last


def report(args, result):
    if result is None:
        return
    out = (result.stdout or "").strip().replace("\n", " ")[:80]
    err = (result.stderr or "").strip().replace("\n", " ")[:120]
    log(f"systemctl --user {' '.join(args)} rc={result.returncode} {out} {err}")


def install_service():
    try:
        with open(UNIT_TEMPLATE) as f:
            unit = f.read()
        unit = (
            unit.replace("@PYTHON@", PYTHON)
            .replace("@SERVICE@", SERVICE_SCRIPT)
            .replace("@RUNTIME@", RUNTIME_DIR)
        )
        os.makedirs(UNIT_DIR, exist_ok=True)
        ensure_user_owner(UNIT_DIR, parents=True)
        with open(UNIT_PATH, "w") as f:
            f.write(unit)
        chown_user(UNIT_PATH)
        os.makedirs(WANTS_DIR, exist_ok=True)
        chown_user(WANTS_DIR)
        try:
            os.symlink(UNIT_PATH, WANTS_PATH)
        except FileExistsError:
            pass
        chown_user(WANTS_PATH)
        log(f"service unit installed for {USER_HOME}")
    except OSError:
        decky_plugin.logger.exception("steam-powerkey: install unit failed")
        return
    for args in (("daemon-reload",), ("enable", "--now", UNIT_NAME), ("restart", UNIT_NAME)):
        report(args, userctl(*args))


def remove_service():
    for args in (("disable", "--now", UNIT_NAME), ("daemon-reload",)):
        report(args, userctl(*args))
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmdline = f.read().replace(b"\0", b" ")
            if b"steam-powerkey.py" in cmdline:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    except (OSError, ValueError):
        pass
    for path in (PID_FILE, ACTION_FILE, WANTS_PATH, UNIT_PATH):
        try:
            os.unlink(path)
        except OSError:
            pass
    log("service unit removed")


class Plugin:
    async def _main(self):
        self._server = None
        try:
            if os.path.exists(SOCKET_FILE):
                os.unlink(SOCKET_FILE)
            self._server = await asyncio.start_unix_server(
                self._handle_action, path=SOCKET_FILE
            )
            os.chmod(SOCKET_FILE, 0o600)
            chown_user(SOCKET_FILE)
            log(
                f"event socket ready at {SOCKET_FILE}, emit={'yes' if decky_emit else 'no'}"
            )
        except Exception:
            decky_plugin.logger.exception("steam-powerkey: event socket setup failed")
        install_service()
        log(f"bridge ready on {ACTION_FILE}")

    async def _handle_action(self, reader, writer):
        try:
            data = await reader.readline()
            action = data.decode(errors="replace").strip()
            if action in ("menu", "power") and decky_emit is not None:
                await decky_emit("steam_powerkey_action", action)
                log(f"emitted {action}")
            else:
                log(f"ignored action {action!r} (emit available: {decky_emit is not None})")
        except Exception:
            decky_plugin.logger.exception("steam-powerkey: action handler failed")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _unload(self):
        remove_service()
        server = getattr(self, "_server", None)
        if server is not None:
            server.close()
            try:
                await server.wait_closed()
            except Exception:
                pass
        try:
            os.unlink(SOCKET_FILE)
        except OSError:
            pass
        log("bridge unloaded")

    async def poll_action(self):
        try:
            with open(ACTION_FILE) as f:
                lines = f.read().splitlines()
        except OSError:
            return None
        try:
            os.unlink(ACTION_FILE)
        except OSError:
            pass
        if len(lines) < 2 or lines[0] not in ("menu", "power"):
            return None
        try:
            stamp = float(lines[1])
        except ValueError:
            return None
        if time.time() - stamp > 2.0:
            return None
        return lines[0]

    async def clear_actions(self):
        try:
            os.unlink(ACTION_FILE)
        except OSError:
            pass
        return True