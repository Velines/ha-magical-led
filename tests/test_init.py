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


async def test_options_flow_and_play_frames_repeat_none(
    hass, mock_config_entry, mock_manager
) -> None:
    """Options flow works on HA 2026+ and play_frames preserves repeat=None."""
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

    # Options flow must not fail on read-only OptionsFlow.config_entry
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] == "form"
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"allow_persistent_store": True}
    )
    assert result2["type"] == "create_entry"
    assert mock_config_entry.options["allow_persistent_store"] is True

    # play_frames with repeat=None must pass repeat=None (not strip it)
    await hass.services.async_call(
        "magical_led",
        "play_frames",
        {"frames": [[[[255, 0, 0]]]], "fps": 2, "repeat": None},
        blocking=True,
    )
    assert mock_manager.async_play_frames.await_args.kwargs["repeat"] is None

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
