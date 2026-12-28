# Mountain Everest Max HID Protocol Specification

Reverse engineered from `BaseCamp_V1.9.9.msi` (`SDKDLL.dll`, `BaseCamp.Service.exe`, and `BaseCamp.UI.dll` bundled inside `BaseCamp.UI.exe`) for USB device `3282:0001` (`Mountain Mountain Everest Keyboard`).

## Out of Scope (Safety Boundary)

The following `SDKDLL.dll` exports modify device firmware or perform destructive flash operations and are intentionally **not implemented or invoked**:

- `StartFWUpdate` / `StartIAP_FWUpdate` / `OpenIAP_USBDriver` / `CloseIAP_USBDriver`
- `EraseSectorMem` / `WriteSectorMem` / `ReadSectorMemory`
- `ResetFlash` / `ResetDevice`

## USB Transport

- Vendor ID: `0x3282`, Product ID: `0x0001`
- Interface 3 (`hid-generic`, vendor usage page `0xFF00`)
- Report size: 64 bytes (Input, Output, and Feature), with no Report ID in the descriptor
- On Linux `hidraw`, writes and `HIDIOCSFEATURE`/`HIDIOCGFEATURE` ioctls prepend a single `0x00` report ID byte (65 bytes total)

### Standard Command/Reply (Output + Input Reports)

- Commands are sent as 64 byte Output reports (65 bytes on `hidraw` with leading `0x00`).
- Replies arrive as 64 byte Input reports. Failure is signaled by leading bytes `FF AA`.
- Default timeout in `SDKDLL.dll` (`0x1000be60`): `600 ms` (`0x258`). Special timeouts:
  - `SwitchProfile`: `950 ms` (`0x3B6`)
  - `SaveFlash`: `1300 ms` (`0x514`)
  - `SetExtendInfo`: `2800 ms` (`0xAF0`)
  - `ResetKeys` / `ResetEffects`: `3000 ms` (`0xBB8`)
  - `ResetMMDockPic` / `ResetNumpadPic`: `5000 ms` (`0x1388`)
  - `SetSyncEffect` / `GetMacroContent`: `1000 ms` (`0x3E8`)

### Feature Report Commands (`AA 55 ...`)

Sent via `HIDIOCSFEATURE(65)` and polled via `HIDIOCGFEATURE(65)`:

| Command | Packet (64 bytes, zero padded) | Purpose |
|---|---|---|
| Select Target | `AA 55 21 <target>` | `0`=keyboard, `1`=Media Dock info, `2`=Numpad info, `3`=Media Dock pic flash, `4`=Numpad pic flash |
| Get Device Info | `AA 55 80` | Returns `vid` (`u16 LE`), `pid` (`u16 LE`), `fwVer` (`u16 LE`), `bootloadVer` (`u16 LE`) |
| Query Pic Status | `AA 55 22` | Returns echoed cmd at `reply[2]`, status at `reply[3]` (`FA`=OK, `FB`=busy, `FE`=error), and active target at `reply[4]` |
| Start Pic Update | `AA 55 10 <len:3LE> <csum:2LE> 00 00 <mode:1> <pic:1> <sub:1>` | Initiates RGB565 LE picture upload (`0x1000c2a0`, `mode=0x02` for per-profile pictures, `0x03` for shared gallery uploads with `pic` `0..29`) |
| Reset Device | `AA 55 7F` | Reboots the TKL MCU (`0x1000d550`). Not an abort and never sent by this project. During a transfer it counts as image data |

Subdevice VID/PID verified in `GetSubDeviceInfo` (`0x10005e30`):
- Subdevice 0 (Media Dock): `0x060B:0x7A1F`
- Subdevice 1 (Numpad): `0x060B:0x7A20`

## Device Query and Extended Info Commands

