"""Frontend panel and websocket API for Magical LED."""

from __future__ import annotations

import contextlib
from pathlib import Path

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN, SIGNAL_ANIMATIONS_UPDATED

URL_BASE = "/magical_led_static"
CARD_URL = f"{URL_BASE}/magical-led-card.js"
CARD_URL_VERSIONED = f"{CARD_URL}?v=4"


async def _async_register_lovelace_resource(hass: HomeAssistant) -> None:
    """Register card as Lovelace resource for storage-mode dashboards."""
    lovelace_data = hass.data.get("lovelace")
    if not lovelace_data:
        return
    resources = (
        lovelace_data.get("resources")
        if isinstance(lovelace_data, dict)
        else getattr(lovelace_data, "resources", None)
    )
    if resources is None or not hasattr(resources, "async_items"):
        return
    with contextlib.suppress(Exception):
        if not resources.loaded:
            await resources.async_load()
            resources.loaded = True
    items = resources.async_items() or []
    for item in items:
        url = item.get("url", "")
        if url == CARD_URL or url.startswith(CARD_URL + "?"):
            if url != CARD_URL_VERSIONED:
                with contextlib.suppress(Exception):
                    await resources.async_update_item(
                        item["id"], {"res_type": "module", "url": CARD_URL_VERSIONED}
                    )
            return
    with contextlib.suppress(Exception):
        await resources.async_create_item({"res_type": "module", "url": CARD_URL_VERSIONED})


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register static path, panel, and websocket commands."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("frontend_registered"):
        return

    # Always register WS commands for GUI/API.
    websocket_api.async_register_command(hass, websocket_config)
    websocket_api.async_register_command(hass, websocket_device_info)
    websocket_api.async_register_command(hass, websocket_animations_list)
    websocket_api.async_register_command(hass, websocket_animations_save)
    websocket_api.async_register_command(hass, websocket_animations_delete)

    # Static path + sidebar panel require HTTP/frontend; skip in tests/minimal env.
    if hass.http is None:
        domain_data["frontend_registered"] = True
        return

    static_dir = Path(__file__).parent / "frontend"
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(URL_BASE, str(static_dir), cache_headers=False)]
        )
        # Lovelace custom card - register as frontend module/resource.
        frontend.add_extra_js_url(hass, CARD_URL_VERSIONED)
        await _async_register_lovelace_resource(hass)
    except Exception:  # noqa: BLE001
        # Fallback for older/unusual frontend state.
        with contextlib.suppress(Exception):
            url_manager = hass.data.get("frontend_extra_module_url")
            if url_manager is not None and hasattr(url_manager, "add"):
                url_manager.add(CARD_URL_VERSIONED)
        with contextlib.suppress(Exception):
            await _async_register_lovelace_resource(hass)

    domain_data["frontend_registered"] = True


@websocket_api.websocket_command({vol.Required("type"): "magical_led/config"})
@websocket_api.async_response
async def websocket_config(hass: HomeAssistant, connection, msg) -> None:
    entries = []
    from homeassistant.helpers import device_registry as dr

    dev_reg = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        device = next(
            (d for d in dev_reg.devices.values() if entry.entry_id in d.config_entries),
            None,
        )
        entries.append(
            {
                "entry_id": entry.entry_id,
                "name": entry.data.get("name", "Magical LED"),
                "address": entry.data.get("address"),
                "device_id": device.id if device else None,
            }
        )
    connection.send_result(
        msg["id"],
        {"entries": entries, "selected": entries[0]["entry_id"] if entries else None},
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "magical_led/device_info", vol.Required("entry_id"): str}
)
@websocket_api.async_response
async def websocket_device_info(hass: HomeAssistant, connection, msg) -> None:
    from homeassistant.helpers import entity_registry as er

    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if not entry or not hasattr(entry, "runtime_data"):
        connection.send_error(msg["id"], "not_found", "Entry not found")
        return
    info = entry.runtime_data.device_info
    ent_reg = er.async_get(hass)
    entity_id = None
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.domain == "light":
            entity_id = ent.entity_id
            break
    connection.send_result(
        msg["id"],
        {
            "width": info.width or 20,
            "height": info.height or 26,
            "version": info.version,
            "reported_type": info.reported_type,
            "entity_id": entity_id,
        },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "magical_led/animations/list", vol.Required("entry_id"): str}
)
@websocket_api.async_response
async def websocket_animations_list(hass: HomeAssistant, connection, msg) -> None:
    store = hass.data.get(DOMAIN, {}).get("animation_store")
    connection.send_result(msg["id"], store.animations if store else {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "magical_led/animations/save",
        vol.Required("entry_id"): str,
        vol.Required("animation_name"): str,
        vol.Required("frames"): list,
        vol.Optional("fps", default=1): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=30)),
        vol.Optional("wire_speed", default=10): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=10)
        ),
    }
)
@websocket_api.async_response
async def websocket_animations_save(hass: HomeAssistant, connection, msg) -> None:
    store = hass.data.get(DOMAIN, {}).get("animation_store")
    if store is None:
        connection.send_error(msg["id"], "not_ready", "Animation store not initialized")
        return
    definition = {
        "name": msg["animation_name"],
        "frames": msg["frames"],
        "fps": msg["fps"],
        "wire_speed": msg["wire_speed"],
        "mapping": {"transpose": False, "flip_x": False, "flip_y": False},
    }
    await store.async_set(msg["animation_name"], definition)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if hasattr(entry, "runtime_data") and entry.runtime_data:
            entry.runtime_data.animations = store.animations
    async_dispatcher_send(hass, SIGNAL_ANIMATIONS_UPDATED)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "magical_led/animations/delete",
        vol.Required("entry_id"): str,
        vol.Required("animation_name"): str,
    }
)
@websocket_api.async_response
async def websocket_animations_delete(hass: HomeAssistant, connection, msg) -> None:
    store = hass.data.get(DOMAIN, {}).get("animation_store")
    if store is None:
        connection.send_error(msg["id"], "not_ready", "Animation store not initialized")
        return
    await store.async_delete(msg["animation_name"])
    for entry in hass.config_entries.async_entries(DOMAIN):
        if hasattr(entry, "runtime_data") and entry.runtime_data:
            entry.runtime_data.animations = store.animations
    async_dispatcher_send(hass, SIGNAL_ANIMATIONS_UPDATED)
    connection.send_result(msg["id"], {"ok": True})
