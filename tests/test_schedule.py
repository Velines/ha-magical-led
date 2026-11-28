"""Tests for HA schedule entities (time, switch, select) and manager schedule updates."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.magical_led.manager import (
    MagicalLedDeviceInfo,
    MagicalLedManager,
    MagicalLedState,
)


async def test_manager_update_schedule_merges_and_writes() -> None:
    """async_update_schedule merges partial updates and sends SCHD via Strip.set_schedule."""
    manager = MagicalLedManager(None, "AA:BB:CC:DD:EE:FF", "Test LED")
    state = MagicalLedState(available=True, connected=True)
    info = MagicalLedDeviceInfo()
    manager.state = state

    fake_strip = MagicMock()
    fake_strip.set_schedule = AsyncMock()
    manager._ensure_connected = AsyncMock(return_value=fake_strip)
    manager._client = MagicMock(is_connected=True)

    # Enabling on-schedule with no days yet defaults to daily (0x7F)
    sched = await manager.async_update_schedule(
        state, info, on_enabled=True, on_time=(18, 30)
    )
    assert sched.on.enabled is True
    assert sched.on.days == 0x7F
    assert sched.on.time == "18:30"
    assert info.schedule["on"]["time"] == "18:30"

    # Subsequent update preserves on-schedule while updating off-schedule
    sched2 = await manager.async_update_schedule(
        state, info, off_enabled=True, off_time=(23, 0), off_days=0x1F
    )
    assert sched2.on.enabled is True
    assert sched2.on.time == "18:30"
    assert sched2.off.enabled is True
    assert sched2.off.time == "23:00"
    assert sched2.off.days == 0x1F
    assert fake_strip.set_schedule.await_count == 2
    await manager.async_shutdown()


async def test_schedule_entities_time_switch_select(
    hass, mock_config_entry, mock_manager
) -> None:
    """Schedule time, switch, and days select entities call async_update_schedule."""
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

    # Schedule on time
    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": "time.test_led_schedule_on_time", "time": "18:30:00"},
        blocking=True,
    )
    assert mock_manager.async_update_schedule.await_args.kwargs == {"on_time": (18, 30)}

    # Schedule on enabled switch
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.test_led_schedule_on_enabled"},
        blocking=True,
    )
    assert mock_manager.async_update_schedule.await_args.kwargs == {"on_enabled": True}

    # Schedule off days select
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.test_led_schedule_off_days", "option": "Weekdays"},
        blocking=True,
    )
    assert mock_manager.async_update_schedule.await_args.kwargs == {"off_days": 0x1F}

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
