# Magical LED Home Assistant Integration

Custom [Home Assistant](https://www.home-assistant.io/) integration for BLE LED controllers compatible with **py-magical-led** / Magical LED Android app protocol.

## Features

- HACS-compatible custom component (`custom_components/magical_led`)
- Uses Home Assistant's built-in `bluetooth` integration (`bleak_retry_connector` + proxy support) with `BleakScanner` fallback
- Graphical config flow: scan for devices or enter address/UUID manually, plus Bluetooth discovery
- **Light entity** with power, brightness, RGB color, and native `LightEntityFeature.EFFECT` support
- **Dynamic library effects** loaded from `py-magical-led` (`XMAS 01`, `XMAS 02`, `XMAS 01 static`, `XMAS 02 static`, plus any custom effects added to the library)
- **Persist effect** toggle (`switch`): play the same effect temporarily (default) or store it persistently on the controller
- **Continuous auto-reconnect**: retries every 15 s on connection loss, marks the device `unavailable` after 15 minutes (backing off to 60 s retries), and automatically re-sends the last stored state on reconnect (controlled by the **Resend state on reconnect** diagnostic switch, enabled by default)
- **Temporary manual disconnect**: pressing **Disconnect (10 min)** disconnects cleanly and automatically reconnects after 10 minutes
- **Automatic clock sync** on each BLE connect, plus **Sync clock** button & service
- **Weekly on/off schedule** controls: native `time`, `switch`, and `select` entities, `Schedule` diagnostic sensor, and `magical_led.set_schedule` service
- **Built-in controller presets**: `Controller animation` (`Animation 1..25`) and `Controller image` (`Image 1..25`)
- **Mounting orientation & direction**: `flip_x`, `flip_y`, `transpose` in integration options + `Effect direction` (`right`/`left`) select
- **Custom animation editor card** (`custom:magical-led-card`) with 2D pixel painting, local in-browser animation preview, PNG/GIF import, live/buffered playback, and guarded persistent store
- **Saved animation** select entity synced with HA animation storage
- **Auto-cancellation** of active live pixel streaming whenever a new command arrives
- **Home Assistant diagnostics** download (`diagnostics.py`)
- Optimistic state restore across HA restarts

## Installation (HACS)

1. Add this repository as a custom repository in HACS (type: Integration).
2. Install **Magical LED**.
3. Restart Home Assistant.
4. Go to **Settings > Devices & services > Add integration > Magical LED**.

## Installation (manual)

Copy `custom_components/magical_led` into your Home Assistant `config/custom_components/` directory and restart HA.

## Configuration

When adding the integration, you can:

- **Scan for devices**: checks Home Assistant's Bluetooth discoveries and falls back to `magical_led.scan()`.
- **Enter address manually**: Bluetooth address (Linux/Windows) or CoreBluetooth UUID (macOS).

### Options

- **Allow persistent device writes (destructive)**: disabled by default for the `store_animation` / `store_library_effect` services (which also require `overwrite: true`).
- **Mirror horizontally (`flip_x`)**, **Flip vertically (`flip_y`)**, **Swap X and Y axes (`transpose`)**: device-level mounting orientation applied automatically to library effects.

## Entities

| Entity | Category | Description |
|---|---|---|
| Light | Primary | Power, brightness, RGB color, and native effect selector. |
| Select: Effect | Primary | App effects + dynamically loaded `py-magical-led` library effects. |
| Select: Saved animation | Primary | Play HA-saved custom animations (respects `Persist effect`). |
| Select: Controller animation / image | Primary | Select built-in `ANIM 1..25` / `IMAG 1..25` presets. |
| Number: Speed | Primary | Raw 0–255 speed for app effects. |
| Number: Animation wire speed | Primary | UI 1–10 speed (1=slow, 10=fast) for buffered playback. |
| Button: Turn on / Turn off / Resend stored state | Primary | Explicit power and state-resync actions. |
| Switch: Persist effect | Config | Toggle temporary (off) vs. persistent (on) effect storage. |
| Select: Effect direction | Config | `right` or `left` for library effects. |
| Time: Schedule on / off time | Config | Controller weekly timer on/off time (`SCHD`). |
| Switch: Schedule on / off enabled | Config | Enable/disable controller weekly on/off timer. |
| Select: Schedule on / off days | Config | `Daily`, `Weekdays`, `Weekends`, individual weekdays, or custom. |
| Switch: Resend state on reconnect | Diagnostic | Re-send last stored state after reconnecting (enabled by default). |
| Button: Connect / Disconnect (10 min) | Diagnostic | Explicit BLE connect or 10-minute temporary disconnect. |
| Button: Sync clock / Refresh device info | Diagnostic | Sync controller `TIME` or re-read version/topology/schedule. |
| Binary sensor: Connected | Diagnostic | BLE connection status, RSSI, reconnect count, timestamps. |
| Sensors (disabled by default) | Diagnostic | Firmware version (with SPI/OTA attrs), reported type, grid size, storage support, schedule, last operation, RSSI, reconnect count, last connected/disconnected. |

## Services

- `magical_led.connect`, `magical_led.disconnect` (disconnects for 10 minutes), `magical_led.turn_on`, `magical_led.turn_off`, `magical_led.resend_state`
- `magical_led.refresh_device_info`, `magical_led.sync_clock`, `magical_led.set_schedule`
- `magical_led.save_custom_animation`, `magical_led.delete_custom_animation`
- `magical_led.play_frames` (live, `fps: 0.1..30`, `repeat: null` for continuous; auto-cancelled on new commands)
- `magical_led.play_animation` (temporary buffered, `wire_speed: 1..10`)
- `magical_led.store_animation` (persistent, requires `overwrite: true` + option enabled)
- `magical_led.run_library_effect` (optional `persist: true|false`, defaults to **Persist effect** switch)
- `magical_led.store_library_effect` (persistent, requires `overwrite: true` + option enabled)

## Limitations / Safety

- **No reliable color/effect readback**: state is optimistic and restored from HA state; external control (Android app) can cause drift.
- **BLE single-connection**: commands are serialized per device; do not control the same device from another app simultaneously.
- **Persistent writes are destructive**: the controller has one custom slot and no backup/readback inventory. On verified profiles, saved speed is not retained after power loss (firmware limitation).
- **Verified profile checks**: `py-magical-led` refuses unsafe buffered/persistent operations on unverified firmware profiles.
- **Photosensitive warning**: effects/animations can flash.

## Development

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .[dev]
pytest
ruff check .
```

## License

MIT - see [LICENSE](LICENSE).
