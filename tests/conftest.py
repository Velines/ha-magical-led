"""Test fixtures for Magical LED."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.magical_led.const import (
    CONF_ADDRESS,
    CONF_ALLOW_PERSISTENT_STORE,
    CONF_NAME,
    DOMAIN,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations."""
    return


@pytest.fixture(autouse=True)
def mock_bt_dependency(hass):
    """Avoid bluetooth/usb dependency stack in tests."""
    hass.config.components.add("bluetooth")


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ADDRESS: "AA:BB:CC:DD:EE:FF", CONF_NAME: "Test LED"},
        options={CONF_ALLOW_PERSISTENT_STORE: False},
        unique_id="aa:bb:cc:dd:ee:ff",
        title="Test LED",
    )


@pytest.fixture
def mock_device_info():
    info = MagicMock()
    info.version = "TR2103R001-8"
    info.reported_type = "STYPE26X20"
    info.width = 20
    info.height = 26
    info.pixel_count = 520
    info.grid_size = "20x26"
    info.temporary_buffer_verified = True
    info.persistent_save_verified = True
    info.startup_speed_retained = False
    return info


@pytest.fixture
def mock_manager(mock_device_info):
    manager = MagicMock()
    manager.address = "AA:BB:CC:DD:EE:FF"
    manager.name = "Test LED"
    manager.async_probe = AsyncMock(return_value=mock_device_info)
    manager.async_set_power = AsyncMock()
    manager.async_set_light = AsyncMock()
    manager.async_set_effect = AsyncMock()
    manager.async_set_speed = AsyncMock()
    manager.async_refresh_device_info = AsyncMock(return_value=mock_device_info)
    manager.async_play_frames = AsyncMock(return_value=MagicMock())
    manager.async_play_animation = AsyncMock(return_value=MagicMock())
    manager.async_store_animation = AsyncMock(return_value=MagicMock())
    manager.async_run_library_effect = AsyncMock(return_value=MagicMock())
    manager.async_store_library_effect = AsyncMock(return_value=MagicMock())
    manager.async_disconnect = AsyncMock()
    manager.async_shutdown = AsyncMock()
    manager.async_sync_clock = AsyncMock()
    manager.async_set_schedule = AsyncMock()
    manager.async_update_schedule = AsyncMock()
    manager.async_select_controller_animation = AsyncMock()
    manager.async_select_controller_image = AsyncMock()
    manager.set_orientation = MagicMock()
    manager.async_start_bluetooth_callback = MagicMock()
    manager.schedule_debounced = MagicMock()
    manager.start_reconnect_loop = MagicMock()
    manager.add_listener = MagicMock(return_value=lambda: None)
    manager.build_mapping = MagicMock(return_value=None)
    return manager
