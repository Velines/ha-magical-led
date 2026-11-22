# Magical LED Home Assistant Integration

Custom [Home Assistant](https://www.home-assistant.io/) integration for BLE LED controllers compatible with **py-magical-led** / Magical LED Android app protocol.

> **Status:** initial implementation. Tested against the `py-magical-led` API shape; real hardware behavior depends on your controller/firmware/profile.

## Features

- HACS-compatible custom component (`custom_components/magical_led`)
- Graphical config flow: scan for devices or enter address/UUID manually
- Bluetooth discovery support (when HA Bluetooth sees a compatible advertisement)
- Light entity: power, brightness, RGB
- Effect select: app effects (Off, Flashing, Hot Wheels, Meteor, Chase, Explosion) + library effects (XMAS 01-02, XMAS 01-02 static)
- Speed number: raw device speed (0-255)
- Animation wire speed number: buffered transfer speed (1-10)
- Diagnostic sensors: firmware version, reported type, grid size, storage capability/support, last operation
- Refresh device info button
- Custom animation storage in Home Assistant (save/delete definitions)
- Services for live frame playback, buffered animation playback, persistent store (guarded), and library effect run/store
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

- **Scan for devices**: uses `magical_led.scan()` to list compatible BLE advertisements.
- **Enter address manually**: Bluetooth address (Linux/Windows) or CoreBluetooth UUID (macOS).

### Options

- **Allow persistent device writes (destructive)**: disabled by default. Persistent store operations overwrite the controller's single custom animation slot. The service also requires `overwrite=true`.

## Entities

| Entity | Description |
|---|---|
| Light | Power, brightness, RGB color. Optimistic state. |
| Select: Effect | App effects + XMAS 01-02 and static XMAS 01-02 library effects. |
| Number: Speed | Raw 0-255 speed sent with effect/speed commands. |
| Number: Animation wire speed | Raw 1-10 wire speed used by buffered/play/store services. |
| Button: Refresh device info | Reads version/topology/storage capabilities. |
| Sensor: Firmware version | Diagnostic. |
| Sensor: Reported type | Diagnostic STYPE. |
| Sensor: Grid size | Diagnostic WxH and pixel count. |
| Sensor: Storage support | Diagnostic; attributes include capability flags. |
| Sensor: Last operation | Diagnostic last command/error. |

## Services

### Save/delete custom animations in HA (no device write)

`magical_led.save_custom_animation`

```yaml
service: magical_led.save_custom_animation
data:
  animation_name: my_anim
  fps: 1
  wire_speed: 10
  frames:
    - [[[255,0,0],[0,0,0]], [[0,255,0],[0,0,0]]] # example shape; use your device grid
```

`magical_led.delete_custom_animation` removes it from HA storage.

### Live playback (not persistent)

`magical_led.play_frames` - host-streamed live frames from Home Assistant. Accepts `frames` or `animation_name`.

- `fps` controls live timing (service allows `0.1..30`). `fps: 0.1` means one update every 10 seconds.
- FPS is a **best-effort ceiling**, not a guaranteed atomic frame rate; BLE/host timing can cause drift.
- `play_frames` holds the device BLE command lock while running, so long/continuous playback can block other commands.
- For static single-frame images, FPS has little practical effect.

### Buffered playback (temporary, verified profiles)

`magical_led.play_animation` - controller-managed temporary animation. No persistent save.

- Uses `wire_speed` (1-10, controller/device timing), **not** `fps`.
- Best for autonomous device playback on verified profiles; frame timing is device-side and not specified as exact seconds.

### Persistent store (destructive, guarded)

`magical_led.store_animation` and `magical_led.store_library_effect` require:

1. Integration option **Allow persistent device writes (destructive)** enabled.
2. Service call with `overwrite: true`.

The controller protocol has one unaddressed custom slot and no inventory/backup. On verified profiles, saved speed may not be retained after power loss (firmware limitation observed by py-magical-led).

### Library effects

`magical_led.run_library_effect` runs `XMAS 01..02` and `XMAS 01..02 static` via `Strip.play_effect`.
`magical_led.store_library_effect` persists a library effect via `Strip.store_effect`.

## Limitations / Safety

- **No reliable device state readback**: state is optimistic and restored from HA state. External control (app/another client) can cause drift.
- **BLE single-connection**: commands are serialized per device; do not control the same device from another app simultaneously.
- **Persistent writes are destructive**: one custom slot, no backup/readback inventory. Keep the option disabled unless needed.
- **Verified profile checks**: py-magical-led refuses unsafe storage/buffered operations on unverified profiles.
- **Write completion != visual acceptance**: commands may complete at transport level but render differently; failed/cancelled sequences may leave partial state.
- **Animation capacity**: depends on device format; oversized payloads are rejected before content writes.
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
