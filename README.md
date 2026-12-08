# Decky Steam Powerkey

Decky plugin for Steam Big Picture that remaps the device power key:

- Short press: toggles the Steam menu (open if closed, close if open).
- Long press (>= 1 second): opens the power options menu.
- After resuming from system sleep, only the wake power-key event is ignored (identified within 0.5s and suppressed until release); later presses work normally.

## Compatibility

This plugin targets custom `gamescope-session-steam` setups where no handheld power-key daemon is installed. `gamescope-session-plus` itself does not handle the power key.

Do not install this plugin on systems that already ship a power-key handler such as `steamos-manager`, `Handheld Daemon (hhd)`, `InputPlumber`, or equivalent services:
- SteamOS (`steamos-manager` + Valve hardware support)
- BazziteOS (hhd / InputPlumber)
- ArmadaOS (built-in handheld power/key service)
- ChimeraOS, Nobara handheld editions, and other systems with hhd / InputPlumber / equivalent power-key daemons

Running both this plugin and such a service creates duplicate `KEY_POWER` listeners and can cause conflicts, such as a short press both suspending the device and opening the Steam menu.

## How it works

The plugin ships a companion user-level systemd service. On plugin load, the service unit is generated from this plugin's `service/` directory and installed under the user's systemd configuration; on plugin unload it is disabled and removed automatically.

The service opens a Unix socket in the plugin runtime directory and sends `menu` / `power` actions to the plugin backend. The backend forwards them to the Steam frontend with `decky.emit`; the frontend listens for `steam_powerkey_action` and performs the toggle or opens the power menu. No polling is used.

The service only listens while Steam Big Picture is running. It holds a `handle-power-key` inhibitor so the power key is not handled by logind. Before toggling, the frontend queries Steam's `GetOpenSideMenu()` state so a menu opened by touch or a controller is closed by the next power-key press.

Wake-from-sleep suppression detects a wall-clock/monotonic gap after `select()` returns, then suppresses only the first power-key press that arrives in the next 0.5s and waits for its release. It does not discard arbitrary key presses for a fixed multi-second window.

In desktop mode the service stays idle and the power key keeps its normal system behavior.

## Requirements

- Decky Loader v3
- The Decky user must be in the `input` group
- `/usr/bin/python3`, `systemctl` and `systemd-inhibit` on the system

## Install

Install the plugin zip through Decky Loader, or place the unpacked directory under:

```
~/homebrew/plugins/steam-powerkey
```

Then reload plugins in Decky (or restart Steam). The companion service is installed automatically.

## Uninstall

Uninstall through Decky Loader so the plugin's unload hook runs and removes the companion service. Removing the plugin directory directly does not run the unload hook.

## Test / logs

```
python3 ~/homebrew/plugins/steam-powerkey/service/steam-powerkey.py --test-menu
python3 ~/homebrew/plugins/steam-powerkey/service/steam-powerkey.py --test-power
journalctl --user -u steam-powerkey.service
journalctl -u plugin_loader.service
```

## License

MIT
