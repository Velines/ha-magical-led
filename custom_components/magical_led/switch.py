"""Diagnostic switch platform for Magical LED."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_ADDRESS, CONF_NAME, DOMAIN
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedResendOnReconnectSwitch(runtime, entry.entry_id, address, name),
            MagicalLedPersistEffectSwitch(runtime, entry.entry_id, address, name),
            MagicalLedScheduleEnabledSwitch(runtime, entry.entry_id, address, name, "on"),
            MagicalLedScheduleEnabledSwitch(runtime, entry.entry_id, address, name, "off"),
        ]
    )


class MagicalLedResendOnReconnectSwitch(MagicalLedEntity, SwitchEntity, RestoreEntity):
    """Diagnostic toggle to re-send stored state automatically on reconnect."""

    _attr_name = "Resend state on reconnect"
    _attr_icon = "mdi:sync"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_resend_on_reconnect"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.runtime.state.resend_on_reconnect

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state and last_state.state in ("on", "off"):
            self.runtime.state.resend_on_reconnect = last_state.state == "on"

    async def async_turn_on(self, **kwargs) -> None:
        self.runtime.state.resend_on_reconnect = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.runtime.state.resend_on_reconnect = False
        self.async_write_ha_state()


class MagicalLedPersistEffectSwitch(MagicalLedEntity, SwitchEntity, RestoreEntity):
    """Toggle whether selected library effects are stored persistently on the controller."""

    _attr_name = "Persist effect"
    _attr_icon = "mdi:content-save"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_persist_effect"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.runtime.state.persist_effect

    @property
    def extra_state_attributes(self):
        return {
            "note": (
                "When enabled, selecting a library effect stores it persistently in the "
                "controller's custom slot (overwriting existing saved content). When disabled, "
                "effects play temporarily."
            ),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state and last_state.state in ("on", "off"):
            self.runtime.state.persist_effect = last_state.state == "on"

    async def async_turn_on(self, **kwargs) -> None:
        self.runtime.state.persist_effect = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.runtime.state.persist_effect = False
        self.async_write_ha_state()


class MagicalLedScheduleEnabledSwitch(MagicalLedEntity, SwitchEntity):
    """Enable/disable controller scheduled power-on or power-off."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, runtime, entry_id: str, address: str, name: str, kind: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._kind = kind
        self._attr_unique_id = f"{entry_id}_schedule_{kind}_enabled"
        self._attr_name = f"Schedule {kind} enabled"
        self._attr_icon = "mdi:calendar-check" if kind == "on" else "mdi:calendar-remove"

    @property
    def is_on(self) -> bool:
        sched = self.runtime.device_info.schedule
        if not sched or self._kind not in sched:
            return False
        return bool(sched[self._kind].get("enabled", False))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, f"{DOMAIN}_{self._entry_id}_device_info", self._handle_update
            )
        )

    async def async_turn_on(self, **kwargs) -> None:
        await self.runtime.manager.async_update_schedule(
            self.runtime.state, self.runtime.device_info, **{f"{self._kind}_enabled": True}
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        await self.runtime.manager.async_update_schedule(
            self.runtime.state, self.runtime.device_info, **{f"{self._kind}_enabled": False}
        )
        self.async_write_ha_state()
