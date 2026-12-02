"""The Magical LED integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import (
    config_validation as cv,
)
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .animation_store import MagicalLedAnimationStore
from .const import (
    ATTR_ANIMATION_NAME,
    ATTR_BRIGHTNESS,
    ATTR_DELIVERY,
    ATTR_DIRECTION,
    ATTR_FLIP_X,
    ATTR_FLIP_Y,
    ATTR_FPS,
    ATTR_FRAMES,
    ATTR_OVERWRITE,
    ATTR_PERSIST,
    ATTR_REPEAT,
    ATTR_TRANSPOSE,
    ATTR_WIRE_SPEED,
    CONF_ADDRESS,
    CONF_ALLOW_PERSISTENT_STORE,
    CONF_FLIP_X,
    CONF_FLIP_Y,
    CONF_NAME,
    CONF_TRANSPOSE,
    DEFAULT_ALLOW_PERSISTENT_STORE,
    DOMAIN,
    SERVICE_CONNECT,
    SERVICE_DELETE_CUSTOM_ANIMATION,
    SERVICE_DISCONNECT,
    SERVICE_PLAY_ANIMATION,
    SERVICE_PLAY_FRAMES,
    SERVICE_REFRESH_DEVICE_INFO,
    SERVICE_RESEND_STATE,
    SERVICE_RUN_LIBRARY_EFFECT,
    SERVICE_SAVE_CUSTOM_ANIMATION,
    SERVICE_SET_SCHEDULE,
    SERVICE_STORE_ANIMATION,
    SERVICE_STORE_LIBRARY_EFFECT,
    SERVICE_SYNC_CLOCK,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    SIGNAL_ANIMATIONS_UPDATED,
)
from .frontend import async_register_frontend

# manager imports py-magical-led; keep lazy so integration setup can surface a clear error.

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]

type MagicalLedConfigEntry = ConfigEntry[Any]


async def async_setup_entry(hass: HomeAssistant, entry: MagicalLedConfigEntry) -> bool:
    """Set up Magical LED from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    domain_data = hass.data[DOMAIN]
    if "animation_store" not in domain_data:
        store = MagicalLedAnimationStore(hass)
        await store.async_load()
        domain_data["animation_store"] = store
        _async_register_services(hass)
    await async_register_frontend(hass)

    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    try:
        from .manager import MagicalLedManager, MagicalLedRuntimeData
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("Failed to import Magical LED dependencies")
        raise ConfigEntryNotReady(
            "py-magical-led dependency is not available; install integration requirements"
        ) from err

    manager = MagicalLedManager(hass, address, name)
    manager.set_orientation(
        flip_x=bool(entry.options.get(CONF_FLIP_X, False)),
        flip_y=bool(entry.options.get(CONF_FLIP_Y, False)),
        transpose=bool(entry.options.get(CONF_TRANSPOSE, False)),
    )
    runtime = MagicalLedRuntimeData(manager=manager)
    manager.state = runtime.state
    manager.async_start_bluetooth_callback()
    runtime.animations = domain_data["animation_store"].animations

    async def _options_updated(hass_obj: HomeAssistant, updated_entry: MagicalLedConfigEntry):
        manager.set_orientation(
            flip_x=bool(updated_entry.options.get(CONF_FLIP_X, False)),
            flip_y=bool(updated_entry.options.get(CONF_FLIP_Y, False)),
            transpose=bool(updated_entry.options.get(CONF_TRANSPOSE, False)),
        )

    entry.async_on_unload(entry.add_update_listener(_options_updated))

    # Optimistic restore handled by entities via RestoreEntity; stay available during
    # initial reconnect grace period (becomes unavailable after 15 minutes disconnected).
    runtime.state.available = True

    try:
        runtime.device_info = await manager.async_probe()
        runtime.state.available = True
    except Exception:  # noqa: BLE001
        _LOGGER.warning(
            "Initial probe failed for %s; starting continuous reconnect loop", address
        )
        manager.start_reconnect_loop()

    entry.runtime_data = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MagicalLedConfigEntry) -> bool:
    """Unload a config entry."""
    runtime = entry.runtime_data
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await runtime.manager.async_shutdown()
    if unload_ok and not hass.config_entries.async_loaded_entries(DOMAIN):
        for service in [
            SERVICE_CONNECT,
            SERVICE_DISCONNECT,
            SERVICE_TURN_ON,
            SERVICE_TURN_OFF,
            SERVICE_RESEND_STATE,
            SERVICE_PLAY_FRAMES,
            SERVICE_PLAY_ANIMATION,
            SERVICE_STORE_ANIMATION,
            SERVICE_SAVE_CUSTOM_ANIMATION,
            SERVICE_DELETE_CUSTOM_ANIMATION,
            SERVICE_RUN_LIBRARY_EFFECT,
            SERVICE_STORE_LIBRARY_EFFECT,
            SERVICE_REFRESH_DEVICE_INFO,
            SERVICE_SYNC_CLOCK,
            SERVICE_SET_SCHEDULE,
        ]:
            if hass.services.has_service(DOMAIN, service):
                hass.services.async_remove(DOMAIN, service)
        hass.data[DOMAIN].pop("animation_store", None)
    return unload_ok


