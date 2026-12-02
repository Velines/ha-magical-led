"""Connection and command manager for Magical LED devices."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any

from magical_led import Strip, scan
from magical_led.frames import FrameMapping

from .const import (
    APP_EFFECTS,
    MANUAL_DISCONNECT_RECONNECT_DELAY,
    RECONNECT_OFFLINE_RETRY_INTERVAL,
    RECONNECT_RETRY_INTERVAL,
    RECONNECT_UNAVAILABLE_TIMEOUT,
    SLIDER_DEBOUNCE_SECONDS,
    get_library_effects,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class MagicalLedState:
    """Optimistic device state."""

    is_on: bool | None = None
    brightness: int | None = None  # 0-255
    rgb: tuple[int, int, int] | None = None
    speed: int = 50
    wire_speed: int = 10
    effect: str = "Off"
    last_operation: str = "idle"
    last_error: str | None = None
    available: bool = True
    connected: bool = False
    rssi: int | None = None
    reconnect_count: int = 0
    last_connect_at: str | None = None
    last_disconnect_at: str | None = None
    reconnect_scheduled_at: str | None = None
    resend_on_reconnect: bool = True
    persist_effect: bool = False
    direction: str = "right"
    controller_animation: int | None = None
    controller_image: int | None = None


@dataclass
class MagicalLedDeviceInfo:
    """Device metadata read from controller."""

    version: str | None = None
    spi_version: int | None = None
    ota_version: int | None = None
    reported_type: str | None = None
    width: int | None = None
    height: int | None = None
    pixel_count: int | None = None
    temporary_buffer_verified: bool | None = None
    persistent_save_verified: bool | None = None
    startup_speed_retained: bool | None = None
    schedule: dict[str, Any] | None = None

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

    def __init__(
        self,
        hass,
        address: str,
        name: str,
        *,
        retry_interval: float = RECONNECT_RETRY_INTERVAL,
        offline_retry_interval: float = RECONNECT_OFFLINE_RETRY_INTERVAL,
        unavailable_timeout: float = RECONNECT_UNAVAILABLE_TIMEOUT,
        manual_reconnect_delay: float = MANUAL_DISCONNECT_RECONNECT_DELAY,
        debounce_seconds: float = SLIDER_DEBOUNCE_SECONDS,
    ) -> None:
        self.hass = hass
        self.address = address
        self.name = name
        self.state: MagicalLedState | None = None
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._client: Any = None
        self._strip: Strip | None = None
        self._notify_stack: contextlib.AsyncExitStack | None = None
        self._listeners: list[callable] = []
        self._retry_interval = retry_interval
        self._offline_retry_interval = offline_retry_interval
        self._unavailable_timeout = unavailable_timeout
        self._manual_reconnect_delay = manual_reconnect_delay
        self._debounce_seconds = debounce_seconds
        self._reconnect_task: asyncio.Task | None = None
        self._manual_reconnect_task: asyncio.Task | None = None
        self._unavailable_task: asyncio.Task | None = None
        self._live_task: asyncio.Task | None = None
        self._debounced_tasks: dict[str, asyncio.Task] = {}
        self._reconnect_event = asyncio.Event()
        self._bt_unsub: callable | None = None
        self._disconnected_since: float | None = None
        self._intentional_disconnect = False
        self._stopped = False
        self.default_mapping = FrameMapping()

    def async_start_bluetooth_callback(self) -> None:
        """Listen for passive BLE advertisements from this device for instant reconnect."""
        if self.hass is None or self._bt_unsub is not None:
            return
        try:
            from homeassistant.components import bluetooth
            from homeassistant.components.bluetooth import (
                BluetoothCallbackMatcher,
                BluetoothScanningMode,
            )

            self._bt_unsub = bluetooth.async_register_callback(
                self.hass,
                self._on_bluetooth_advertisement,
                BluetoothCallbackMatcher(address=self.address, connectable=True),
                BluetoothScanningMode.PASSIVE,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("HA bluetooth advertisement callback unavailable: %s", err)

    def _on_bluetooth_advertisement(self, service_info: Any, _change: Any) -> None:
        """Handle a passive BLE advertisement from our device."""
        if self._stopped:
            return
        rssi = getattr(service_info, "rssi", None)
        if self.state is not None and rssi is not None and self.state.rssi != rssi:
            self.state.rssi = rssi
            self._notify()
        # Ignore while connected or during a manual 10-minute disconnect pause.
        if self._client is not None and self._client.is_connected:
            return
        if self._manual_reconnect_task is not None and not self._manual_reconnect_task.done():
            return
        _LOGGER.debug("Saw BLE advertisement from %s; triggering reconnect", self.address)
        self._reconnect_event.set()
        self.start_reconnect_loop()

    def cancel_debounced(self, *keys: str) -> None:
        """Cancel pending debounced slider tasks (excluding the currently running task)."""
        current = asyncio.current_task()
        target_keys = keys if keys else tuple(self._debounced_tasks.keys())
        for key in target_keys:
            task = self._debounced_tasks.get(key)
            if task is not None and task is not current:
                self._debounced_tasks.pop(key, None)
                if not task.done():
                    task.cancel()

    def schedule_debounced(self, key: str, coro_factory) -> asyncio.Task:
        """Debounce rapid slider changes by coalescing calls under the same key."""
        existing = self._debounced_tasks.pop(key, None)
        if existing is not None and not existing.done():
            existing.cancel()

        async def _runner() -> None:
            try:
                if self._debounce_seconds > 0:
                    await asyncio.sleep(self._debounce_seconds)
                if not self._stopped:
                    await coro_factory()
            except asyncio.CancelledError:
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Debounced task %s failed: %s", key, err)
            finally:
                if self._debounced_tasks.get(key) is asyncio.current_task():
                    self._debounced_tasks.pop(key, None)

        task = self._create_task(_runner(), f"magical_led_debounce_{key}_{self.address}")
        self._debounced_tasks[key] = task
        return task

    def set_orientation(
        self, *, flip_x: bool = False, flip_y: bool = False, transpose: bool = False
    ) -> None:
        """Update the device's default mounting orientation mapping."""
        self.default_mapping = FrameMapping(
            transpose=bool(transpose), flip_x=bool(flip_x), flip_y=bool(flip_y)
        )

    def _create_task(self, coro, name: str) -> asyncio.Task:
        if self.hass is not None and hasattr(self.hass, "async_create_background_task"):
            return self.hass.async_create_background_task(coro, name=name)
        return asyncio.create_task(coro, name=name)

    def _cancel_task(self, attr: str) -> None:
        task: asyncio.Task | None = getattr(self, attr)
        setattr(self, attr, None)
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()

    async def _cancel_live_task(self) -> None:
        """Cancel any active continuous live-streaming task before running a new command."""
        task = self._live_task
        current = asyncio.current_task()
        if task is not None and not task.done() and task is not current:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if task is not current:
            self._live_task = None

    async def _cancel_all_tasks(self) -> None:
        current = asyncio.current_task()
        tasks: list[asyncio.Task] = []
        for attr in (
            "_reconnect_task",
            "_manual_reconnect_task",
            "_unavailable_task",
            "_live_task",
        ):
            task: asyncio.Task | None = getattr(self, attr)
            setattr(self, attr, None)
            if task is not None and not task.done() and task is not current:
                task.cancel()
                tasks.append(task)
        for task in list(self._debounced_tasks.values()):
            if not task.done() and task is not current:
                task.cancel()
                tasks.append(task)
        self._debounced_tasks.clear()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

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

    async def _close_notify_stack(self) -> None:
        stack = self._notify_stack
        self._notify_stack = None
        if stack is not None:
            with contextlib.suppress(Exception):
                await stack.aclose()

    def _on_notification(self, _raw: bytes, frame: bytes | None) -> None:
        """Observe shared FFF0 notifications while connected (thread-safe)."""
        if frame is None or self.state is None:
            return
        with contextlib.suppress(Exception):
            from magical_led import parse_power_notification

            reported_power = parse_power_notification(frame)
            if reported_power is not None and self.state.is_on != reported_power:
                self.state.is_on = reported_power
                if self.hass is not None and hasattr(self.hass, "loop"):
                    self.hass.loop.call_soon_threadsafe(self._notify)
                else:
                    self._notify()

    async def _drop_client(self) -> None:
        """Disconnect and clear the active BLE client without triggering reconnect."""
        async with self._connect_lock:
            await self._close_notify_stack()
            client = self._client
            self._client = None
            self._strip = None
            if client is not None:
                self._intentional_disconnect = True
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Error disconnecting from %s", self.address, exc_info=True)
                finally:
                    self._intentional_disconnect = False

    async def async_shutdown(self) -> None:
        """Stop all background reconnect tasks and disconnect cleanly."""
        self._stopped = True
        if self._bt_unsub is not None:
            with contextlib.suppress(Exception):
                self._bt_unsub()
            self._bt_unsub = None
        await self._cancel_all_tasks()
        await self._drop_client()
        if self.state is not None:
            self.state.connected = False
            self.state.reconnect_scheduled_at = None
            self._notify()

    async def async_disconnect(self, *, manual: bool = False) -> None:
        """Disconnect persistent BLE client.

        When manual=True (user pressed Disconnect), automatically reconnect after
        10 minutes.
        """
        self._cancel_task("_reconnect_task")
        self._cancel_task("_unavailable_task")
        self._cancel_task("_manual_reconnect_task")
        self.cancel_debounced()
        await self._cancel_live_task()
        self._disconnected_since = None
        await self._drop_client()
        if self.state is not None:
            self.state.connected = False
            self.state.last_disconnect_at = datetime.now(UTC).isoformat()
            if manual and not self._stopped:
                reconnect_at = datetime.now(UTC) + timedelta(seconds=self._manual_reconnect_delay)
                self.state.reconnect_scheduled_at = reconnect_at.isoformat()
                self.state.last_operation = "disconnect: ok (reconnects in 10 min)"
            else:
                self.state.reconnect_scheduled_at = None
            self._notify()
        if manual and not self._stopped:
            _LOGGER.info(
                "Magical LED %s disconnected manually; will reconnect in %.0f seconds",
                self.address,
                self._manual_reconnect_delay,
            )
            self._manual_reconnect_task = self._create_task(
                self._manual_reconnect_loop(),
                f"magical_led_manual_reconnect_{self.address}",
            )

    async def async_connect(self, state: MagicalLedState) -> None:
        """Explicitly establish BLE connection."""
        connected = False
        async with self._lock:
            state.last_operation = "connect"
            state.last_error = None
            self._notify()
            try:
                await self._ensure_connected()
                state.available = True
                state.connected = self._client is not None and self._client.is_connected
                state.last_operation = "connect: ok"
                connected = state.connected
            except Exception as err:  # noqa: BLE001
                state.connected = False
                state.last_error = str(err)
                state.last_operation = f"connect: {err}"
                _LOGGER.warning("Magical LED %s connect failed: %s", self.address, err)
                self.start_reconnect_loop()
                raise
            finally:
                self._notify()
        if connected:
            await self._maybe_resend_state_on_reconnect()

    def _on_disconnect(self, _client) -> None:
        """Handle unexpected disconnect callback from Bleak."""
        if self._intentional_disconnect or self._stopped:
            return
        _LOGGER.debug("Magical LED %s disconnected unexpectedly", self.address)
        if self.hass is not None and hasattr(self.hass, "loop"):
            self.hass.loop.call_soon_threadsafe(self._handle_unexpected_disconnect)
        else:
            try:
                asyncio.get_running_loop().call_soon(self._handle_unexpected_disconnect)
            except RuntimeError:
                self._handle_unexpected_disconnect()

    def _handle_unexpected_disconnect(self) -> None:
        """Mark disconnected and start continuous reconnect with 15-min timeout."""
        if self._intentional_disconnect or self._stopped:
            return
        self._client = None
        self._strip = None
        if self.state is not None:
            self.state.connected = False
            self.state.last_disconnect_at = datetime.now(UTC).isoformat()
            self._notify()
        self.start_reconnect_loop()

    def start_reconnect_loop(self) -> None:
        """Start continuous background reconnect and the 15-minute unavailable timer."""
        if self._stopped:
            return
        self._cancel_task("_manual_reconnect_task")
        if self.state is not None and self.state.reconnect_scheduled_at is not None:
            self.state.reconnect_scheduled_at = None
            self._notify()
        if self._disconnected_since is None:
            self._disconnected_since = monotonic()
        if self._unavailable_task is None or self._unavailable_task.done():
            elapsed = monotonic() - self._disconnected_since
            remaining = max(0.0, self._unavailable_timeout - elapsed)
            self._unavailable_task = self._create_task(
                self._unavailable_countdown(remaining),
                f"magical_led_unavailable_{self.address}",
            )
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = self._create_task(
                self._reconnect_loop(),
                f"magical_led_reconnect_{self.address}",
            )

    async def _unavailable_countdown(self, delay: float) -> None:
        """Mark device unavailable if still disconnected after 15 minutes."""
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        if self._stopped or (self._client is not None and self._client.is_connected):
            return
        if self.state is not None and self.state.available:
            _LOGGER.warning(
                "Magical LED %s still disconnected after %.0f seconds; marking unavailable",
                self.address,
                self._unavailable_timeout,
            )
            self.state.available = False
            self.state.last_operation = "disconnected: unavailable"
            self._notify()

    async def _maybe_resend_state_on_reconnect(self) -> None:
        """Re-send the last stored state after reconnecting if enabled."""
        state = self.state
        if state is None or not state.resend_on_reconnect or state.is_on is None:
            return
        _LOGGER.debug("Re-sending stored state to Magical LED %s after reconnect", self.address)
        try:
            await self.async_resend_state(state)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to re-send stored state after reconnect for %s: %s", self.address, err
            )

    def _has_ha_bluetooth_device(self) -> bool:
        """Return True if HA Bluetooth currently sees a connectable advertisement."""
        if self.hass is None:
            return True
        try:
            from homeassistant.components import bluetooth

            return (
                bluetooth.async_ble_device_from_address(
                    self.hass, self.address, connectable=True
                )
                is not None
            )
        except Exception:  # noqa: BLE001
            return True

    async def _reconnect_loop(self) -> None:
        """Continuously try to reconnect, waking immediately on BLE advertisements."""
        while not self._stopped:
            if self._client is not None and self._client.is_connected:
                return
            self._reconnect_event.clear()
            # When HA Bluetooth callback is active and the device isn't advertising,
            # skip a wasted active scan and wait for an advertisement or fallback timer.
            should_attempt = self._bt_unsub is None or self._has_ha_bluetooth_device()
            if should_attempt:
                try:
                    await self._ensure_connected()
                    _LOGGER.info("Reconnected to Magical LED %s", self.address)
                    await self._maybe_resend_state_on_reconnect()
                    return
                except asyncio.CancelledError:
                    return
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Reconnect attempt failed for %s: %s", self.address, err)
            if (
                self._disconnected_since is not None
                and monotonic() - self._disconnected_since >= self._unavailable_timeout
                and self.state is not None
                and self.state.available
            ):
                self.state.available = False
                self.state.last_operation = "disconnected: unavailable"
                self._notify()
            retry_delay = self._retry_interval
            if (
                self.state is not None
                and not self.state.available
                and self._offline_retry_interval > retry_delay
            ):
                retry_delay = self._offline_retry_interval
            try:
                await asyncio.wait_for(self._reconnect_event.wait(), timeout=retry_delay)
            except TimeoutError:
                continue
            except asyncio.CancelledError:
                return

    async def _manual_reconnect_loop(self) -> None:
        """Wait 10 minutes after manual disconnect, then reconnect."""
        try:
            await asyncio.sleep(self._manual_reconnect_delay)
        except asyncio.CancelledError:
            return
        if self._stopped:
            return
        if self.state is not None:
            self.state.reconnect_scheduled_at = None
            self._notify()
        _LOGGER.info(
            "Manual disconnect timer elapsed for Magical LED %s; reconnecting", self.address
        )
        try:
            await self._ensure_connected()
            await self._maybe_resend_state_on_reconnect()
        except asyncio.CancelledError:
            return
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Auto-reconnect after manual disconnect failed for %s: %s", self.address, err
            )
            self.start_reconnect_loop()

    async def _ensure_connected(self) -> Strip:
        """Return a connected strip, reconnecting if needed."""
        if self._strip is not None and self._client is not None and self._client.is_connected:
            return self._strip

        async with self._connect_lock:
            if self._strip is not None and self._client is not None and self._client.is_connected:
                return self._strip

            # Clean up stale client
            await self._close_notify_stack()
            old_client = self._client
            self._client = None
            self._strip = None
            if old_client is not None:
                self._intentional_disconnect = True
                try:
                    with contextlib.suppress(Exception):
                        await old_client.disconnect()
                finally:
                    self._intentional_disconnect = False

            from bleak import BleakClient, BleakScanner

            device = None
            from_ha_bluetooth = False
            if self.hass is not None:
                with contextlib.suppress(Exception):
                    from homeassistant.components import bluetooth

                    device = bluetooth.async_ble_device_from_address(
                        self.hass, self.address, connectable=True
                    )
                    if device is not None:
                        from_ha_bluetooth = True

            if device is None:
                device = await BleakScanner.find_device_by_address(self.address, timeout=20)
            if device is None:
                raise ConnectionError(f"Device not found: {self.address}")

            if from_ha_bluetooth:
                try:
                    from bleak_retry_connector import establish_connection

                    client = await establish_connection(
                        BleakClient,
                        device,
                        self.name,
                        disconnected_callback=self._on_disconnect,
                    )
                except ImportError:
                    client = BleakClient(
                        device, timeout=20, disconnected_callback=self._on_disconnect
                    )
                    await client.connect()
            else:
                client = BleakClient(device, timeout=20, disconnected_callback=self._on_disconnect)
                await client.connect()
            try:
                strip = Strip(client)
            except Exception:
                self._intentional_disconnect = True
                try:
                    with contextlib.suppress(Exception):
                        await client.disconnect()
                finally:
                    self._intentional_disconnect = False
                raise

            self._client = client
            self._strip = strip
            self._disconnected_since = None
            self._cancel_task("_unavailable_task")
            self._cancel_task("_manual_reconnect_task")
            self._cancel_task("_reconnect_task")
            if hasattr(strip, "notifications"):
                stack = contextlib.AsyncExitStack()
                try:
                    await stack.enter_async_context(strip.notifications(self._on_notification))
                    self._notify_stack = stack
                except Exception as err:  # noqa: BLE001
                    with contextlib.suppress(Exception):
                        await stack.aclose()
                    _LOGGER.debug(
                        "Persistent FFF0 notification subscription skipped for %s: %s",
                        self.address,
                        err,
                    )
            if hasattr(strip, "sync_clock"):
                try:
                    await strip.sync_clock()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Clock sync on connect failed for %s: %s", self.address, err)
            if self.state is not None:
                self.state.connected = True
                self.state.available = True
                self.state.reconnect_scheduled_at = None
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
        if hasattr(strip, "read_version_info"):
            try:
                ver_info = await strip.read_version_info(timeout=5)
                info.spi_version = ver_info.spi
                info.ota_version = ver_info.ota
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Failed to read VER notification: %s", err)
        if hasattr(strip, "read_schedule"):
            try:
                sched = await strip.read_schedule(timeout=5)
                info.schedule = sched.to_dict()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Failed to read schedule: %s", err)
        return info

    async def async_execute(
        self, state: MagicalLedState, operation: str, func, *args, is_live: bool = False, **kwargs
    ):
        """Execute a command against the strip with locking and state updates."""
        await self._cancel_live_task()
        async with self._lock:
            if is_live:
                self._live_task = asyncio.current_task()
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
            except asyncio.CancelledError:
                state.last_operation = f"{operation}: stopped"
                self._notify()
                raise
            except Exception as err:  # noqa: BLE001
                state.connected = False
                state.last_error = str(err)
                state.last_operation = f"{operation}: error"
                # Drop broken connection and start continuous reconnect loop.
                await self._drop_client()
                self.start_reconnect_loop()
                self._notify()
                _LOGGER.exception("Magical LED operation failed: %s", operation)
                raise
            finally:
                if is_live and self._live_task is asyncio.current_task():
                    self._live_task = None

    async def async_set_power(self, state: MagicalLedState, on: bool) -> None:
        self.cancel_debounced()

        async def _op(strip: Strip):
            await strip.set_power(on)

        await self.async_execute(state, f"power {'on' if on else 'off'}", _op)
        state.is_on = on
        self._notify()

    @staticmethod
    def ha_brightness_to_device(brightness: int | None) -> int | None:
        """Convert Home Assistant brightness (0..255) to controller scale (1..100)."""
        if brightness is None:
            return None
        clamped = max(0, min(255, int(brightness)))
        return max(1, min(100, round(clamped * 100 / 255)))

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
            self.cancel_debounced("brightness")
            target_rgb = tuple(int(c) for c in rgb)
            target_brightness = (
                int(brightness)
                if brightness is not None
                else (state.brightness if state.brightness is not None else 255)
            )
            device_brightness = self.ha_brightness_to_device(target_brightness)

            async def _op(strip: Strip):
                await strip.set_color(*target_rgb, brightness=device_brightness)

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
            device_brightness = self.ha_brightness_to_device(target_brightness)
            effect = state.effect

            if effect in APP_EFFECTS and effect != "Off":
                preset = APP_EFFECTS[effect]

                async def _op(strip: Strip):
                    await strip.set_effect(preset, brightness=device_brightness, speed=state.speed)

                await self.async_execute(state, f"brightness {device_brightness}%", _op)
                state.is_on = True
                state.brightness = target_brightness
                self._notify()
                return

            library_effects = get_library_effects()
            if effect in library_effects:

                async def _op(strip: Strip):
                    return await strip.play_effect(
                        effect,
                        brightness=device_brightness,
                        delivery="auto",
                        wire_speed=state.wire_speed,
                        direction=state.direction,
                        mapping=self.default_mapping,
                        persist=False,
                    )

                await self.async_execute(state, f"brightness {device_brightness}%", _op)
                state.is_on = True
                state.brightness = target_brightness
                self._notify()
                return

            target_rgb = state.rgb or (255, 255, 255)

            async def _op(strip: Strip):
                await strip.set_color(*target_rgb, brightness=device_brightness)

            await self.async_execute(state, f"brightness {device_brightness}%", _op)
            state.is_on = True
            state.brightness = target_brightness
            state.rgb = target_rgb
            if state.effect not in APP_EFFECTS and state.effect not in library_effects:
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
        persist: bool | None = None,
    ) -> None:
        self.cancel_debounced("brightness")
        speed = speed if speed is not None else state.speed
        wire_speed = wire_speed if wire_speed is not None else state.wire_speed
        target_persist = state.persist_effect if persist is None else persist
        device_brightness = self.ha_brightness_to_device(state.brightness)
        if effect_name in app_effects:
            preset = app_effects[effect_name]

            async def _op(strip: Strip):
                if preset == 0:
                    rgb = state.rgb or (255, 255, 255)
                    bri = device_brightness if device_brightness is not None else 100
                    await strip.set_color(*rgb, brightness=bri)
                else:
                    await strip.set_effect(preset, brightness=device_brightness, speed=speed)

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
                    brightness=device_brightness,
                    delivery="auto",
                    wire_speed=wire_speed,
                    direction=state.direction,
                    mapping=self.default_mapping,
                    persist=target_persist,
                )

            op_label = (
                f"persist_effect {effect_name}" if target_persist else f"play_effect {effect_name}"
            )
            await self.async_execute(state, op_label, _op)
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

        device_brightness = self.ha_brightness_to_device(state.brightness)
        effect = state.effect
        if effect in get_library_effects():

            async def _op(strip: Strip):
                return await strip.play_effect(
                    effect,
                    brightness=device_brightness,
                    delivery="auto",
                    wire_speed=state.wire_speed,
                    direction=state.direction,
                    mapping=self.default_mapping,
                )

            await self.async_execute(state, f"resend {effect}", _op)
            state.is_on = True
            self._notify()
            return

        if effect in APP_EFFECTS and APP_EFFECTS[effect] != 0:
            preset = APP_EFFECTS[effect]

            async def _op(strip: Strip):
                await strip.set_effect(preset, brightness=device_brightness, speed=state.speed)

            await self.async_execute(state, f"resend {effect}", _op)
            state.is_on = True
            self._notify()
            return

        rgb = state.rgb or (255, 255, 255)
        brightness = state.brightness if state.brightness is not None else 255
        dev_bri = self.ha_brightness_to_device(brightness)

        async def _op(strip: Strip):
            await strip.set_color(*rgb, brightness=dev_bri)

        await self.async_execute(state, "resend color", _op)
        state.is_on = True
        state.rgb = rgb
        state.brightness = brightness
        state.effect = "Off"
        self._notify()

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

        result = await self.async_execute(state, "play_frames", _op, is_live=True)
        state.is_on = True
        self._notify()
        return result

    async def async_sync_clock(self, state: MagicalLedState, local=None) -> None:
        async def _op(strip: Strip):
            await strip.sync_clock(local=local)

        await self.async_execute(state, "sync_clock", _op)

    async def async_set_schedule(
        self,
        state: MagicalLedState,
        info: MagicalLedDeviceInfo,
        schedule,
        *,
        sync_clock: bool = False,
    ) -> None:
        async def _op(strip: Strip):
            await strip.set_schedule(schedule, sync_clock=sync_clock)

        await self.async_execute(state, "set_schedule", _op)
        info.schedule = schedule.to_dict()
        self._notify()

    async def async_update_schedule(
        self,
        state: MagicalLedState,
        info: MagicalLedDeviceInfo,
        *,
        on_enabled: bool | None = None,
        on_time: tuple[int, int] | None = None,
        on_days: int | None = None,
        off_enabled: bool | None = None,
        off_time: tuple[int, int] | None = None,
        off_days: int | None = None,
        sync_clock: bool = False,
    ):
        """Update one or more fields of the controller's weekly schedule and write SCHD."""
        from magical_led import Schedule, ScheduleRule

        current = info.schedule or {}
        cur_on = current.get("on", {})
        cur_off = current.get("off", {})

        new_on_enabled = (
            bool(cur_on.get("enabled", False)) if on_enabled is None else bool(on_enabled)
        )
        new_off_enabled = (
            bool(cur_off.get("enabled", False)) if off_enabled is None else bool(off_enabled)
        )
        new_on_days = (
            int(cur_on.get("days_mask", 0)) if on_days is None else int(on_days)
        )
        new_off_days = (
            int(cur_off.get("days_mask", 0)) if off_days is None else int(off_days)
        )
        if new_on_enabled and new_on_days == 0 and on_days is None:
            new_on_days = 0x7F
        if new_off_enabled and new_off_days == 0 and off_days is None:
            new_off_days = 0x7F

        new_on_h, new_on_m = (
            (int(cur_on.get("hour", 0)), int(cur_on.get("minute", 0)))
            if on_time is None
            else on_time
        )
        new_off_h, new_off_m = (
            (int(cur_off.get("hour", 0)), int(cur_off.get("minute", 0)))
            if off_time is None
            else off_time
        )

        sched = Schedule(
            on=ScheduleRule(new_on_enabled, new_on_days, new_on_h, new_on_m),
            off=ScheduleRule(new_off_enabled, new_off_days, new_off_h, new_off_m),
        )
        await self.async_set_schedule(state, info, sched, sync_clock=sync_clock)
        return sched

    async def async_play_animation(self, state: MagicalLedState, frames, **kwargs):
        async def _op(strip: Strip):
            return await strip.play_animation(frames, **kwargs)

        result = await self.async_execute(state, "play_animation", _op)
        state.is_on = True
        self._notify()
        return result

    async def async_store_animation(self, state: MagicalLedState, frames, **kwargs):
        async def _op(strip: Strip):
            return await strip.store_animation(frames, **kwargs)

        result = await self.async_execute(state, "store_animation", _op)
        state.is_on = True
        self._notify()
        return result

    async def async_run_library_effect(self, state: MagicalLedState, name: str, **kwargs):
        kwargs.setdefault("persist", state.persist_effect)

        async def _op(strip: Strip):
            return await strip.play_effect(name, **kwargs)

        result = await self.async_execute(state, f"run_library_effect {name}", _op)
        state.is_on = True
        state.effect = name
        self._notify()
        return result

    async def async_store_library_effect(self, state: MagicalLedState, name: str, **kwargs):
        async def _op(strip: Strip):
            return await strip.store_effect(name, **kwargs)

        result = await self.async_execute(state, f"store_library_effect {name}", _op)
        state.is_on = True
        state.effect = name
        self._notify()
        return result

    async def async_select_controller_animation(
        self, state: MagicalLedState, preset: int
    ) -> None:
        async def _op(strip: Strip):
            await strip.select_animation(preset)

        await self.async_execute(state, f"select_animation {preset}", _op)
        state.is_on = True
        state.controller_animation = preset
        self._notify()

    async def async_select_controller_image(self, state: MagicalLedState, preset: int) -> None:
        async def _op(strip: Strip):
            await strip.select_image(preset)

        await self.async_execute(state, f"select_image {preset}", _op)
        state.is_on = True
        state.controller_image = preset
        self._notify()

    @staticmethod
    def build_mapping(mapping: dict[str, Any] | None) -> FrameMapping | None:
        if not mapping:
            return None
        return FrameMapping(
            transpose=bool(mapping.get("transpose", False)),
            flip_x=bool(mapping.get("flip_x", False)),
            flip_y=bool(mapping.get("flip_y", False)),
        )
