# Decky Steam Powerkey

Decky plugin for Steam Big Picture that remaps the device power key on touchscreen handhelds and tablets lacking physical Steam/Guide buttons:

* **Short press:** Toggles the Steam side menu.
* **Long press (≥ 1s):** Opens the power options menu.
* **Wake-from-sleep suppression:** Ignores only the initial wake power-key event (detected within 0.5s and suppressed until release) so subsequent presses work normally.

## Compatibility

Intended for custom `gamescope-session-steam` setups where no handheld power-key daemon is installed (`gamescope-session-plus` itself does not handle the power key).

**Do not install** on systems that already run a power-key handler such as `steamos-manager`, `Handheld Daemon (hhd)`, or `InputPlumber`:

* SteamOS
* BazziteOS
* ArmadaOS
* ChimeraOS, Nobara handheld editions, and other handheld-oriented distributions

Running both creates duplicate `KEY_POWER` listeners and causes conflicts (e.g., a short press simultaneously suspending the device and opening the Steam menu).

## How it works

* **Managed user service:** On plugin load, a companion systemd user unit is generated from `service/` and enabled automatically; on unload, it is disabled and removed.
* **Event-driven IPC:** The service sends `menu` / `power` events over a Unix socket in the plugin runtime directory to the backend, which forwards them to the Steam frontend via `decky.emit` (`steam_powerkey_action`).
* **Session-aware inhibition:** While Steam Big Picture is active, the service holds a `handle-power-key` inhibitor so `logind` does not intercept the key, and syncs with Steam's current menu state before toggling. In desktop mode, the service stays idle and preserves normal system power-key behavior.
* **Smart wake filtering:** Detects a wall-clock vs. monotonic clock jump after `select()` returns, then suppresses only the first power-key press within the next 0.5s until its release—avoiding arbitrary multi-second input lockouts.

## Requirements

* Decky Loader v3
* Decky user added to the `input` group
* `/usr/bin/python3`, `systemctl`, and `systemd-inhibit`

## Install

Install the plugin zip via Decky Loader, or extract the directory to:

```bash
~/homebrew/plugins/steam-powerkey

```

Reload plugins in Decky (or restart Steam) to automatically install and start the companion service.

## Uninstall

Uninstall via Decky Loader so the unload hook disables and removes the companion service cleanly. If you removed the plugin directory manually, clean up the residual service with:

```bash
systemctl --user disable --now steam-powerkey.service
rm -f ~/.config/systemd/user/steam-powerkey.service

```

## Test / Logs

```bash
python3 ~/homebrew/plugins/steam-powerkey/service/steam-powerkey.py --test-menu
python3 ~/homebrew/plugins/steam-powerkey/service/steam-powerkey.py --test-power
journalctl --user -u steam-powerkey.service
journalctl -u plugin_loader.service

```

## License

MIT
