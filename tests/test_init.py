"""Tests for integration setup."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch


async def test_setup_and_unload(hass, mock_config_entry, mock_manager) -> None:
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

    assert mock_config_entry.runtime_data is not None
    assert hass.states.get("light.test_led") is not None

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