| Command | Packet | Notes |
|---|---|---|
| `GetFWInfo` | `11 00` | Returns `fwVer:u16`, `undef:u16`, `sizeProfile:u8`, `effModeIdx:u8`, `curProfile:u8`, `effMenuIdx:u8` (`SDKDLL` decrements `sizeProfile` byte[4] when > 0) |
| `GetFWLayout` | `11 12` | Returns layout byte at offset 4 (`0x00`..`0x02`) |
| `GetExtendInfo` | `11 14 00 00` | Returns 29 byte `FW_EXTEND_INFO` struct |
| `SetExtendInfo` | `11 14 00 01 <29 bytes>` | Writes 29 byte `FW_EXTEND_INFO` struct (timeout `2800 ms`) |
| `APEnable` | `11 80 00 00 <0\|1>` | Enables host software mode for dock clock/stats |
| `SetPCInfo` | `11 81 <metric_lo> <metric_hi> <val_lo> <val_hi>` | Exact `SDKDLL` `0x10009180` writes `[0x11, 0x81, metric_lo, metric_hi, val_lo, val_hi]`, where `metric` is `0`=CPU, `1`=GPU, `2`=Disk, `3`=Internet, `4`=RAM, `5`=KPM (`0..100` except KPM `0..999`) |
| `ResetMMDockPic` | `13 41 00 00 <mask>` | Resets dock image(s) to default (`1`=screensaver, `63`=all, timeout `5000 ms`, `SDKDLL` `0x10009f50`) |
| `SetEQInfo` | `11 82 00 00 <21 bytes>` | 21 byte audio EQ hook (`SDKDLL` `0x10009230`, unused by Base Camp v1.9.9 UI) |
| `SetVolumeInfo` | `11 83 00 00 <0..100>` | Updates Media Dock volume screen |
| `SetClockInfo` | `11 84 00 01 00 00 <month> <day> <hour> <min> <sec> <isDigital> <is12hr>` | Syncs Media Dock clock (`SDKDLL` `0x100093c0`) |
| `GetClockInfo` | `11 84 00 00` | Reads `isDigital` at reply byte `11` and `is12hr` at reply byte `12` (`SDKDLL` `0x10009490`) |
| `SetDisplayKeyPic` | `1C 00 00 00 <d1> <d2> <d3> <d4>` | Exact `SDKDLL` `0x10009000` writes `[0x1C, 0x00, 0x00, 0x00, d1, d2, d3, d4]`. Per-key picture mode: `0` = active profile image, `1..30` = shared gallery override (`0xA4000 + (slot - 1) * 0x3000`), values `> 30` clamped to `0` by Numpad firmware |
| `GetDisplayKeyPic` | `1C 00 00 01` | Reads per-key picture mode for D1..D4 (`0` = active profile, `1..30` = shared gallery override) |
| `SetSyncEffect` | `12 <0\|1> 00 00 <delayMs>` | Enables sync effect |
| `SetMainBrightness` | `12 <2\|3>` | `2`=off, `3`=on |
| `EnableKeyFunc` | `12 <4\|5>` | `4`=off, `5`=on |
| `SetGameMode` / `GetGameMode` | `12 06 00 01 <status>` / `12 06 00 00` | Game mode flag |
| `SetIndicatorLed` / `GetIndicatorLed` | `12 07 00 01 <0\|1>` / `12 07 00 00` | Indicator LED state |

### `FW_EXTEND_INFO` (29 bytes, packed LE)

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | `byMMDockPlug` (bit0 right, bit1 left) |
| 1 | 1 | `byMMDockShowMenu` (bits 0..7: Clock, Profile, Lighting, Volume, Brightness, PCInfo, APM, CustomMode) |
| 2 | 1 | `byMMDockMenuIndex` (nibble scheme `(bit + 1) << 4 \| sub_item`: `0x11..0x15` (`17..21`)=Clock/Stopwatch/Timer, `0x21..0x25` (`33..37`)=Profile `1..5`, `0x31..0x39` (`49..57`)=Lighting effect, `0x41` (`65`)=Volume, `0x51` (`81`)=Brightness, `0x61..0x65` (`97..101`)=CPU/GPU/Disk/Net/RAM, `0x71` (`113`)=APM, `0x82` (`130`)=Custom Mode) |
| 3..5 | 3 | `MMDockColor` (`r`, `g`, `b`) |
| 6 | 1 | `byMMDockScreenSetup` (bit0=enable screensaver, bit1=enable turn off, bits 4..7=screensaver type: `0`=Image, `1`=AnalogClock, `2`=DigitalClock, `3`=Stopwatch, `4`=Timer, `7`=Volume, `8`=Brightness, `9`=CPU, `10`=GPU, `11`=HDD, `12`=Net, `13`=RAM, `14`=APM) |
| 7..8 | 2 | `wMMDockScreenSaver` (seconds, max `1800`) |
| 9..10 | 2 | `wMMDockTurnOff` (seconds, max `1800`) |
| 11..15 | 5 | `byMMDockShowProfile[5]` (unique 1..5 per slot, bitmask low nibble) |
| 16 | 1 | `byNumpadPlug` (bit0 right, bit1 left) |
| 17 | 1 | `byPixelShiftTime` (max `200`) |
| 18 | 1 | `byMMDockDBClick` (default `50`) |
| 19..28 | 10 | `exBrightness[5]` pairs of `(byMMDockBrightness, byNumpadBrightness)` (`bit 7 = 0` syncs with keyboard LEDs, `bit 7 = 1` sets independent `0..100%` brightness in bits `0..6`) |

