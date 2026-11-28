"""Binary sensors for Magical LED."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.helpers.entity import EntityCategory

from .const import CONF_ADDRESS, CONF_NAME
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedConnectedBinarySensor(runtime, entry.entry_id, address, name),
        ]
    )


class MagicalLedConnectedBinarySensor(MagicalLedEntity, BinarySensorEntity):
    """Binary sensor for BLE connection status."""

    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_connected"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool | None:
        return self.runtime.state.connected

    @property
    def extra_state_attributes(self):
        state = self.runtime.state
        return {
            "rssi": state.rssi,
            "reconnect_count": state.reconnect_count,
            "last_connect_at": state.last_connect_at,
            "last_disconnect_at": state.last_disconnect_at,
            "reconnect_scheduled_at": state.reconnect_scheduled_at,
        }
