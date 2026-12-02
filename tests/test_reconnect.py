"""Tests for continuous reconnect, unavailability timeout, and manual disconnect."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.magical_led.manager import MagicalLedManager, MagicalLedState


async def test_unexpected_disconnect_retries_continuously_and_reconnects() -> None:
    """Losing connection retries continuously until reconnected."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=0.01,
        unavailable_timeout=10.0,
        manual_reconnect_delay=10.0,
    )
    state = MagicalLedState(available=True, connected=True)
    manager.state = state

    attempts = 0
    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("not yet")
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        manager._disconnected_since = None
        manager._cancel_task("_unavailable_task")
        state.connected = True
        state.available = True
        reconnected.set()
        return manager._strip

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)

    manager._on_disconnect(MagicMock())
    await asyncio.wait_for(reconnected.wait(), timeout=2.0)

    assert attempts == 3
    assert state.connected is True
    assert state.available is True
    await manager.async_shutdown()


async def test_unavailable_after_timeout_and_recovers_on_reconnect() -> None:
    """Device becomes unavailable after 15-min timeout (scaled) and recovers when reconnected."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=0.01,
        offline_retry_interval=0.02,
        unavailable_timeout=0.05,
        manual_reconnect_delay=10.0,
    )
    state = MagicalLedState(available=True, connected=True)
    manager.state = state

    allow_connect = asyncio.Event()
    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        if not allow_connect.is_set():
            raise ConnectionError("offline")
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        manager._disconnected_since = None
        manager._cancel_task("_unavailable_task")
        state.connected = True
        state.available = True
        reconnected.set()
        return manager._strip

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)

    manager._on_disconnect(MagicMock())
    await asyncio.sleep(0.01)
    assert state.connected is False
    assert state.available is True  # Still within grace period

    # Wait past unavailable_timeout
    await asyncio.sleep(0.08)
    assert state.available is False

    # Now allow reconnection; continuous loop should bring it back
    allow_connect.set()
    await asyncio.wait_for(reconnected.wait(), timeout=2.0)
    assert state.connected is True
    assert state.available is True
    await manager.async_shutdown()


async def test_manual_disconnect_reconnects_after_delay() -> None:
    """Manual disconnect stays disconnected for the delay, then reconnects automatically."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=0.01,
        unavailable_timeout=10.0,
        manual_reconnect_delay=0.05,
    )
    state = MagicalLedState(available=True, connected=True)
    manager.state = state

    fake_client = MagicMock(is_connected=True)
    fake_client.disconnect = AsyncMock()
    manager._client = fake_client
    manager._strip = MagicMock()

    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        state.connected = True
        state.available = True
        reconnected.set()
        return manager._strip

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)

    await manager.async_disconnect(manual=True)
    fake_client.disconnect.assert_awaited_once()
    assert state.connected is False
    assert state.reconnect_scheduled_at is not None
    assert "10 min" in state.last_operation

    # Should not have reconnected immediately
    await asyncio.sleep(0.01)
    assert not reconnected.is_set()

    # Should reconnect after delay elapses
    await asyncio.wait_for(reconnected.wait(), timeout=2.0)
    assert state.connected is True
    assert state.reconnect_scheduled_at is None
    await manager.async_shutdown()


async def test_disconnect_button_note_and_entity_availability(
    hass, mock_config_entry, mock_manager
) -> None:
    """Disconnect button shows 10-min note, calls manual disconnect, and reflects availability."""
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

    disconnect_state = hass.states.get("button.test_led_disconnect_10_min")
    assert disconnect_state is not None
    assert "10 minutes" in disconnect_state.attributes["note"]
    assert disconnect_state.attributes["auto_reconnect_minutes"] == 10

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.test_led_disconnect_10_min"},
        blocking=True,
    )
    mock_manager.async_disconnect.assert_awaited_once_with(manual=True)

    # Simulate unavailability after 15 min
    mock_config_entry.runtime_data.state.available = False
    for listener in mock_manager.add_listener.call_args_list:
        listener.args[0]()
    await hass.async_block_till_done()

    assert hass.states.get("light.test_led").state == "unavailable"
    assert hass.states.get("button.test_led_connect").state != "unavailable"
    assert hass.states.get("binary_sensor.test_led_connected").state != "unavailable"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    mock_manager.async_shutdown.assert_awaited_once()


async def test_reconnect_resends_stored_state_when_enabled() -> None:
    """Reconnecting re-sends the last stored state when resend_on_reconnect is enabled."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=0.01,
        unavailable_timeout=10.0,
        manual_reconnect_delay=10.0,
    )
    state = MagicalLedState(
        is_on=True,
        rgb=(0, 255, 0),
        brightness=120,
        available=True,
        connected=True,
        resend_on_reconnect=True,
    )
    manager.state = state

    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        manager._disconnected_since = None
        manager._cancel_task("_unavailable_task")
        state.connected = True
        state.available = True
        return manager._strip

    async def fake_resend(st):
        reconnected.set()

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)
    manager.async_resend_state = AsyncMock(side_effect=fake_resend)

    manager._on_disconnect(MagicMock())
    await asyncio.wait_for(reconnected.wait(), timeout=2.0)
    manager.async_resend_state.assert_awaited_once_with(state)
    await manager.async_shutdown()


async def test_reconnect_skips_resend_when_disabled() -> None:
    """Reconnecting does not re-send state when resend_on_reconnect is disabled."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=0.01,
        unavailable_timeout=10.0,
        manual_reconnect_delay=10.0,
    )
    state = MagicalLedState(
        is_on=True,
        rgb=(0, 255, 0),
        brightness=120,
        available=True,
        connected=True,
        resend_on_reconnect=False,
    )
    manager.state = state

    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        manager._disconnected_since = None
        manager._cancel_task("_unavailable_task")
        state.connected = True
        state.available = True
        reconnected.set()
        return manager._strip

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)
    manager.async_resend_state = AsyncMock()

    manager._on_disconnect(MagicMock())
    await asyncio.wait_for(reconnected.wait(), timeout=2.0)
    await asyncio.sleep(0.02)
    manager.async_resend_state.assert_not_awaited()
    await manager.async_shutdown()