## Lighting Commands

| Effect | Effect ID | Menu Slot |
|---|---|---|
| Static | `0` | `0` |
| Breathing | `1` | `3` |
| Reactive | `3` | `4` |
| Color Wave | `4` | `1` |
| Yeti | `6` | `7` |
| Tornado | `7` | `2` |
| Matrix | `9` | `5` |
| Custom | `10` | `6` |
| Off | `12` | `8` |

- `SwitchProfile(profile 1..5, slot 0..8)`: `14 00 00 00 <profile> <slot>` (timeout `950 ms`)
- `ChangeEffect(EffData)`: `14 2C <62 bytes>`
- `ChangeBlockEffect(BlockData)`: `14 2C <62 bytes>` (Wave directions: `6`, `2`, `4`, `0`. Tornado directions: `10`, `9`)
- `SwitchToCustomizeEffect(brightness)`: `14 2C 0A 00 FF <brightness> FF FF ...` (bytes 4..63 filled with `0xFF`)
- `ChangeCustomizeStatic(126 RGB colors)`: 7 packets of `14 2C 00 01 <packetIdx 0..6> 4B 00 <57 bytes>`
- `SaveFlash(slot 0..8)`: `13 55 00 00 <slot>` (timeout `1300 ms`)

### UI Speed (0 to 100) to Firmware Speed (`SDKDLL` `0x10005950`)

| UI Speed | 0..12 | 13..37 | 38..62 | 63..87 | 88..100 |
|---|---|---|---|---|---|
| Wave (`4`), Tornado (`7`) | `10` | `9` | `8` | `7` | `6` |
| Breathing (`1`), Reactive (`3`, `5`, `11`) | `5` | `4` | `3` | `1` | `0` |
| Matrix (`9`) | `20` | `15` | `10` | `5` | `0` |
| Yeti (`6`) | `10` | `7` | `5` | `3` | `0` |

## Keys and Macros

- `ChangeKey(src_dll_id, value)`: `14 20 <src> 00 <val_lo> <val_hi>` (`0`=disable, `255`=default, key `dll_id`=remap, `180..188`=media, `257..261, 304, 305`=mouse, `160..164, 210..212`=profile, `128`=shutdown, `129`=sleep, `195`=calc)
- `ChangeShortcutKey(src_dll_id, target_dll_id, mods)`: `14 21 <src> 00 <target> <mods>` (`mods`: Ctrl=`1`, Shift=`2`, Alt=`4`, Win=`8`)
- `SetFullMacroData`: header `14 18 <mode> 00 <repeats>` followed by chunks of `15 <src> <count<=15> <more 0|1> <4-byte entries>` where each entry is `[key_byte, (page<<4)|action, delay_lo, delay_hi]`
- `SetLaunchContent`: chunks of up to 60 bytes: `17 <src> <chunk_len> <step> <bytes>` (`step`: `0`=single packet, `1`=first of many, `2`=middle, `3`=last)
- `GetMacroContent`: `11 02 00 01 <profile> <matrix_id> <interval>` (timeout `1000 ms`)

## Image Transfers (RGB565 Little Endian)

