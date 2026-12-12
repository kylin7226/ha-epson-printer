"""Diagnostics support for Epson Printer.

Dumps the coordinator payload (parsed status + page counters + IPP attributes)
with the identifying values redacted, so a bug report can be debugged without
leaking serial numbers, MAC addresses or the LAN address.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    CONF_HOST,
    CONF_IPP_UUID,
    DATA_IPP,
    DATA_LAST_SUCCESS,
    DATA_MAINTENANCE,
    DATA_ONLINE,
    DATA_PRODUCT,
    KEY_MAC_ADDRESS,
    KEY_SERIAL,
)

TO_REDACT = {
    CONF_HOST,
    CONF_IPP_UUID,
    KEY_SERIAL,
    KEY_MAC_ADDRESS,
    "printer-uri",
    "printer-uuid",
    "printer-info",
    "printer-location",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,  # noqa: ARG001 - HA signature
    entry: Any,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data or {}

    return {
        "entry": async_redact_data(
            {
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
        "state": {
            "online": data.get(DATA_ONLINE),
            "last_success": data.get(DATA_LAST_SUCCESS),
            "polling_interval_seconds": (
                coordinator.update_interval.total_seconds() if coordinator.update_interval else None
            ),
        },
        "product": async_redact_data(dict(data.get(DATA_PRODUCT, {})), TO_REDACT),
        "maintenance": dict(data.get(DATA_MAINTENANCE, {})),
        "ipp": async_redact_data(dict(data.get(DATA_IPP, {})), TO_REDACT),
    }
