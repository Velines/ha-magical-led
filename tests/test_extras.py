"""Tests for orientation options, direction/preset selects, and diagnostics."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from custom_components.magical_led.diagnostics import async_get_config_entry_diagnostics


async def test_orientation_options_direction_presets_and_diagnostics(
    hass, mock_config_entry, mock_manager
) -> None:
    """Options update orientation, direction/controller selects work, and diagnostics export."""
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

    # Orientation options flow updates manager.set_orientation
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] == "form"
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "allow_persistent_store": False,
            "flip_x": True,
            "flip_y": False,
            "transpose": True,
        },
    )
    assert result2["type"] == "create_entry"
    await hass.async_block_till_done()
    mock_manager.set_orientation.assert_called_with(flip_x=True, flip_y=False, transpose=True)

    # Effect direction select
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.test_led_effect_direction", "option": "left"},
        blocking=True,
    )
    assert mock_config_entry.runtime_data.state.direction == "left"

    # Built-in controller animation & image presets
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.test_led_controller_animation", "option": "Animation 3"},
        blocking=True,
    )
    mock_manager.async_select_controller_animation.assert_awaited_once_with(
        mock_config_entry.runtime_data.state, 3
    )

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.test_led_controller_image", "option": "Image 7"},
        blocking=True,
    )
    mock_manager.async_select_controller_image.assert_awaited_once_with(
        mock_config_entry.runtime_data.state, 7
    )

    # Diagnostics export
    diag = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert diag["entry"]["address"] == "AA:BB:CC:DD:EE:FF"
    assert diag["entry"]["options"]["flip_x"] is True
    assert diag["state"]["direction"] == "left"
    assert "XMAS 01" in diag["library_effects"]

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
