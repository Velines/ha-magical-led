"""Tests for light platform."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_RGB_COLOR
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON


async def test_light_turn_on_off(hass, mock_config_entry, mock_manager) -> None:
    mock_config_entry.add_to_hass(hass)
    with (
        patch("custom_components.magical_led.manager.MagicalLedManager", return_value=mock_manager),
        patch(
            "custom_components.magical_led.MagicalLedAnimationStore.async_load",
            AsyncMock(return_value={}),
        ),
    ):
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    entity_id = "light.test_led"

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: entity_id, ATTR_RGB_COLOR: [255, 0, 0], ATTR_BRIGHTNESS: 128},
        blocking=True,
    )
    mock_manager.async_set_light.assert_awaited()

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: entity_id},
        blocking=True,
    )
    mock_manager.async_set_power.assert_awaited_with(mock_config_entry.runtime_data.state, False)


async def test_brightness_scales_ha_255_to_device_100() -> None:
    """HA brightness (0..255) is scaled to controller LIGHT range (1..100)."""
    from unittest.mock import MagicMock

    from custom_components.magical_led.manager import MagicalLedManager, MagicalLedState

    assert MagicalLedManager.ha_brightness_to_device(None) is None
    assert MagicalLedManager.ha_brightness_to_device(0) == 1
    assert MagicalLedManager.ha_brightness_to_device(1) == 1
    assert MagicalLedManager.ha_brightness_to_device(51) == 20
    assert MagicalLedManager.ha_brightness_to_device(128) == 50
    assert MagicalLedManager.ha_brightness_to_device(255) == 100

    manager = MagicalLedManager(None, "AA:BB:CC:DD:EE:FF", "Test LED")
    state = MagicalLedState(available=True, connected=True, rgb=(255, 0, 0))
    manager.state = state

    fake_strip = MagicMock()
    fake_strip.set_color = AsyncMock()
    manager._ensure_connected = AsyncMock(return_value=fake_strip)
    manager._client = MagicMock(is_connected=True)

    await manager.async_set_light(state, on=True, brightness=128)
    fake_strip.set_color.assert_awaited_once_with(255, 0, 0, brightness=50)
    assert state.brightness == 128
    await manager.async_shutdown()