def _get_runtime_for_call(
    hass: HomeAssistant, call: ServiceCall
) -> tuple[MagicalLedConfigEntry, Any]:
    entity_ids = call.data.get("entity_id")
    device_ids = call.data.get("device_id")
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.runtime_data]
    if not entries:
        raise HomeAssistantError("No Magical LED config entries loaded")

    # Prefer single loaded entry; otherwise require device/entity targeting.
    target_entry_id = None
    if entity_ids:
        ent_reg = er.async_get(hass)
        ids = entity_ids if isinstance(entity_ids, list) else [entity_ids]
        for eid in ids:
            ent = ent_reg.async_get(eid)
            if ent and ent.config_entry_id:
                target_entry_id = ent.config_entry_id
                break
    if target_entry_id is None and device_ids:
        dev_reg = dr.async_get(hass)
        ids = device_ids if isinstance(device_ids, list) else [device_ids]
        for did in ids:
            dev = dev_reg.async_get(did)
            if dev:
                for ceid in dev.config_entries:
                    if any(e.entry_id == ceid for e in entries):
                        target_entry_id = ceid
                        break
    if target_entry_id is None:
        if len(entries) == 1:
            entry = entries[0]
            return entry, entry.runtime_data
        raise HomeAssistantError("Target a specific Magical LED device/entity")

    for entry in entries:
        if entry.entry_id == target_entry_id:
            return entry, entry.runtime_data
    raise HomeAssistantError("Targeted Magical LED device not found")


