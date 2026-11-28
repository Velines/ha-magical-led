"""Time platform for Magical LED weekly schedule."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory

from .const import CONF_ADDRESS, CONF_NAME, DOMAIN
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedScheduleTime(runtime, entry.entry_id, address, name, "on"),
            MagicalLedScheduleTime(runtime, entry.entry_id, address, name, "off"),
        ]
    )


class MagicalLedScheduleTime(MagicalLedEntity, TimeEntity):
    """Time entity for controller scheduled power-on or power-off time."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, runtime, entry_id: str, address: str, name: str, kind: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._kind = kind
        self._attr_unique_id = f"{entry_id}_schedule_{kind}_time"
        self._attr_name = f"Schedule {kind} time"
        self._attr_icon = "mdi:clock-start" if kind == "on" else "mdi:clock-end"

    @property
    def native_value(self) -> time | None:
        sched = self.runtime.device_info.schedule
        if not sched or self._kind not in sched:
            return time(0, 0)
        rule = sched[self._kind]
        return time(int(rule.get("hour", 0)), int(rule.get("minute", 0)))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, f"{DOMAIN}_{self._entry_id}_device_info", self._handle_update
            )
        )

    async def async_set_value(self, value: time) -> None:
        kwargs = {f"{self._kind}_time": (value.hour, value.minute)}
        await self.runtime.manager.async_update_schedule(
            self.runtime.state, self.runtime.device_info, **kwargs
        )
        self.async_write_ha_state()
