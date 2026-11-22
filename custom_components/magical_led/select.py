"""Select platform for Magical LED."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import APP_EFFECTS, CONF_ADDRESS, CONF_NAME, LIBRARY_EFFECTS
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        [
            MagicalLedEffectSelect(
                runtime,
                entry.entry_id,
                entry.data[CONF_ADDRESS],
                entry.data.get(CONF_NAME, "Magical LED"),
            )
        ]
    )


class MagicalLedEffectSelect(MagicalLedEntity, SelectEntity, RestoreEntity):
    """Select for app and library effects."""

    _attr_name = "Effect"

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_effect"
        self._attr_options = list(APP_EFFECTS.keys()) + LIBRARY_EFFECTS

    @property
    def current_option(self) -> str | None:
        return self.runtime.state.effect

    @property
    def available(self) -> bool:
        return True

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if (
            last_state
            and last_state.state in self._attr_options
            and self.runtime.state.effect == "Off"
        ):
            self.runtime.state.effect = last_state.state

    async def async_select_option(self, option: str) -> None:
        await self.runtime.manager.async_set_effect(
            self.runtime.state,
            option,
            app_effects=APP_EFFECTS,
            library_effects=LIBRARY_EFFECTS,
        )
        self.async_write_ha_state()
