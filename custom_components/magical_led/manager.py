"""Connection and command manager for Magical LED devices."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from magical_led import Strip, scan
from magical_led.frames import FrameMapping

from .const import APP_EFFECTS, LIBRARY_EFFECTS

_LOGGER = logging.getLogger(__name__)


@dataclass
class MagicalLedState:
    """Optimistic device state."""

    is_on: bool | None = None
    brightness: int | None = None  # 0-255
    rgb: tuple[int, int, int] | None = None
    speed: int = 128
    wire_speed: int = 10
    effect: str = "Off"
    last_operation: str = "idle"
    last_error: str | None = None
    available: bool = False
    connected: bool = False
    rssi: int | None = None
    reconnect_count: int = 0
    last_connect_at: str | None = None
    last_disconnect_at: str | None = None


@dataclass
class MagicalLedDeviceInfo:
    """Device metadata read from controller."""

    version: str | None = None
    reported_type: str | None = None
    width: int | None = None
    height: int | None = None
    pixel_count: int | None = None
    temporary_buffer_verified: bool | None = None
    persistent_save_verified: bool | None = None
    startup_speed_retained: bool | None = None

    @property
    def grid_size(self) -> str | None:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return None


@dataclass
class MagicalLedRuntimeData:
    """Runtime data for a config entry."""

    manager: MagicalLedManager
    state: MagicalLedState = field(default_factory=MagicalLedState)
    device_info: MagicalLedDeviceInfo = field(default_factory=MagicalLedDeviceInfo)
    animations: dict[str, dict[str, Any]] = field(default_factory=dict)


class MagicalLedManager:
    """Serialize BLE access to a Magical LED strip."""

    def __init__(self, hass, address: str, name: str) -> None:
        self.hass = hass
        self.address = address
        self.name = name
        self.state: MagicalLedState | None = None
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._client: Any = None
        self._strip: Strip | None = None
        self._listeners: list[callable] = []

    def add_listener(self, callback) -> callable:
        self._listeners.append(callback)

        def _remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _remove

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def async_scan(self, timeout: float = 8.0):
        """Scan for compatible devices."""
        return await scan(timeout=timeout)

    async def async_disconnect(self) -> None:
        """Disconnect persistent BLE client."""
        async with self._connect_lock:
            client = self._client
            self._client = None
            self._strip = None
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Error disconnecting from %s", self.address, exc_info=True)
            if self.state is not None:
                self.state.connected = False
                self.state.last_disconnect_at = datetime.now(UTC).isoformat()
                self._notify()

    async def async_connect(self, state: MagicalLedState) -> None:
        """Explicitly establish BLE connection."""
        async with self._lock:
            state.last_operation = "connect"
            state.last_error = None
            self._notify()
            try:
                await self._ensure_connected()
                state.available = True
                state.connected = self._client is not None and self._client.is_connected
                state.last_operation = "connect: ok"
            except Exception as err:  # noqa: BLE001
                state.available = False
                state.connected = False
                state.last_error = str(err)
                state.last_operation = f"connect: {err}"
                _LOGGER.warning("Magical LED %s connect failed: %s", self.address, err)
                raise
            finally:
                self._notify()

    def _on_disconnect(self, _client) -> None:
        """Handle unexpected disconnect."""
        _LOGGER.debug("Magical LED %s disconnected", self.address)
        self._client = None
        self._strip = None
        if self.state is not None:
            self.state.connected = False
            self.state.available = False
            self.state.last_disconnect_at = datetime.now(UTC).isoformat()
            self._notify()

    async def _ensure_connected(self) -> Strip:
        """Return a connected strip, reconnecting if needed."""
        if self._strip is not None and self._client is not None and self._client.is_connected:
            return self._strip

        async with self._connect_lock:
            if self._strip is not None and self._client is not None and self._client.is_connected:
                return self._strip

            # Clean up stale client
            old_client = self._client
            self._client = None
            self._strip = None
            if old_client is not None:
                with contextlib.suppress(Exception):
                    await old_client.disconnect()

            from bleak import BleakClient, BleakScanner

            device = await BleakScanner.find_device_by_address(self.address, timeout=20)
            if device is None:
                raise ConnectionError(f"Device not found: {self.address}")

            client = BleakClient(device, timeout=20, disconnected_callback=self._on_disconnect)
            await client.connect()
            try:
                strip = Strip(client)
            except Exception:
                with contextlib.suppress(Exception):
                    await client.disconnect()
                raise

            self._client = client
            self._strip = strip
            if self.state is not None:
                self.state.connected = True
                self.state.available = True
                self.state.reconnect_count += 1
                self.state.last_connect_at = datetime.now(UTC).isoformat()
                self.state.rssi = getattr(device, "rssi", None)
            _LOGGER.debug("Connected to Magical LED %s", self.address)
            self._notify()
            return strip

    async def async_probe(self) -> MagicalLedDeviceInfo:
        """Connect, read device info; keep connection for reuse."""
        async with self._lock:
            strip = await self._ensure_connected()
            return await self._read_info(strip)

    async def _read_info(self, strip: Strip) -> MagicalLedDeviceInfo:
        info = MagicalLedDeviceInfo()
        try:
            raw = await strip.read_version()
            info.version = raw.rstrip(b"\x00").decode("ascii", errors="backslashreplace")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to read version: %s", err)
        try:
            topo = await strip.read_topology(timeout=10)
            info.reported_type = topo.reported_type
            info.width = topo.width
            info.height = topo.height
            info.pixel_count = topo.pixel_count
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to read topology: %s", err)
        try:
            caps = await strip.read_storage_capabilities()
            info.temporary_buffer_verified = caps.temporary_buffer_verified
            info.persistent_save_verified = caps.persistent_save_verified
            info.startup_speed_retained = caps.startup_speed_retained
            if info.reported_type is None:
                info.reported_type = caps.controller_type
            if info.width is None:
                info.width = caps.width
                info.height = caps.height
                info.pixel_count = caps.width * caps.height
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to read storage capabilities: %s", err)
        return info

    async def async_execute(self, state: MagicalLedState, operation: str, func, *args, **kwargs):
        """Execute a command against the strip with locking and state updates."""
        async with self._lock:
            state.last_operation = operation
            state.last_error = None
            self._notify()
            try:
                strip = await self._ensure_connected()
                result = await func(strip, *args, **kwargs)
                state.available = True
                state.connected = self._client is not None and self._client.is_connected
                state.last_operation = f"{operation}: ok"
                self._notify()
                return result
            except Exception as err:  # noqa: BLE001
                state.available = False
                state.connected = False
                state.last_error = str(err)
                state.last_operation = f"{operation}: error"
                # Drop broken connection so next command reconnects.
                await self.async_disconnect()
                self._notify()
                _LOGGER.exception("Magical LED operation failed: %s", operation)
                raise

    async def async_set_power(self, state: MagicalLedState, on: bool) -> None:
        async def _op(strip: Strip):
            await strip.set_power(on)

        await self.async_execute(state, f"power {'on' if on else 'off'}", _op)
        state.is_on = on
        self._notify()

    async def async_set_light(
        self,
        state: MagicalLedState,
        *,
        on: bool | None = None,
        brightness: int | None = None,
        rgb: tuple[int, int, int] | None = None,
    ) -> None:
        if on is False:
            await self.async_set_power(state, False)
            return

        # Explicit color change always becomes a static color.
        if rgb is not None:
            target_rgb = tuple(int(c) for c in rgb)
            target_brightness = (
                int(brightness) if brightness is not None else (state.brightness or 255)
            )

            async def _op(strip: Strip):
                await strip.set_color(*target_rgb, brightness=target_brightness)

            await self.async_execute(state, "set_color", _op)
            state.is_on = True
            state.brightness = target_brightness
            state.rgb = target_rgb
            state.effect = "Off"
            self._notify()
            return

        # Brightness-only change: preserve active effect.
        if brightness is not None:
            target_brightness = int(brightness)
            effect = state.effect

            if effect in APP_EFFECTS and effect != "Off":
                preset = APP_EFFECTS[effect]

                async def _op(strip: Strip):
                    await strip.set_effect(preset, brightness=target_brightness, speed=state.speed)

                await self.async_execute(state, f"brightness {target_brightness}", _op)
                state.is_on = True
                state.brightness = target_brightness
                self._notify()
                return

            if effect in LIBRARY_EFFECTS:

                async def _op(strip: Strip):
                    return await strip.play_effect(
                        effect,
                        brightness=target_brightness,
                        delivery="auto",
                        wire_speed=state.wire_speed,
                    )

                await self.async_execute(state, f"brightness {target_brightness}", _op)
                state.is_on = True
                state.brightness = target_brightness
                self._notify()
                return

            target_rgb = state.rgb or (255, 255, 255)

            async def _op(strip: Strip):
                await strip.set_color(*target_rgb, brightness=target_brightness)

            await self.async_execute(state, f"brightness {target_brightness}", _op)
            state.is_on = True
            state.brightness = target_brightness
            state.rgb = target_rgb
            if state.effect not in APP_EFFECTS and state.effect not in LIBRARY_EFFECTS:
                state.effect = "Off"
            self._notify()
            return

        # No brightness/rgb: plain turn on.
        if not state.is_on:
            await self.async_set_power(state, True)
        else:
            self._notify()

    async def async_set_effect(
        self,
        state: MagicalLedState,
        effect_name: str,
        *,
        app_effects: dict[str, int],
        library_effects: list[str],
        speed: int | None = None,
        wire_speed: int | None = None,
    ) -> None:
        speed = speed if speed is not None else state.speed
        wire_speed = wire_speed if wire_speed is not None else state.wire_speed
        if effect_name in app_effects:
            preset = app_effects[effect_name]

            async def _op(strip: Strip):
                if preset == 0:
                    rgb = state.rgb or (255, 255, 255)
                    bri = state.brightness or 255
                    await strip.set_color(*rgb, brightness=bri)
                else:
                    await strip.set_effect(preset, brightness=state.brightness, speed=speed)

            await self.async_execute(state, f"effect {effect_name}", _op)
            state.is_on = True
            state.effect = effect_name
            state.speed = speed
            state.wire_speed = wire_speed
            if preset == 0 and state.rgb is None:
                state.rgb = (255, 255, 255)
            self._notify()
            return

        if effect_name in library_effects:

            async def _op(strip: Strip):
                return await strip.play_effect(
                    effect_name,
                    brightness=state.brightness,
                    delivery="auto",
                    wire_speed=wire_speed,
                )

            await self.async_execute(state, f"play_effect {effect_name}", _op)
            state.is_on = True
            state.effect = effect_name
            state.wire_speed = wire_speed
            self._notify()
            return

        raise ValueError(f"Unknown effect: {effect_name}")

    async def async_set_speed(self, state: MagicalLedState, speed: int) -> None:
        async def _op(strip: Strip):
            await strip.set_speed(speed)

        await self.async_execute(state, f"speed {speed}", _op)
        state.speed = speed
        state.is_on = True
        self._notify()

    async def async_resend_state(self, state: MagicalLedState) -> None:
        """Re-send the current stored integration state to the device."""
        if state.is_on is False:
            await self.async_set_power(state, False)
            return

        effect = state.effect
        if effect in LIBRARY_EFFECTS:

            async def _op(strip: Strip):
                return await strip.play_effect(
                    effect,
                    brightness=state.brightness,
                    delivery="auto",
                    wire_speed=state.wire_speed,
                )

            await self.async_execute(state, f"resend {effect}", _op)
            state.is_on = True
            return

        if effect in APP_EFFECTS and APP_EFFECTS[effect] != 0:
            preset = APP_EFFECTS[effect]

            async def _op(strip: Strip):
                await strip.set_effect(preset, brightness=state.brightness, speed=state.speed)

            await self.async_execute(state, f"resend {effect}", _op)
            state.is_on = True
            return

        rgb = state.rgb or (255, 255, 255)
        brightness = state.brightness if state.brightness is not None else 255

        async def _op(strip: Strip):
            await strip.set_color(*rgb, brightness=brightness)

        await self.async_execute(state, "resend color", _op)
        state.is_on = True
        state.rgb = rgb
        state.brightness = brightness
        state.effect = "Off"

    async def async_refresh_device_info(
        self, state: MagicalLedState, info: MagicalLedDeviceInfo
    ) -> MagicalLedDeviceInfo:
        async def _op(strip: Strip):
            return await self._read_info(strip)

        new_info = await self.async_execute(state, "refresh_device_info", _op)
        for k, v in vars(new_info).items():
            setattr(info, k, v)
        return info

    async def async_play_frames(self, state: MagicalLedState, frames, **kwargs):
        async def _op(strip: Strip):
            return await strip.play_frames(frames, **kwargs)

        result = await self.async_execute(state, "play_frames", _op)
        state.is_on = True
        return result

    async def async_play_animation(self, state: MagicalLedState, frames, **kwargs):
        async def _op(strip: Strip):
            return await strip.play_animation(frames, **kwargs)

        result = await self.async_execute(state, "play_animation", _op)
        state.is_on = True
        return result

    async def async_store_animation(self, state: MagicalLedState, frames, **kwargs):
        async def _op(strip: Strip):
            return await strip.store_animation(frames, **kwargs)

        result = await self.async_execute(state, "store_animation", _op)
        state.is_on = True
        return result

    async def async_run_library_effect(self, state: MagicalLedState, name: str, **kwargs):
        async def _op(strip: Strip):
            return await strip.play_effect(name, **kwargs)

        result = await self.async_execute(state, f"run_library_effect {name}", _op)
        state.is_on = True
        state.effect = name
        return result

    async def async_store_library_effect(self, state: MagicalLedState, name: str, **kwargs):
        async def _op(strip: Strip):
            return await strip.store_effect(name, **kwargs)

        result = await self.async_execute(state, f"store_library_effect {name}", _op)
        state.is_on = True
        state.effect = name
        return result

    @staticmethod
    def build_mapping(mapping: dict[str, Any] | None) -> FrameMapping | None:
        if not mapping:
            return None
        return FrameMapping(
            transpose=bool(mapping.get("transpose", False)),
            flip_x=bool(mapping.get("flip_x", False)),
            flip_y=bool(mapping.get("flip_y", False)),
        )