- Media Dock screensaver (`byTargetDev=0`, `byTargetPic=1`): `240×204` (`97920` bytes = `0x17E80`)
- Media Dock status banner (`byTargetDev=0`, `byTargetPic=2..6`): `128×32` (`8192` bytes = `0x2000`)
- Numpad Display Keys D1 to D4 (`byTargetDev=1`, `byTargetSubItem=0..3`, `byTargetPic=1..5`, `pic_mode=0x02`): `72×72` (`10368` bytes = `0x2880`)
- Numpad shared gallery (`byTargetDev=1`, `byTargetSubItem=0`, `pic_mode=0x03`, `byTargetPic=0..29`): `72×72`, selected per key via `SetDisplayKeyPic` values `1..30`
- Conversion: top to bottom, left to right, RGB565 little endian: `((R >> 3) << 11) | ((G >> 2) << 5) | (B >> 3)`
- Sequence (`0x1000c2a0` / `0x1000c710` / `0x1000cad0`): `SelectTarget(3 or 4)` -> `QueryPicStatus(0x22)` -> `StartPicUpdate(0x10)` (replies keep the `AA 55 <cmd>` prefix with status at `reply[3]`) -> wait for sector erase -> send 64 byte feature report chunks until all bytes sent (`AA 55 10 <status> <rx_bytes:3LE> [<csum:2LE> <commit:1>]`, accepting `0xFC` or `0xFA` with matching cumulative byte count, retrying `0xFB` busy, see below for failures) -> `SelectTarget(0)`
- Interrupted transfers: while a transfer is active, all feature reports count as image data and output commands get `FF AA`. The exception is output command `1D 00` (`SDKDLL` `0x1000a1c0`), which aborts the transfer. The SDK sends it on failure and retries the whole upload once

### Numpad SPI NOR flash map (verified from `tkl_v57.bin` and `numpad_v20.bin`)

- `0x50000 + key * 0x3000` (`key` `0..3`): factory default D1..D4 images
- `0x50000 + profile * 0xC000 + key * 0x3000` (`profile` `1..5`, `0xC000` per profile, `0x3000` per key): per-profile custom images spanning `0x5C000..0x97FFF`
- `0xA4000 + slot * 0x3000` (`slot` `0..29`): shared gallery images

`SetDisplayKeyPic` (`1C`) picture modes: `0` = active profile image (the active profile's custom image when its custom-image bitmask bit is set, else the factory default), `1..30` = shared gallery override for gallery slot `value - 1`. Values above `30` are clamped to `0` by the Numpad firmware. On commit (`0xFA`) the TKL sets the custom-image bitmask (`0x200002f0 + profile - 1`) and refreshes the Numpad LCD.

## Asynchronous Input Reports

- Report `0x01`: key press bitfield (`byte = 1 + (code >> 3)`, `bit = code & 7`). Key coordinates verified from `SDKDLL.dll` embedded XML:
  - Media Dock buttons & dial: `Next` (`34:0`), `Prev` (`34:1`), `Play/Pause` (`34:3`), `Mute` (`34:4`), `Scroll R` (`34:5`), `Scroll L` (`34:6`), `MENU` (`41:6`)
  - Hardware notifications (excluded from APM count): `Change GameMode` (`37:1`), `Change Effect` (`37:3`), `Brightness +` (`37:6`), `Brightness -` (`38:1`), `Reset Default` (`38:7`), `Profile 1..5` (`39:1..5`), `Timer End` (`40:7`), `MENU Change` (`41:7`)
  - Numpad display keys `D1..D4`: `42:1..4`
- Reports `0x02`..`0x0A`: hardware state notifications. Wait-matching for command replies ignores reports `0x01`..`0x0A` so events are never mistaken for ACKs.

## Base Camp v1.9.9 Key Table Fixes

- In `EverestDataHelper.GetEverestKeys_Norwegian`, three entries (`§` dll_id `1`, `+` dll_id `12`, `\` dll_id `13`) shipped with `DLLMatrixIndex` values colliding with `F1` (`9`), `F11` (`99`), and `F12` (`108`). The Everest matrix uses column stride 9 (`col 0`: `0..5`, `col 1`: `9..14`, `col 11`: `99..104`, `col 12`: `108..111`). `data/keys_iso_no.json` corrects those three matrix indices to `1`, `100`, and `109`.
- In both `GetEverestKeys_English` and `GetEverestKeys_Norwegian`, `Play/Pause` (`dll_id` `183`) shipped with `matrix_id` `183` instead of `26`. `SDKDLL.dll` XML (`<BUTTON_27>0x10B,1,22,26,183,Play/ Pause,61</BUTTON_27>`) and `MessageHandler.cs` confirm `26`, fixed in both `keys_ansi.json` and `keys_iso_no.json`.
