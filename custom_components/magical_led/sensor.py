"""Diagnostic sensors for Magical LED."""

from __future__ import annotations

from dataclasses import asdict

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory

from .const import CONF_ADDRESS, CONF_NAME, DOMAIN, SIGNAL_ANIMATIONS_UPDATED
from .entity import MagicalLedEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    runtime = entry.runtime_data
    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "Magical LED")
    async_add_entities(
        [
            MagicalLedVersionSensor(runtime, entry.entry_id, address, name),
            MagicalLedReportedTypeSensor(runtime, entry.entry_id, address, name),
            MagicalLedGridSizeSensor(runtime, entry.entry_id, address, name),
            MagicalLedStorageSensor(runtime, entry.entry_id, address, name),
            MagicalLedScheduleSensor(runtime, entry.entry_id, address, name),
            MagicalLedLastOperationSensor(runtime, entry.entry_id, address, name),
            MagicalLedRSSISensor(runtime, entry.entry_id, address, name),
            MagicalLedReconnectCountSensor(runtime, entry.entry_id, address, name),
            MagicalLedLastConnectSensor(runtime, entry.entry_id, address, name),
            MagicalLedLastDisconnectSensor(runtime, entry.entry_id, address, name),
        ]
    )


class MagicalLedDiagnosticSensor(MagicalLedEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, f"{DOMAIN}_{self._entry_id}_device_info", self._handle_update
            )
        )


class MagicalLedVersionSensor(MagicalLedDiagnosticSensor):
    _attr_name = "Firmware version"
    _attr_icon = "mdi:chip"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_version"

    @property
    def native_value(self):
        return self.runtime.device_info.version

    @property
    def extra_state_attributes(self):
        return {
            "spi_version": self.runtime.device_info.spi_version,
            "ota_version": self.runtime.device_info.ota_version,
        }


class MagicalLedReportedTypeSensor(MagicalLedDiagnosticSensor):
    _attr_name = "Reported type"
    _attr_icon = "mdi:identifier"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_reported_type"

    @property
    def native_value(self):
        return self.runtime.device_info.reported_type


class MagicalLedGridSizeSensor(MagicalLedDiagnosticSensor):
    _attr_name = "Grid size"
    _attr_icon = "mdi:grid"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_grid_size"

    @property
    def native_value(self):
        return self.runtime.device_info.grid_size

    @property
    def extra_state_attributes(self):
        return {
            "width": self.runtime.device_info.width,
            "height": self.runtime.device_info.height,
            "pixel_count": self.runtime.device_info.pixel_count,
        }


class MagicalLedStorageSensor(MagicalLedDiagnosticSensor):
    _attr_name = "Storage support"
    _attr_icon = "mdi:database"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_storage"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_ANIMATIONS_UPDATED, self._handle_update)
        )

    @property
    def native_value(self):
        info = self.runtime.device_info
        if info.persistent_save_verified is True:
            return "verified"
        if info.persistent_save_verified is False:
            return "unsupported"
        return "unknown"

    @property
    def extra_state_attributes(self):
        attrs = asdict(self.runtime.device_info)
        attrs["saved_animations"] = list(self.runtime.animations.keys())
        return attrs


class MagicalLedScheduleSensor(MagicalLedDiagnosticSensor):
    """Controller weekly on/off schedule read from STSC."""

    _attr_name = "Schedule"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_schedule"

    @property
    def native_value(self):
        sched = self.runtime.device_info.schedule
        if not sched:
            return None
        parts = []
        on = sched.get("on", {})
        off = sched.get("off", {})
        if on.get("enabled"):
            parts.append(f"on {on.get('time')}")
        if off.get("enabled"):
            parts.append(f"off {off.get('time')}")
        return " / ".join(parts) if parts else "disabled"

    @property
    def extra_state_attributes(self):
        return self.runtime.device_info.schedule or {}


class MagicalLedLastOperationSensor(MagicalLedDiagnosticSensor):
    _attr_name = "Last operation"
    _attr_icon = "mdi:progress-wrench"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_last_operation"

    @property
    def native_value(self):
        return self.runtime.state.last_operation

    @property
    def extra_state_attributes(self):
        return {
            "last_error": self.runtime.state.last_error,
            "available": self.runtime.state.available,
        }


class MagicalLedRSSISensor(MagicalLedDiagnosticSensor):
    """BLE RSSI as reported at connect time."""

    _attr_name = "Bluetooth signal"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = "dBm"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_rssi"

    @property
    def native_value(self):
        return self.runtime.state.rssi


class MagicalLedReconnectCountSensor(MagicalLedDiagnosticSensor):
    """Number of successful connects/reconnects in this runtime."""

    _attr_name = "Reconnect count"
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_reconnect_count"

    @property
    def native_value(self):
        return self.runtime.state.reconnect_count


class MagicalLedLastConnectSensor(MagicalLedDiagnosticSensor):
    """Timestamp of last successful connection."""

    _attr_name = "Last connected"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_last_connect_at"

    @property
    def native_value(self):
        val = self.runtime.state.last_connect_at
        if not val:
            return None
        from datetime import datetime

        try:
            return datetime.fromisoformat(val)
        except ValueError:
            return None


class MagicalLedLastDisconnectSensor(MagicalLedDiagnosticSensor):
    """Timestamp of last disconnect."""

    _attr_name = "Last disconnected"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bluetooth-off"

    def __init__(self, runtime, entry_id, address, name) -> None:
        super().__init__(runtime, entry_id, address, name)
        self._attr_unique_id = f"{entry_id}_last_disconnect_at"

    @property
    def native_value(self):
        val = self.runtime.state.last_disconnect_at
        if not val:
            return None
        from datetime import datetime

        try:
            return datetime.fromisoformat(val)
        except ValueError:
            return None