async def test_resend_on_reconnect_diagnostic_switch(
    hass, mock_config_entry, mock_manager
) -> None:
    """Diagnostic switch is enabled by default, toggles state, and stays available."""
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

    entity_id = "switch.test_led_resend_state_on_reconnect"
    sw_state = hass.states.get(entity_id)
    assert sw_state is not None
    assert sw_state.state == "on"
    assert mock_config_entry.runtime_data.state.resend_on_reconnect is True

    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).state == "off"
    assert mock_config_entry.runtime_data.state.resend_on_reconnect is False

    await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).state == "on"
    assert mock_config_entry.runtime_data.state.resend_on_reconnect is True

    mock_config_entry.runtime_data.state.available = False
    for listener in mock_manager.add_listener.call_args_list:
        listener.args[0]()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()


async def test_restore_unavailable_across_reboot(hass, mock_config_entry, mock_manager) -> None:
    """Device stays unavailable on reboot if last state was unavailable and probe fails."""
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import mock_restore_cache

    mock_restore_cache(hass, [State("light.test_led", "unavailable")])
    mock_manager.async_probe = AsyncMock(side_effect=ConnectionError("offline"))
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

    assert mock_config_entry.runtime_data.state.available is False
    assert hass.states.get("light.test_led").state == "unavailable"
    assert hass.states.get("binary_sensor.test_led_connected").state == "off"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()


async def test_advertisement_triggers_instant_reconnect_and_respects_manual_pause() -> None:
    """BLE advertisement wakes reconnect immediately and updates RSSI, unless manually paused."""
    manager = MagicalLedManager(
        None,
        "AA:BB:CC:DD:EE:FF",
        "Test LED",
        retry_interval=60.0,
        unavailable_timeout=10.0,
        manual_reconnect_delay=60.0,
    )
    state = MagicalLedState(available=True, connected=False)
    manager.state = state

    reconnected = asyncio.Event()

    async def fake_ensure_connected():
        manager._client = MagicMock(is_connected=True)
        manager._strip = MagicMock()
        state.connected = True
        state.available = True
        reconnected.set()
        return manager._strip

    manager._ensure_connected = AsyncMock(side_effect=fake_ensure_connected)

    # During manual disconnect pause, advertisements update RSSI but do NOT reconnect.
    await manager.async_disconnect(manual=True)
    manager._on_bluetooth_advertisement(MagicMock(rssi=-55), None)
    await asyncio.sleep(0.02)
    assert state.rssi == -55
    assert not reconnected.is_set()

    # Cancel manual pause; next advertisement triggers immediate reconnect (well before 60s).
    manager._cancel_task("_manual_reconnect_task")
    manager._on_bluetooth_advertisement(MagicMock(rssi=-48), None)
    await asyncio.wait_for(reconnected.wait(), timeout=1.0)
    assert state.connected is True
    assert state.rssi == -48
    await manager.async_shutdown()


async def test_slider_debouncing_coalesces_rapid_updates() -> None:
    """Rapid debounced calls cancel earlier ones and only run the final value."""
    manager = MagicalLedManager(
        None, "AA:BB:CC:DD:EE:FF", "Test LED", debounce_seconds=0.03
    )
    applied: list[int] = []
    done = asyncio.Event()

    for val in (10, 20, 30, 40, 50):
        async def _op(v=val):
            applied.append(v)
            done.set()

        manager.schedule_debounced("speed", _op)

    await asyncio.wait_for(done.wait(), timeout=1.0)
    assert applied == [50]
    await manager.async_shutdown()


async def test_turn_off_cancels_pending_debounced_brightness() -> None:
    """Turning off cancels a pending debounced brightness task so it cannot turn the light on."""
    manager = MagicalLedManager(
        None, "AA:BB:CC:DD:EE:FF", "Test LED", debounce_seconds=0.05
    )
    state = MagicalLedState(is_on=True, available=True, connected=True)
    manager.state = state

    fake_strip = MagicMock()
    fake_strip.set_power = AsyncMock()
    fake_strip.set_color = AsyncMock()
    manager._ensure_connected = AsyncMock(return_value=fake_strip)
    manager._client = MagicMock(is_connected=True)

    # Queue a debounced brightness drag, then immediately turn off.
    manager.schedule_debounced(
        "brightness",
        lambda: manager.async_set_light(state, on=True, brightness=128),
    )
    await manager.async_set_power(state, False)
    await asyncio.sleep(0.08)

    fake_strip.set_power.assert_awaited_once_with(False)
    fake_strip.set_color.assert_not_awaited()
    assert state.is_on is False
    await manager.async_shutdown()
