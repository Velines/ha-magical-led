"""Light platform for Magical LED."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.helpers.restore_state import RestoreEntity

from .const import APP_EFFECTS, CONF_ADDRESS, CONF_NAME, get_library_effects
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
    _attr_supported_color_modes: ClassVar[set[ColorMode]] = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT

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
    def effect_list(self) -> list[str]:
        return list(APP_EFFECTS.keys()) + get_library_effects()

    @property
    def effect(self) -> str | None:
        return self.runtime.state.effect

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "last_operation": self.runtime.state.last_operation,
            "last_error": self.runtime.state.last_error,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if not last_state:
            return
        state = self.runtime.state
        if last_state.state == "unavailable" and not state.connected:
            state.available = False
            self.runtime.manager._notify()
        if state.is_on is None and last_state.state in ("on", "off"):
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
        effect = kwargs.get(ATTR_EFFECT)
        if effect is not None:
            if brightness is not None:
                self.runtime.state.brightness = int(brightness)
            await self.runtime.manager.async_set_effect(
                self.runtime.state,
                effect,
                app_effects=APP_EFFECTS,
                library_effects=get_library_effects(),
            )
            self.async_write_ha_state()
            return
        if rgb is not None:
            rgb = tuple(int(c) for c in rgb)
        # Debounce brightness-only slider drags while the light is already on.
        if brightness is not None and rgb is None and self.runtime.state.is_on:
            self.runtime.state.brightness = int(brightness)
            self.async_write_ha_state()

            async def _apply() -> None:
                await self.runtime.manager.async_set_light(
                    self.runtime.state, on=True, brightness=int(brightness), rgb=None
                )

            self.runtime.manager.schedule_debounced("brightness", _apply)
            return
        await self.runtime.manager.async_set_light(
            self.runtime.state, on=True, brightness=brightness, rgb=rgb
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.runtime.manager.async_set_power(self.runtime.state, False)
        self.async_write_ha_state()
