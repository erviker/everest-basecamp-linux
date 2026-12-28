# Everest Base Camp for Linux

Native Linux companion software for the **Mountain Everest Max** mechanical keyboard (USB `3282:0001`), written independently from documented HID behavior.

No proprietary Mountain binaries, DLLs, firmware blobs, or artwork are included in this repository.

## Features

- **Industrial Qt 6 Control Center**: Anodized gunmetal and warm amber hardware utility with left navigation rail, live connection indicator, segmented profile switcher, Game Mode toggle, AI Hooks dialog, and active Media Dock readout
- **Lighting control**: All hardware effects (Static, Color Wave, Tornado, Breathing, Reactive, Matrix, Custom, Yeti, Off) with color pickers, dual color and rainbow modes, live brightness and speed readouts, direction, fill all keys, and optional flash save
- **Per key RGB painter**: Interactive ANSI and ISO Norwegian (`Æ`, `Ø`, `Å`, `< >`, ISO Enter) keyboard canvas with hover tooltips, click and drag painting, and right click erase
- **Key remapping and macros**: Category filtered and searchable key binding panel with live chord preview, one click Restore Default and Disable actions, live keyboard macro recording (fixed or real timing), plain text expansion, step reordering, batch delay editing, and total duration readout
- **Numpad display keys (D1 to D4)**: 72x72 RGB565 OLED strip showing live previews and action summaries, 4 badge styles (`framed`, `solid_bar`, `minimal`, `split`), 13 built in geometric vector icons, 2 line text support, full background/text/accent color pickers, 5 hardware presets, Upload All 4 action, picture mode mapping (`0` = active profile, `1..30` = shared gallery), and contextual Linux PC action hints
- **AI hooks and built in MCP server**: Macro DSL compiler (`Ctrl+Shift+C, wait:50, Enter`), validated JSON config patching, pluggable local CLI command hooks or OpenAI compatible endpoints (API key read from environment variable only), GUI AI Hooks assistant dialog, and stdio JSON-RPC 2.0 MCP server (`everest-basecamp mcp`)
- **Media Dock integration**: Full support for all 8 dial apps (Clock/Stopwatch/Timer, Profile, Lighting Mode, Volume, Brightness, PC Info, rolling 60 s APM counter, and Custom Mode host actions), show/hide menu toggles, accent color, display brightness sync, turn off timer, pixel shift, `Timer End` desktop notifications, 240x204 screensaver upload/reset, live 128x32 profile banner preview and upload, and opt in subdevice firmware probing
- **Daemon and CLI**: Background Unix domain socket daemon (`${XDG_RUNTIME_DIR}/everest-basecamp.sock`) paired with full CLI control and optional `--direct` fallback

## Safety

