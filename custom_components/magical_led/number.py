"""Number platform for Magical LED."""

from __future__ import annotations

import contextlib

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_ADDRESS, CONF_NAME
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedSpeedNumber(runtime, entry.entry_id, address, name),
            MagicalLedWireSpeedNumber(runtime, entry.entry_id, address, name),
        ]
    )


class MagicalLedSpeedNumber(MagicalLedEntity, NumberEntity, RestoreEntity):
    """App effect speed (1-100, matching the Android app SeekBar range)."""

    _attr_name = "Speed"
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_speed"

    @property
    def native_value(self) -> float | None:
        return float(max(1, min(100, self.runtime.state.speed)))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in (None, "unknown", "unavailable"):
            with contextlib.suppress(ValueError):
                self.runtime.state.speed = max(1, min(100, int(float(last.state))))

    async def async_set_native_value(self, value: float) -> None:
        speed = int(value)
        self.runtime.state.speed = speed
        self.async_write_ha_state()

        async def _apply() -> None:
            effect = self.runtime.state.effect
            from .const import APP_EFFECTS, get_library_effects

            if effect in APP_EFFECTS and APP_EFFECTS[effect] != 0:
                await self.runtime.manager.async_set_effect(
                    self.runtime.state,
                    effect,
                    app_effects=APP_EFFECTS,
                    library_effects=get_library_effects(),
                    speed=speed,
                )
            else:
                await self.runtime.manager.async_set_speed(self.runtime.state, speed)

        self.runtime.manager.schedule_debounced("speed", _apply)


class MagicalLedWireSpeedNumber(MagicalLedEntity, NumberEntity, RestoreEntity):
    """Animation speed for buffered operations (1=slow, 10=fast in UI)."""

    _attr_name = "Animation wire speed"
    _attr_native_min_value = 1
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:speedometer"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_wire_speed"

    @staticmethod
    def _ui_to_device(value: int) -> int:
        # Device wire speed: 1 = fastest, 10 = slowest.
        return 11 - max(1, min(10, value))

    @staticmethod
    def _device_to_ui(value: int) -> int:
        return 11 - max(1, min(10, value))

    @property
    def native_value(self) -> float | None:
        return float(self._device_to_ui(self.runtime.state.wire_speed))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in (None, "unknown", "unavailable"):
            with contextlib.suppress(ValueError):
                # Stored/displayed as UI value (10=fast); convert to device value.
                self.runtime.state.wire_speed = self._ui_to_device(int(float(last.state)))

    async def async_set_native_value(self, value: float) -> None:
        wire_speed = self._ui_to_device(int(value))
        self.runtime.state.wire_speed = wire_speed
        self.async_write_ha_state()

        async def _apply() -> None:
            effect = self.runtime.state.effect
            from .const import APP_EFFECTS, get_library_effects

            library_effects = get_library_effects()
            if effect in library_effects:
                await self.runtime.manager.async_set_effect(
                    self.runtime.state,
                    effect,
                    app_effects=APP_EFFECTS,
                    library_effects=library_effects,
                    wire_speed=wire_speed,
                )

        self.runtime.manager.schedule_debounced("wire_speed", _apply)