def _async_register_services(hass: HomeAssistant) -> None:
    """Register domain services."""

    async def handle_refresh(call: ServiceCall) -> None:
        entry, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_refresh_device_info(runtime.state, runtime.device_info)
        async_dispatcher_send(hass, f"{DOMAIN}_{entry.entry_id}_device_info")

    async def handle_sync_clock(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_sync_clock(runtime.state)

    async def handle_set_schedule(call: ServiceCall) -> None:
        from magical_led import Schedule, ScheduleRule, weekday_mask

        entry, runtime = _get_runtime_for_call(hass, call)

        def _parse_hhmm(value: str) -> tuple[int, int]:
            parts = value.strip().split(":")
            if len(parts) < 2:
                raise HomeAssistantError(f"Expected HH:MM time, got {value!r}")
            try:
                return int(parts[0]), int(parts[1])
            except ValueError as err:
                raise HomeAssistantError(f"Invalid HH:MM time: {value!r}") from err

        on_enabled = bool(call.data.get("on_enabled", False))
        off_enabled = bool(call.data.get("off_enabled", False))
        on_hour, on_min = _parse_hhmm(call.data["on_time"]) if call.data.get("on_time") else (0, 0)
        off_hour, off_min = (
            _parse_hhmm(call.data["off_time"]) if call.data.get("off_time") else (0, 0)
        )
        try:
            on_days = (
                weekday_mask(call.data["on_days"])
                if call.data.get("on_days") is not None
                else (0x7F if on_enabled else 0)
            )
            off_days = (
                weekday_mask(call.data["off_days"])
                if call.data.get("off_days") is not None
                else (0x7F if off_enabled else 0)
            )
            sched = Schedule(
                on=ScheduleRule(on_enabled, on_days, on_hour, on_min),
                off=ScheduleRule(off_enabled, off_days, off_hour, off_min),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await runtime.manager.async_set_schedule(
            runtime.state,
            runtime.device_info,
            sched,
            sync_clock=bool(call.data.get("sync_clock", False)),
        )
        async_dispatcher_send(hass, f"{DOMAIN}_{entry.entry_id}_device_info")

    async def handle_connect(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_connect(runtime.state)

    async def handle_disconnect(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_disconnect(manual=True)

    async def handle_turn_on(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_set_power(runtime.state, True)

    async def handle_turn_off(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_set_power(runtime.state, False)

    async def handle_resend_state(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        await runtime.manager.async_resend_state(runtime.state)

    async def handle_save_animation(call: ServiceCall) -> None:
        store: MagicalLedAnimationStore = hass.data[DOMAIN]["animation_store"]
        name = call.data[ATTR_ANIMATION_NAME]
        definition = {
            "name": name,
            "frames": call.data[ATTR_FRAMES],
            "fps": call.data.get(ATTR_FPS, 1),
            "wire_speed": call.data.get(ATTR_WIRE_SPEED, 10),
            "mapping": {
                "transpose": call.data.get(ATTR_TRANSPOSE, False),
                "flip_x": call.data.get(ATTR_FLIP_X, False),
                "flip_y": call.data.get(ATTR_FLIP_Y, False),
            },
        }
        await store.async_set(name, definition)
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.runtime_data:
                entry.runtime_data.animations = store.animations
        async_dispatcher_send(hass, SIGNAL_ANIMATIONS_UPDATED)

    async def handle_delete_animation(call: ServiceCall) -> None:
        store: MagicalLedAnimationStore = hass.data[DOMAIN]["animation_store"]
        await store.async_delete(call.data[ATTR_ANIMATION_NAME])
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.runtime_data:
                entry.runtime_data.animations = store.animations
        async_dispatcher_send(hass, SIGNAL_ANIMATIONS_UPDATED)

    def _frames_from_call(hass: HomeAssistant, call: ServiceCall) -> list:
        if ATTR_FRAMES in call.data:
            return call.data[ATTR_FRAMES]
        name = call.data.get(ATTR_ANIMATION_NAME)
        if not name:
            raise HomeAssistantError("Provide frames or animation_name")
        store: MagicalLedAnimationStore = hass.data[DOMAIN]["animation_store"]
        anim = store.get(name)
        if not anim:
            raise HomeAssistantError(f"Unknown saved animation: {name}")
        return anim["frames"]

    def _mapping_from_call(call: ServiceCall, runtime: Any):
        from .manager import MagicalLedManager

        default = getattr(runtime.manager, "default_mapping", None)
        if not any(k in call.data for k in (ATTR_TRANSPOSE, ATTR_FLIP_X, ATTR_FLIP_Y)):
            return default
        return MagicalLedManager.build_mapping(
            {
                "transpose": call.data.get(
                    ATTR_TRANSPOSE, getattr(default, "transpose", False)
                ),
                "flip_x": call.data.get(ATTR_FLIP_X, getattr(default, "flip_x", False)),
                "flip_y": call.data.get(ATTR_FLIP_Y, getattr(default, "flip_y", False)),
            }
        )

    async def handle_play_frames(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        frames = _frames_from_call(hass, call)
        kwargs: dict[str, Any] = {
            "fps": call.data.get(ATTR_FPS, 1),
            "repeat": call.data.get(ATTR_REPEAT, 1),
        }
        mapping = _mapping_from_call(call, runtime)
        if mapping is not None:
            kwargs["mapping"] = mapping
        if ATTR_BRIGHTNESS in call.data and call.data[ATTR_BRIGHTNESS] is not None:
            kwargs["brightness"] = call.data[ATTR_BRIGHTNESS]
        await runtime.manager.async_play_frames(runtime.state, frames, **kwargs)

    async def handle_play_animation(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        frames = _frames_from_call(hass, call)
        kwargs = {
            "wire_speed": call.data.get(ATTR_WIRE_SPEED, 10),
            "mapping": _mapping_from_call(call, runtime),
        }
        if ATTR_BRIGHTNESS in call.data:
            kwargs["brightness"] = call.data[ATTR_BRIGHTNESS]
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        await runtime.manager.async_play_animation(runtime.state, frames, **kwargs)

    async def handle_store_animation(call: ServiceCall) -> None:
        entry, runtime = _get_runtime_for_call(hass, call)
        if not call.data.get(ATTR_OVERWRITE):
            raise HomeAssistantError("overwrite=true is required for persistent store")
        if not entry.options.get(CONF_ALLOW_PERSISTENT_STORE, DEFAULT_ALLOW_PERSISTENT_STORE):
            raise HomeAssistantError("Persistent device writes are disabled in integration options")
        frames = _frames_from_call(hass, call)
        kwargs = {
            "overwrite": True,
            "wire_speed": call.data.get(ATTR_WIRE_SPEED, 10),
            "mapping": _mapping_from_call(call, runtime),
        }
        if ATTR_BRIGHTNESS in call.data:
            kwargs["brightness"] = call.data[ATTR_BRIGHTNESS]
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        await runtime.manager.async_store_animation(runtime.state, frames, **kwargs)

    async def handle_run_library_effect(call: ServiceCall) -> None:
        _, runtime = _get_runtime_for_call(hass, call)
        kwargs: dict[str, Any] = {
            "direction": call.data.get(ATTR_DIRECTION, "right"),
            "delivery": call.data.get(ATTR_DELIVERY, "auto"),
        }
        mapping = _mapping_from_call(call, runtime)
        if mapping is not None:
            kwargs["mapping"] = mapping
        if ATTR_BRIGHTNESS in call.data and call.data[ATTR_BRIGHTNESS] is not None:
            kwargs["brightness"] = call.data[ATTR_BRIGHTNESS]
        if ATTR_REPEAT in call.data:
            kwargs["repeat"] = call.data[ATTR_REPEAT]
        if ATTR_WIRE_SPEED in call.data and call.data[ATTR_WIRE_SPEED] is not None:
            kwargs["wire_speed"] = call.data[ATTR_WIRE_SPEED]
        if ATTR_PERSIST in call.data:
            kwargs["persist"] = call.data[ATTR_PERSIST]
        await runtime.manager.async_run_library_effect(runtime.state, call.data["name"], **kwargs)

    async def handle_store_library_effect(call: ServiceCall) -> None:
        entry, runtime = _get_runtime_for_call(hass, call)
        if not call.data.get(ATTR_OVERWRITE):
            raise HomeAssistantError("overwrite=true is required for persistent store")
        if not entry.options.get(CONF_ALLOW_PERSISTENT_STORE, DEFAULT_ALLOW_PERSISTENT_STORE):
            raise HomeAssistantError("Persistent device writes are disabled in integration options")
        kwargs = {
            "overwrite": True,
            "direction": call.data.get(ATTR_DIRECTION, "right"),
            "wire_speed": call.data.get(ATTR_WIRE_SPEED, 10),
            "mapping": _mapping_from_call(call, runtime),
        }
        if ATTR_BRIGHTNESS in call.data:
            kwargs["brightness"] = call.data[ATTR_BRIGHTNESS]
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        await runtime.manager.async_store_library_effect(runtime.state, call.data["name"], **kwargs)

    mapping_schema = {
        vol.Optional(ATTR_TRANSPOSE): cv.boolean,
        vol.Optional(ATTR_FLIP_X): cv.boolean,
        vol.Optional(ATTR_FLIP_Y): cv.boolean,
    }
    target_schema = {
        vol.Optional("entity_id"): cv.entity_ids,
        vol.Optional("device_id"): vol.Any(cv.string, [cv.string]),
    }
    target_only_schema = vol.Schema({**target_schema})

    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH_DEVICE_INFO):
        hass.services.async_register(
            DOMAIN, SERVICE_REFRESH_DEVICE_INFO, handle_refresh, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_SYNC_CLOCK):
        hass.services.async_register(
            DOMAIN, SERVICE_SYNC_CLOCK, handle_sync_clock, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_SET_SCHEDULE):
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_SCHEDULE,
            handle_set_schedule,
            schema=vol.Schema(
                {
                    vol.Optional("on_enabled", default=False): cv.boolean,
                    vol.Optional("on_time"): cv.string,
                    vol.Optional("on_days"): vol.Any(cv.string, int, [vol.Any(cv.string, int)]),
                    vol.Optional("off_enabled", default=False): cv.boolean,
                    vol.Optional("off_time"): cv.string,
                    vol.Optional("off_days"): vol.Any(cv.string, int, [vol.Any(cv.string, int)]),
                    vol.Optional("sync_clock", default=False): cv.boolean,
                    **target_schema,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_CONNECT):
        hass.services.async_register(
            DOMAIN, SERVICE_CONNECT, handle_connect, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_DISCONNECT):
        hass.services.async_register(
            DOMAIN, SERVICE_DISCONNECT, handle_disconnect, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_TURN_ON):
        hass.services.async_register(
            DOMAIN, SERVICE_TURN_ON, handle_turn_on, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_TURN_OFF):
        hass.services.async_register(
            DOMAIN, SERVICE_TURN_OFF, handle_turn_off, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_RESEND_STATE):
        hass.services.async_register(
            DOMAIN, SERVICE_RESEND_STATE, handle_resend_state, schema=target_only_schema
        )
    if not hass.services.has_service(DOMAIN, SERVICE_SAVE_CUSTOM_ANIMATION):
        hass.services.async_register(
            DOMAIN,
            SERVICE_SAVE_CUSTOM_ANIMATION,
            handle_save_animation,
            schema=vol.Schema(
                {
                    vol.Required(ATTR_ANIMATION_NAME): cv.string,
                    vol.Required(ATTR_FRAMES): list,
                    vol.Optional(ATTR_FPS, default=1): vol.All(
                        vol.Coerce(float), vol.Range(min=0.1, max=30)
                    ),
                    vol.Optional(ATTR_WIRE_SPEED, default=10): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=10)
                    ),
                    vol.Optional(ATTR_TRANSPOSE, default=False): cv.boolean,
                    vol.Optional(ATTR_FLIP_X, default=False): cv.boolean,
                    vol.Optional(ATTR_FLIP_Y, default=False): cv.boolean,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_DELETE_CUSTOM_ANIMATION):
        hass.services.async_register(
            DOMAIN,
            SERVICE_DELETE_CUSTOM_ANIMATION,
            handle_delete_animation,
            schema=vol.Schema({vol.Required(ATTR_ANIMATION_NAME): cv.string}),
        )

    if not hass.services.has_service(DOMAIN, SERVICE_PLAY_FRAMES):
        hass.services.async_register(
            DOMAIN,
            SERVICE_PLAY_FRAMES,
            handle_play_frames,
            schema=vol.Schema(
                {
                    vol.Exclusive(ATTR_FRAMES, "source"): list,
                    vol.Exclusive(ATTR_ANIMATION_NAME, "source"): cv.string,
                    vol.Optional(ATTR_FPS, default=1): vol.All(
                        vol.Coerce(float), vol.Range(min=0.1, max=30)
                    ),
                    vol.Optional(ATTR_REPEAT, default=1): vol.Any(
                        None, vol.All(vol.Coerce(int), vol.Range(min=1))
                    ),
                    vol.Optional(ATTR_BRIGHTNESS): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    **mapping_schema,
                    **target_schema,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_PLAY_ANIMATION):
        hass.services.async_register(
            DOMAIN,
            SERVICE_PLAY_ANIMATION,
            handle_play_animation,
            schema=vol.Schema(
                {
                    vol.Exclusive(ATTR_FRAMES, "source"): list,
                    vol.Exclusive(ATTR_ANIMATION_NAME, "source"): cv.string,
                    vol.Optional(ATTR_WIRE_SPEED, default=10): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=10)
                    ),
                    vol.Optional(ATTR_BRIGHTNESS): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    **mapping_schema,
                    **target_schema,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_STORE_ANIMATION):
        hass.services.async_register(
            DOMAIN,
            SERVICE_STORE_ANIMATION,
            handle_store_animation,
            schema=vol.Schema(
                {
                    vol.Exclusive(ATTR_FRAMES, "source"): list,
                    vol.Exclusive(ATTR_ANIMATION_NAME, "source"): cv.string,
                    vol.Required(ATTR_OVERWRITE): cv.boolean,
                    vol.Optional(ATTR_WIRE_SPEED, default=10): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=10)
                    ),
                    vol.Optional(ATTR_BRIGHTNESS): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    **mapping_schema,
                    **target_schema,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_RUN_LIBRARY_EFFECT):
        hass.services.async_register(
            DOMAIN,
            SERVICE_RUN_LIBRARY_EFFECT,
            handle_run_library_effect,
            schema=vol.Schema(
                {
                    vol.Required("name"): cv.string,
                    vol.Optional(ATTR_DIRECTION, default="right"): vol.In(["right", "left"]),
                    vol.Optional(ATTR_DELIVERY, default="auto"): vol.In(
                        ["auto", "live", "buffered"]
                    ),
                    vol.Optional(ATTR_REPEAT): vol.Any(
                        None, vol.All(vol.Coerce(int), vol.Range(min=1))
                    ),
                    vol.Optional(ATTR_WIRE_SPEED): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=10)
                    ),
                    vol.Optional(ATTR_BRIGHTNESS): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    vol.Optional(ATTR_PERSIST): cv.boolean,
                    **mapping_schema,
                    **target_schema,
                }
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_STORE_LIBRARY_EFFECT):
        hass.services.async_register(
            DOMAIN,
            SERVICE_STORE_LIBRARY_EFFECT,
            handle_store_library_effect,
            schema=vol.Schema(
                {
                    vol.Required("name"): cv.string,
                    vol.Required(ATTR_OVERWRITE): cv.boolean,
                    vol.Optional(ATTR_DIRECTION, default="right"): vol.In(["right", "left"]),
                    vol.Optional(ATTR_WIRE_SPEED, default=10): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=10)
                    ),
                    vol.Optional(ATTR_BRIGHTNESS): vol.All(
                        vol.Coerce(int), vol.Range(min=0, max=255)
                    ),
                    **mapping_schema,
                    **target_schema,
                }
            ),
        )
