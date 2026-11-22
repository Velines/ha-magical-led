"""Persistent storage for custom Magical LED animations in Home Assistant."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION


class MagicalLedAnimationStore:
    """Store custom animation definitions in HA storage."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.animations: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> dict[str, dict[str, Any]]:
        data = await self._store.async_load()
        if not data:
            self.animations = {}
            return self.animations
        self.animations = data.get("animations", {})
        return self.animations

    async def async_save(self) -> None:
        await self._store.async_save({"animations": self.animations})

    async def async_set(self, name: str, definition: dict[str, Any]) -> None:
        self.animations[name] = definition
        await self.async_save()

    async def async_delete(self, name: str) -> None:
        self.animations.pop(name, None)
        await self.async_save()

    def get(self, name: str) -> dict[str, Any] | None:
        return self.animations.get(name)
