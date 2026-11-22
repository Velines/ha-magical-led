"""Light platform for Magical LED."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_RGB_COLOR, ColorMode, LightEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_ADDRESS, CONF_NAME
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        [
            MagicalLedLight(
                runtime,
                entry.entry_id,
                entry.data[CONF_ADDRESS],
                entry.data.get(CONF_NAME, "Magical LED"),
            )
        ]
    )


class MagicalLedLight(MagicalLedEntity, LightEntity, RestoreEntity):
    """Representation of a Magical LED strip."""

    _attr_name = None
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(self, runtime, entry_id: str, address: str, name: str) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_light"

    @property
    def is_on(self) -> bool | None:
        return self.runtime.state.is_on

    @property
    def brightness(self) -> int | None:
        return self.runtime.state.brightness

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return self.runtime.state.rgb

    @property
    def available(self) -> bool:
        # Allow commands even if probe failed; state reflects last op.
        return True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "effect": self.runtime.state.effect,
            "last_operation": self.runtime.state.last_operation,
            "last_error": self.runtime.state.last_error,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if not last_state:
            return
        state = self.runtime.state
        if state.is_on is None:
            state.is_on = last_state.state == "on"
        if state.brightness is None and last_state.attributes.get(ATTR_BRIGHTNESS) is not None:
            state.brightness = int(last_state.attributes[ATTR_BRIGHTNESS])
        rgb = last_state.attributes.get(ATTR_RGB_COLOR)
        if state.rgb is None and rgb:
            state.rgb = tuple(int(c) for c in rgb)
        if state.effect == "Off":
            restored_effect = last_state.attributes.get("effect")
            if isinstance(restored_effect, str):
                state.effect = restored_effect

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        rgb = kwargs.get(ATTR_RGB_COLOR)
        if rgb is not None:
            rgb = tuple(int(c) for c in rgb)
        await self.runtime.manager.async_set_light(
            self.runtime.state, on=True, brightness=brightness, rgb=rgb
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.runtime.manager.async_set_power(self.runtime.state, False)
        self.async_write_ha_state()
