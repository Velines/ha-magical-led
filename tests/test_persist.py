"""Tests for persistent vs temporary effect toggle."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.magical_led.const import APP_EFFECTS, LIBRARY_EFFECTS
from custom_components.magical_led.manager import MagicalLedManager, MagicalLedState


async def test_manager_set_effect_passes_persist_flag() -> None:
    """async_set_effect passes state.persist_effect to Strip.play_effect."""
    manager = MagicalLedManager(None, "AA:BB:CC:DD:EE:FF", "Test LED")
    state = MagicalLedState(available=True, connected=True, persist_effect=False)
    manager.state = state

    fake_strip = MagicMock()
    fake_strip.play_effect = AsyncMock()
    manager._ensure_connected = AsyncMock(return_value=fake_strip)
    manager._client = MagicMock(is_connected=True)

    await manager.async_set_effect(
        state, "XMAS 01", app_effects=APP_EFFECTS, library_effects=LIBRARY_EFFECTS
    )
    assert fake_strip.play_effect.await_args.kwargs["persist"] is False

    state.persist_effect = True
    await manager.async_set_effect(
        state, "XMAS 01", app_effects=APP_EFFECTS, library_effects=LIBRARY_EFFECTS
    )
    assert fake_strip.play_effect.await_args.kwargs["persist"] is True
    await manager.async_shutdown()


async def test_persist_effect_switch_entity(hass, mock_config_entry, mock_manager) -> None:
    """Persist effect switch defaults to off, toggles state, and controls run_library_effect."""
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

    entity_id = "switch.test_led_persist_effect"
    sw_state = hass.states.get(entity_id)
    assert sw_state is not None
    assert sw_state.state == "off"
    assert mock_config_entry.runtime_data.state.persist_effect is False

    await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).state == "on"
    assert mock_config_entry.runtime_data.state.persist_effect is True

    await hass.services.async_call(
        "magical_led",
        "run_library_effect",
        {"name": "XMAS 01", "persist": True},
        blocking=True,
    )
    assert mock_manager.async_run_library_effect.await_args.kwargs["persist"] is True

    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).state == "off"
    assert mock_config_entry.runtime_data.state.persist_effect is False

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
