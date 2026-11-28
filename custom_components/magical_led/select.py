"""Select platform for Magical LED."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    APP_EFFECTS,
    CONF_ADDRESS,
    CONF_NAME,
    SIGNAL_ANIMATIONS_UPDATED,
    get_library_effects,
)
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedEffectSelect(runtime, entry.entry_id, address, name),
            MagicalLedSavedAnimationSelect(runtime, entry.entry_id, address, name),
        ]
    )


class MagicalLedEffectSelect(MagicalLedEntity, SelectEntity, RestoreEntity):
    """Select for app and library effects."""

    _attr_name = "Effect"

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_effect"

    @property
    def options(self) -> list[str]:
        return list(APP_EFFECTS.keys()) + get_library_effects()

    @property
    def current_option(self) -> str | None:
        return self.runtime.state.effect

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if (
            last_state
            and last_state.state in self.options
            and self.runtime.state.effect == "Off"
        ):
            self.runtime.state.effect = last_state.state

    async def async_select_option(self, option: str) -> None:
        await self.runtime.manager.async_set_effect(
            self.runtime.state,
            option,
            app_effects=APP_EFFECTS,
            library_effects=get_library_effects(),
        )
        self.async_write_ha_state()


class MagicalLedSavedAnimationSelect(MagicalLedEntity, SelectEntity):
    """Select for playing HA-saved custom animations (respects Persist effect toggle)."""

    _attr_name = "Saved animation"
    _attr_icon = "mdi:animation-play"

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_saved_animation"
        self._selected: str | None = None

    @property
    def options(self) -> list[str]:
        return list(self.runtime.animations.keys())

    @property
    def current_option(self) -> str | None:
        if self._selected in self.runtime.animations:
            return self._selected
        return None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_ANIMATIONS_UPDATED, self._handle_update)
        )

    async def async_select_option(self, option: str) -> None:
        anim = self.runtime.animations.get(option)
        if not anim:
            raise ValueError(f"Unknown saved animation: {option}")
        frames = anim["frames"]
        wire_speed = anim.get("wire_speed", self.runtime.state.wire_speed)
        mapping = self.runtime.manager.build_mapping(anim.get("mapping"))
        kwargs = {"wire_speed": wire_speed}
        if mapping is not None:
            kwargs["mapping"] = mapping
        if self.runtime.state.brightness is not None:
            kwargs["brightness"] = self.runtime.state.brightness
        if self.runtime.state.persist_effect:
            await self.runtime.manager.async_store_animation(
                self.runtime.state, frames, overwrite=True, **kwargs
            )
        else:
            await self.runtime.manager.async_play_animation(
                self.runtime.state, frames, **kwargs
            )
        self._selected = option
        self.async_write_ha_state()