Firmware update, bootloader, sector erase, sector write, and factory flash reset commands are intentionally **not implemented**. See [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Installation

### udev Rules (required for non-root access)

```bash
sudo rm -f /etc/udev/rules.d/99-everest-max.rules
sudo cp packaging/70-everest-max.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Replug the keyboard afterwards. The rule gives the user logged in at the machine access to the vendor interface only. The interfaces that carry keystrokes stay readable by root only. An older `99-everest-max.rules` let every member of `users` read them, so remove it.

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
everest-basecamp display-key-slots --set 0 0 0 0
everest-basecamp dock sync-clock
everest-basecamp dock status
everest-basecamp dock menus --enable clock,volume,pc_info,apm,custom_mode
everest-basecamp dock color "#f3cc23"
everest-basecamp dock brightness --sync
everest-basecamp dock banner 1 --text "WORK"
everest-basecamp keys list --query mute
everest-basecamp macro --key F1 --sequence "Ctrl+Shift+C, wait:50, Enter" --dry-run
everest-basecamp config schema
everest-basecamp config patch '{"game_mode": false}'
everest-basecamp ai plan "Bind F1 to Ctrl+Shift+C then Enter"
everest-basecamp mcp
everest-basecamp daemon
everest-basecamp gui
```

### MCP Integration

Add the built in stdio MCP server to any MCP compatible client:

```json
{
  "mcpServers": {
    "everest-basecamp": {
      "command": "everest-basecamp",
      "args": ["mcp"]
    }
  }
}
```

MCP clients can never bind a key to a command or URL, change an existing one, or edit the `ai` section. AI plans need your approval for command and URL bindings: a confirmation dialog in the GUI, or `everest-basecamp ai apply --allow-commands` in the CLI. A plan can never edit the `ai` section. The API key is only sent over https or to this machine.

### Plugins

Plugins are optional and none is enabled from the start. The keyboard features above work the same without them.

```bash
everest-basecamp plugin list
everest-basecamp plugin enable alerts
everest-basecamp plugin disable alerts
```

Enabling takes effect at once if the daemon is running. Other Python packages can add plugins through the entry point group `everest_basecamp.plugins`, pointing at a subclass of `everest_basecamp.plugins.Plugin`. A plugin runs with your user rights, so only install ones you trust. MCP and AI config patches cannot enable plugins.

### Alerts

The `alerts` plugin turns the whole keyboard one colour and gives D1 to D4 other pictures and actions until the alert ends. Each alert is a file in `~/.config/everest-basecamp/alerts/`. Start with [docs/examples/example-alert.json](docs/examples/example-alert.json):

```bash
mkdir -p ~/.config/everest-basecamp/alerts
cp docs/examples/example-alert.json ~/.config/everest-basecamp/alerts/
everest-basecamp alert list
everest-basecamp alert raise example-alert
everest-basecamp alert clear example-alert
```

| Field | Meaning |
| :--- | :--- |
| `name` | Same as the file name without `.json` |
| `color` | Keyboard colour as `#RRGGBB` |
| `priority` | Whole number, the highest shows first, then the newest (default `0`) |
| `ttl_sec` | Seconds until the alert ends by itself (optional) |
| `keys` | `"1"` to `"4"` with the badge fields of a display key or `image_path`, plus `action_type` and `action_value` |

Action types are those of normal display keys (`command`, `url`, `media`, `volume`, `profile`, `lock`, `none`) and `dismiss`, which ends the alert. Keys the alert leaves out keep their normal picture and action. A key does nothing for 0.7 seconds after its picture changes, so a press meant for the old picture cannot trigger the new action.

Raising an active alert again renews its time limit. `alert clear` without a name ends all of them. Lighting changes made while an alert shows are applied when it ends.

Icons are stored in the 30 shared gallery slots of the keyboard and replace pictures other software put there, except those on your normal keys. A new icon takes 5 to 7 seconds to upload, so alert icons are uploaded ahead of time as long as there are free slots. Run `everest-basecamp alert preload` after changing alert files, and add `--forget` if a key ever shows the wrong picture, for example after using another keyboard.

If the daemon does not know the current lighting, it has to reload the profile when an alert ends, which writes to the flash memory of the keyboard. Setting the lighting once from the app or CLI, saved to flash, avoids that.

Any script can raise an alert, either with the command above or with one line of JSON on the daemon socket:

```bash
echo '{"cmd": "plugin", "plugin": "alerts", "action": "raise", "name": "example-alert"}' \
  | socat - UNIX-CONNECT:"$XDG_RUNTIME_DIR/everest-basecamp.sock"
```

## Direct Mode

Pass `--direct` to bypass the background daemon socket and open the `hidraw` device directly (when the daemon is stopped).

## Related Project

For clean room Rust firmware libraries, ST7789V display driver, SPI flash layout, and offline `.solidyear` tooling, see `everest-firmware-rs`.

## License

Copyright (c) 2026 Jørgen Erviksæter

Licensed under the GNU General Public License v3.0 only (`GPL-3.0-only`). See [LICENSE](LICENSE).
