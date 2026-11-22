"""Tests for config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.magical_led.const import CONF_ADDRESS, CONF_NAME, DOMAIN


@pytest.fixture(autouse=True)
def mock_bt_dependency(hass):
    """Avoid bluetooth/usb dependency stack in tests."""
    hass.config.components.add("bluetooth")


async def test_user_flow_scan_no_devices(hass) -> None:
    """Test scan step shows actionable error when no devices found."""
    with patch("magical_led.scan", AsyncMock(return_value=[])):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"action": "scan"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "scan"
        assert result["errors"] == {"base": "no_devices_found"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"action": "manual"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "manual"


async def test_manual_flow_success(hass) -> None:
    """Test manual config flow creates entry."""
    strip = AsyncMock()
    strip.read_version = AsyncMock(return_value=b"TR2103R001-8")
    ctx = AsyncMock()
    ctx.__aenter__.return_value = strip
    ctx.__aexit__.return_value = None

    with patch("magical_led.connect", return_value=ctx):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"action": "manual"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: "AA:BB:CC:DD:EE:FF", CONF_NAME: "My LED"},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "My LED"
    assert result["data"][CONF_ADDRESS] == "AA:BB:CC:DD:EE:FF"
