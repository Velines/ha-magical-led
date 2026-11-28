"""Config flow for Magical LED."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

if TYPE_CHECKING:
    from homeassistant.components.bluetooth import BluetoothServiceInfoBleak

# py-magical-led is imported lazily inside methods so the config flow module can
# still load and show a clear error when the dependency is unavailable.
from .const import (
    CONF_ADDRESS,
    CONF_ALLOW_PERSISTENT_STORE,
    CONF_FLIP_X,
    CONF_FLIP_Y,
    CONF_NAME,
    CONF_TRANSPOSE,
    DEFAULT_ALLOW_PERSISTENT_STORE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _name_for_device(device) -> str:
    name = getattr(device, "name", None) or "Magical LED"
    address = getattr(device, "address", "unknown")
    return f"{name} ({address})"


class MagicalLedConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Magical LED."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered: dict[str, str] = {}
        self._discovery_info: Any | None = None

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> FlowResult:
        """Handle Bluetooth discovery."""
        address = discovery_info.address
        await self.async_set_unique_id(address.lower())
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        self._discovered[address] = discovery_info.name or address
        self.context["title_placeholders"] = {"name": discovery_info.name or address}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm Bluetooth discovery."""
        assert self._discovery_info is not None
        address = self._discovery_info.address
        name = self._discovery_info.name or "Magical LED"
        if user_input is not None:
            return await self._async_create_entry(address, user_input.get(CONF_NAME, name))
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema({vol.Optional(CONF_NAME, default=name): str}),
            description_placeholders={"address": address, "name": name},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            action = user_input.get("action")
            if action == "scan":
                return await self.async_step_scan()
            if action == "manual":
                return await self.async_step_manual()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("action", default="scan"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(value="scan", label="Scan for devices"),
                                selector.SelectOptionDict(
                                    value="manual", label="Enter address manually"
                                ),
                            ],
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Scan for compatible devices."""
        errors: dict[str, str] = {}
        if user_input is not None and CONF_ADDRESS in user_input:
            address = user_input[CONF_ADDRESS].strip()
            discovered_name = self._discovered.get(address, "Magical LED")
            raw_name = (user_input.get(CONF_NAME) or "").strip()
            name = raw_name or discovered_name
            await self.async_set_unique_id(address.lower())
            self._abort_if_unique_id_configured()
            return await self._async_validate_and_create(address, name)

        if user_input is not None and user_input.get("action") == "manual":
            return await self.async_step_manual()
        if user_input is not None and user_input.get("action") == "scan":
            user_input = None  # fall through to perform scan

        if user_input is None or CONF_ADDRESS not in user_input:
            discovered: dict[str, str] = {}
            try:
                from homeassistant.components import bluetooth

                for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
                    if info.manufacturer_data.get(0x5254, b"").startswith(b"\x00\x56"):
                        discovered[info.address] = _name_for_device(info)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("HA bluetooth discovery lookup skipped", exc_info=True)

            if not discovered:
                try:
                    from magical_led import scan

                    devices = await scan(timeout=8)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Scan failed")
                    devices = []
                    errors["base"] = "scan_failed"

                for dev in devices:
                    discovered[dev.address] = _name_for_device(dev)

            self._discovered = discovered

        options = [
            selector.SelectOptionDict(value=addr, label=label)
            for addr, label in self._discovered.items()
        ]
        if not options:
            if "base" not in errors:
                errors["base"] = "no_devices_found"
            return self.async_show_form(
                step_id="scan",
                data_schema=vol.Schema(
                    {
                        vol.Required("action", default="scan"): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[
                                    selector.SelectOptionDict(value="scan", label="Scan again"),
                                    selector.SelectOptionDict(
                                        value="manual", label="Enter address manually"
                                    ),
                                ],
                                mode=selector.SelectSelectorMode.LIST,
                            )
                        )
                    }
                ),
                errors=errors,
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options, mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Optional(CONF_NAME, default="Magical LED"): str,
            }
        )
        return self.async_show_form(step_id="scan", data_schema=schema, errors=errors)

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manual address entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip()
            name = user_input.get(CONF_NAME, "Magical LED").strip() or "Magical LED"
            if not address:
                errors["base"] = "cannot_connect"
                return self.async_show_form(
                    step_id="manual",
                    data_schema=vol.Schema(
                        {
                            vol.Required(CONF_ADDRESS): str,
                            vol.Optional(CONF_NAME, default=name): str,
                        }
                    ),
                    errors=errors,
                )
            await self.async_set_unique_id(address.lower())
            self._abort_if_unique_id_configured()
            return await self._async_validate_and_create(address, name, errors)
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default="Magical LED"): str,
                }
            ),
            errors=errors,
        )

    async def _async_validate_and_create(
        self, address: str, name: str, errors: dict[str, str] | None = None
    ) -> FlowResult:
        errors = errors if errors is not None else {}
        try:
            ble_device = None
            try:
                from homeassistant.components import bluetooth

                ble_device = bluetooth.async_ble_device_from_address(
                    self.hass, address, connectable=True
                )
            except Exception:  # noqa: BLE001
                ble_device = None

            if ble_device is not None:
                from bleak import BleakClient
                from bleak_retry_connector import establish_connection

                from magical_led import Strip

                client = await establish_connection(BleakClient, ble_device, name)
                try:
                    strip = Strip(client)
                    await strip.read_version()
                finally:
                    await client.disconnect()
            else:
                from magical_led import connect

                async with connect(address, timeout=15) as strip:
                    await strip.read_version()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Failed to connect/validate %s", address)
            errors["base"] = "cannot_connect"
            return self.async_show_form(
                step_id="manual",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_ADDRESS, default=address): str,
                        vol.Optional(CONF_NAME, default=name): str,
                    }
                ),
                errors=errors,
            )
        return await self._async_create_entry(address, name)

    async def _async_create_entry(self, address: str, name: str) -> FlowResult:
        return self.async_create_entry(
            title=name,
            data={CONF_ADDRESS: address, CONF_NAME: name},
            options={CONF_ALLOW_PERSISTENT_STORE: DEFAULT_ALLOW_PERSISTENT_STORE},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return MagicalLedOptionsFlow()


class MagicalLedOptionsFlow(config_entries.OptionsFlow):
    """Options flow."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ALLOW_PERSISTENT_STORE,
                        default=self.config_entry.options.get(
                            CONF_ALLOW_PERSISTENT_STORE, DEFAULT_ALLOW_PERSISTENT_STORE
                        ),
                    ): bool,
                    vol.Required(
                        CONF_FLIP_X,
                        default=self.config_entry.options.get(CONF_FLIP_X, False),
                    ): bool,
                    vol.Required(
                        CONF_FLIP_Y,
                        default=self.config_entry.options.get(CONF_FLIP_Y, False),
                    ): bool,
                    vol.Required(
                        CONF_TRANSPOSE,
                        default=self.config_entry.options.get(CONF_TRANSPOSE, False),
                    ): bool,
                }
            ),
        )
