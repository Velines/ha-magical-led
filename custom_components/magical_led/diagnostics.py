"""Diagnostics support for Magical LED."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from homeassistant.core import HomeAssistant

from . import MagicalLedConfigEntry
from .const import get_library_effects


def _to_dict(obj: Any) -> dict[str, Any]:
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    return {
        k: getattr(obj, k, None)
        for k in (
            "version",
            "spi_version",
            "ota_version",
            "reported_type",
            "width",
            "height",
            "pixel_count",
            "temporary_buffer_verified",
            "persistent_save_verified",
            "startup_speed_retained",
            "schedule",
        )
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MagicalLedConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a Magical LED config entry."""
    runtime = entry.runtime_data
    animations_summary = {
        name: {
            "frame_count": len(defn.get("frames", [])),
            "fps": defn.get("fps"),
            "wire_speed": defn.get("wire_speed"),
            "mapping": defn.get("mapping"),
        }
        for name, defn in (runtime.animations or {}).items()
    }
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "address": entry.data.get("address"),
            "options": dict(entry.options),
        },
        "state": _to_dict(runtime.state),
        "device_info": _to_dict(runtime.device_info),
        "saved_animations": animations_summary,
        "library_effects": get_library_effects(),
    }
