"""Tests for HA improvements (light effects, live cancel, clock/schedule, saved anims)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_EFFECT
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_ON

from custom_components.magical_led.manager import MagicalLedManager, MagicalLedState


async def test_light_native_effect_support(hass, mock_config_entry, mock_manager) -> None:
    """Light entity exposes effect_list and delegates light.turn_on(effect=...) to manager."""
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

    light_state = hass.states.get("light.test_led")
    assert light_state is not None
    assert "XMAS 01" in light_state.attributes["effect_list"]
    assert "Meteor" in light_state.attributes["effect_list"]

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.test_led", ATTR_EFFECT: "XMAS 01", ATTR_BRIGHTNESS: 100},
        blocking=True,
    )
    mock_manager.async_set_effect.assert_awaited_once()
    assert mock_manager.async_set_effect.await_args.args[1] == "XMAS 01"
    assert mock_config_entry.runtime_data.state.brightness == 100

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()


async def test_live_playback_cancelled_automatically_by_new_command() -> None:
    """A new command cancels an active continuous live stream instead of deadlocking."""
    manager = MagicalLedManager(None, "AA:BB:CC:DD:EE:FF", "Test LED")
    state = MagicalLedState(available=True, connected=True)
    manager.state = state

    started = asyncio.Event()
    cancelled = False

    fake_strip = MagicMock()

    async def infinite_play_frames(*_args, **_kwargs):
        nonlocal cancelled
        started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled = True
            raise

    fake_strip.play_frames = AsyncMock(side_effect=infinite_play_frames)
    fake_strip.set_power = AsyncMock()
    manager._ensure_connected = AsyncMock(return_value=fake_strip)
    manager._client = MagicMock(is_connected=True)

    live_task = asyncio.create_task(
        manager.async_play_frames(state, [[[[255, 0, 0]]]], repeat=None)
    )
    await asyncio.wait_for(started.wait(), timeout=1.0)

    await asyncio.wait_for(manager.async_set_power(state, False), timeout=1.0)
    assert cancelled is True
    assert live_task.cancelled()
    fake_strip.set_power.assert_awaited_once_with(False)
    await manager.async_shutdown()


async def test_sync_clock_schedule_and_saved_animation_select(
    hass, mock_config_entry, mock_manager
) -> None:
    """Sync clock button/service, set_schedule service, and saved animation select work."""
    mock_config_entry.add_to_hass(hass)
    with (
        patch("custom_components.magical_led.manager.MagicalLedManager", return_value=mock_manager),
        patch(
            "custom_components.magical_led.MagicalLedAnimationStore.async_load",
            AsyncMock(return_value={}),
        ),
        patch(
            "custom_components.magical_led.MagicalLedAnimationStore.async_save",
            AsyncMock(),
        ),
    ):
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

        # Sync clock button
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.test_led_sync_clock"},
            blocking=True,
        )
        mock_manager.async_sync_clock.assert_awaited_once()

        # Set schedule service
        await hass.services.async_call(
            "magical_led",
            "set_schedule",
            {
                "on_enabled": True,
                "on_time": "18:30",
                "on_days": "weekdays",
                "off_enabled": True,
                "off_time": "23:00",
                "off_days": "daily",
                "sync_clock": True,
            },
            blocking=True,
        )
        mock_manager.async_set_schedule.assert_awaited_once()
        sched = mock_manager.async_set_schedule.await_args.args[2]
        assert sched.on.enabled is True
        assert sched.on.time == "18:30"
        assert sched.off.time == "23:00"
        assert mock_manager.async_set_schedule.await_args.kwargs["sync_clock"] is True

        # Save custom animation and select it via Saved animation select entity
        await hass.services.async_call(
            "magical_led",
            "save_custom_animation",
            {"animation_name": "my_anim", "frames": [[[[255, 0, 0]]]], "wire_speed": 5},
            blocking=True,
        )
        await hass.async_block_till_done()

        sel_state = hass.states.get("select.test_led_saved_animation")
        assert sel_state is not None
        assert "my_anim" in sel_state.attributes["options"]

        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.test_led_saved_animation", "option": "my_anim"},
            blocking=True,
        )
        mock_manager.async_play_animation.assert_awaited_once()

        # Turn on Persist effect switch and re-select -> calls async_store_animation
        mock_config_entry.runtime_data.state.persist_effect = True
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.test_led_saved_animation", "option": "my_anim"},
            blocking=True,
        )
        mock_manager.async_store_animation.assert_awaited_once()
        assert mock_manager.async_store_animation.await_args.kwargs["overwrite"] is True

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()


async def test_ensure_connected_syncs_clock_on_each_connect() -> None:
    """Connecting syncs the controller wall clock once per new BLE connection."""
    manager = MagicalLedManager(None, "AA:BB:CC:DD:EE:FF", "Test LED")
    manager.state = MagicalLedState()

    fake_device = MagicMock(rssi=-60)
    fake_client = MagicMock(is_connected=True)
    fake_client.connect = AsyncMock()
    fake_client.disconnect = AsyncMock()
    fake_strip = MagicMock()
    fake_strip.sync_clock = AsyncMock()

    with (
        patch("bleak.BleakScanner.find_device_by_address", AsyncMock(return_value=fake_device)),
        patch("bleak.BleakClient", return_value=fake_client),
        patch("custom_components.magical_led.manager.Strip", return_value=fake_strip),
    ):
        await manager._ensure_connected()
        fake_strip.sync_clock.assert_awaited_once()

        # Reusing the existing connection should not re-sync
        await manager._ensure_connected()
        fake_strip.sync_clock.assert_awaited_once()

        # After disconnect, reconnecting should sync the clock again
        await manager.async_disconnect()
        await manager._ensure_connected()
        assert fake_strip.sync_clock.await_count == 2

    await manager.async_shutdown()
