"""Button platform for Magical LED."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity import EntityCategory

from .const import CONF_ADDRESS, CONF_NAME, DOMAIN
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedRefreshButton(runtime, entry.entry_id, address, name),
            MagicalLedConnectButton(runtime, entry.entry_id, address, name),
            MagicalLedDisconnectButton(runtime, entry.entry_id, address, name),
            MagicalLedTurnOnButton(runtime, entry.entry_id, address, name),
            MagicalLedTurnOffButton(runtime, entry.entry_id, address, name),
            MagicalLedResendStateButton(runtime, entry.entry_id, address, name),
        ]
    )


class MagicalLedRefreshButton(MagicalLedEntity, ButtonEntity):
    """Button to refresh device metadata."""

    _attr_name = "Refresh device info"
    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_refresh"

    async def async_press(self) -> None:
        await self.runtime.manager.async_refresh_device_info(
            self.runtime.state, self.runtime.device_info
        )
        async_dispatcher_send(self.hass, f"{DOMAIN}_{self._entry_id}_device_info")


class MagicalLedConnectButton(MagicalLedEntity, ButtonEntity):
    """Button to explicitly connect to the device."""

    _attr_name = "Connect"
    _attr_icon = "mdi:bluetooth-connect"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_connect"

    async def async_press(self) -> None:
        await self.runtime.manager.async_connect(self.runtime.state)


class MagicalLedDisconnectButton(MagicalLedEntity, ButtonEntity):
    """Button to explicitly disconnect from the device."""

    _attr_name = "Disconnect"
    _attr_icon = "mdi:bluetooth-off"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_disconnect"

    async def async_press(self) -> None:
        await self.runtime.manager.async_disconnect()


class MagicalLedTurnOnButton(MagicalLedEntity, ButtonEntity):
    """Button to explicitly turn the device on."""

    _attr_name = "Turn on"
    _attr_icon = "mdi:lightbulb-on"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_turn_on"

    async def async_press(self) -> None:
        await self.runtime.manager.async_set_power(self.runtime.state, True)


class MagicalLedTurnOffButton(MagicalLedEntity, ButtonEntity):
    """Button to explicitly turn the device off."""

    _attr_name = "Turn off"
    _attr_icon = "mdi:lightbulb-off"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_turn_off"

    async def async_press(self) -> None:
        await self.runtime.manager.async_set_power(self.runtime.state, False)


class MagicalLedResendStateButton(MagicalLedEntity, ButtonEntity):
    """Button to resend stored integration state to the device."""

    _attr_name = "Resend stored state"
    _attr_icon = "mdi:send-check"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_resend_state"

    async def async_press(self) -> None:
        await self.runtime.manager.async_resend_state(self.runtime.state)
        self.async_write_ha_state()
