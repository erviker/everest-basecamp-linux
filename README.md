# Everest Base Camp for Linux

Native Linux companion software for the **Mountain Everest Max** mechanical keyboard (USB `3282:0001`), written independently from documented HID behavior.

No proprietary Mountain binaries, DLLs, firmware blobs, or artwork are included in this repository.

## Features

- **Modern Qt 6 Control Center**: Sidebar navigation, live connection pill, segmented `P1..P5` profile switcher, Game Mode toggle, active Media Dock app badge, and dark card layout
- **Lighting control**: All hardware effects (Static, Color Wave, Tornado, Breathing, Reactive, Matrix, Custom, Yeti, Off) with color pickers, dual color and rainbow modes, live brightness and speed readouts, direction, fill all keys, and optional flash save
- **Per key RGB painter**: Interactive ANSI and ISO Norwegian (`Æ`, `Ø`, `Å`, `< >`, ISO Enter) keyboard canvas with hover tooltips, click and drag painting, and right click erase
- **Key remapping and macros**: Remap keys to other keys, modifier shortcuts (Ctrl, Shift, Alt, Win), media controls, mouse buttons, profile switches, disable, or reset, plus multi step onboard macros with readable key names and tap helper
- **Numpad display keys (D1 to D4)**: 72x72 RGB565 upload with original badge/text generator or custom image picker, slot mapping (`1..5`) read/write, and Linux PC action execution on press (command, MPRIS media via `playerctl`, PipeWire volume via `wpctl`, profile switch, session lock via `loginctl`, open URL)
- **Media Dock integration**: Full support for all 8 dial apps (Clock/Stopwatch/Timer, Profile, Lighting Mode, Volume, Brightness, PC Info, rolling 60 s APM counter, and Custom Mode host actions), show/hide menu toggles, accent color, display brightness sync, turn off timer, pixel shift, `Timer End` desktop notifications, 240x204 screensaver upload/reset, live 128x32 profile banner preview and upload, and opt in subdevice firmware probing
- **Daemon and CLI**: Background Unix domain socket daemon (`${XDG_RUNTIME_DIR}/everest-basecamp.sock`) paired with full CLI control and optional `--direct` fallback

## Safety

Firmware update, bootloader, sector erase, sector write, and factory flash reset commands are intentionally **not implemented**. See [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Installation

### udev Rules (required for non-root access)

```bash
sudo cp packaging/99-everest-max.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

### Nix Flake / NixOS

```bash
nix build
nix run
```

Or import `nixosModules.default` from `flake.nix` and set `services.everest-basecamp.enable = true`.

### Python / pip

```bash
pip install .
```

## Usage

```bash
everest-basecamp info
everest-basecamp info --subdevices
everest-basecamp profile set 1
everest-basecamp game-mode on
everest-basecamp lighting set static --color "#00aaff" --brightness 80
everest-basecamp lighting set wave --rainbow --speed 60 --direction right
everest-basecamp display-key-slots --get
everest-basecamp display-key-slots --set 1 1 1 1
everest-basecamp dock sync-clock
everest-basecamp dock status
everest-basecamp dock menus --enable clock,volume,pc_info,apm,custom_mode
everest-basecamp dock color "#f3cc23"
everest-basecamp dock brightness --sync
everest-basecamp dock banner 1 --text "WORK"
everest-basecamp daemon
everest-basecamp gui
```

Pass `--direct` to bypass the background daemon socket and open the `hidraw` device directly (when the daemon is stopped).

## Related Project

For clean room Rust firmware libraries, ST7789V display driver, SPI flash layout, and offline `.solidyear` tooling, see `everest-firmware-rs`.

## License

Copyright (c) 2026 Jørgen Erviksæter

Licensed under the GNU General Public License v3.0 only (`GPL-3.0-only`). See [LICENSE](LICENSE).
