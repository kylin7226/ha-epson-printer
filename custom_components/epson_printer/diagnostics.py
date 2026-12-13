"""Diagnostics support for Epson Printer.

Dumps the coordinator payload (parsed status + page counters + IPP attributes)
together with the connection details. The LAN address is kept on purpose — it
is the first thing needed to reproduce a problem — while the serial number, MAC
address and IPP identifiers stay redacted.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    CONF_HOST,
    CONF_IPP_PORT,
    CONF_IPP_UUID,
    CONF_PORT,
    CONF_RAW_PORT,
    CONF_SCHEME,
    DATA_IPP,
    DATA_LAST_SUCCESS,
    DATA_MAINTENANCE,
    DATA_ONLINE,
    DATA_PRODUCT,
    KEY_MAC_ADDRESS,
    KEY_SERIAL,
)

# ``CONF_HOST`` is deliberately NOT redacted: the address is needed to debug a
# connection problem, and it is only a LAN address. Everything that identifies
# the physical unit stays hidden.
TO_REDACT = {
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
        "network": {
            "host": entry.data.get(CONF_HOST),
            "port": entry.data.get(CONF_PORT),
            "scheme": entry.data.get(CONF_SCHEME),
            "url": f"{coordinator.base_url}/",
            "ipp_port": entry.data.get(CONF_IPP_PORT),
            "raw_port": entry.data.get(CONF_RAW_PORT),
        },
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
