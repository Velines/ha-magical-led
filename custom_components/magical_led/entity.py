"""Base entity for Magical LED."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, MODEL
from .manager import MagicalLedRuntimeData


class MagicalLedEntity(Entity):
    """Base Magical LED entity."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, runtime: MagicalLedRuntimeData, entry_id: str, address: str, name: str
    ) -> None:
        self.runtime = runtime
        self._entry_id = entry_id
        self._address = address
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=name,
        )

    @property
    def available(self) -> bool:
        return self.runtime.state.available

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.runtime.manager.add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
