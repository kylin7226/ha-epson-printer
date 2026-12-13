"""Config flow tests — every success / error / abort path.

Bronze rule ``test-config-flow``: success, each error, each abort, and adding
the same device twice.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.epson_printer.const import (
    CONF_CONVERT_OFFICE,
    CONF_ENABLE_DIAGNOSTICS,
    CONF_ENABLE_IPP,
    CONF_ENABLE_MAINTENANCE,
    CONF_ENABLE_PAGES,
    CONF_HOST,
    CONF_IPP_UUID,
    CONF_SCAN_INTERVAL,
    CONF_SOFFICE_PATH,
    DOMAIN,
    KEY_MODEL,
    KEY_SERIAL,
)

pytestmark = pytest.mark.asyncio

FLOW = "custom_components.epson_printer.config_flow"
IDENTITY = {KEY_MODEL: "ET-2750", KEY_SERIAL: "ABC12345DE"}


async def _start_manual(hass):
    """Open the flow and land on the manual-IP form (mDNS scan finds nothing)."""
    with patch(f"{FLOW}.EpsonPrinterConfigFlow._scan_lan", return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual_ip"
    return result


async def test_manual_ip_success(hass):
    """A printer with a serial number is added, using the serial as unique id."""
    result = await _start_manual(hass)

    with (
        patch(f"{FLOW}._validate_host", return_value=IDENTITY),
        patch(f"{FLOW}._lookup_ipp_identifier_by_host", return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.10"}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ET-2750"
    assert result["data"][CONF_HOST] == "192.0.2.10"
    assert result["data"][CONF_IPP_UUID] is None
    assert result["result"].unique_id == "ABC12345DE"


async def test_ipp_uuid_wins_over_serial(hass):
    """The IPP UUID is preferred so the entry merges with the core IPP device."""
    result = await _start_manual(hass)

    with (
        patch(f"{FLOW}._validate_host", return_value=IDENTITY),
        patch(f"{FLOW}._lookup_ipp_identifier_by_host", return_value="ipp-uuid-1"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.10"}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "ipp-uuid-1"


async def test_cannot_connect(hass):
    """An unreachable printer keeps the user on the form with an error."""
    result = await _start_manual(hass)

    with patch(f"{FLOW}._validate_host", side_effect=OSError("boom")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.99"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_no_unique_id_is_refused(hass):
    """Without serial or UUID the entry is refused — the IP is never used."""
    result = await _start_manual(hass)

    with (
        patch(f"{FLOW}._validate_host", return_value={KEY_MODEL: "ET-2750"}),
        patch(f"{FLOW}._lookup_ipp_identifier_by_host", return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.10"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_unique_id"}
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_duplicate_device_aborts(hass):
    """Adding the same printer twice aborts instead of creating a second entry."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="ABC12345DE",
        data={CONF_HOST: "192.0.2.10", CONF_IPP_UUID: None},
    ).add_to_hass(hass)

    result = await _start_manual(hass)
    with (
        patch(f"{FLOW}._validate_host", return_value=IDENTITY),
        patch(f"{FLOW}._lookup_ipp_identifier_by_host", return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "192.0.2.11"}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_select_discovered_printer(hass):
    """Picking a printer found by the mDNS scan validates it, then creates it."""
    discovered = [
        {
            "host": "192.0.2.10",
            "model": "ET-2750",
            "title": "ET-2750",
            "uuid": "scan-uuid",
        }
    ]
    with patch(f"{FLOW}.EpsonPrinterConfigFlow._scan_lan", return_value=discovered):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["step_id"] == "select_printer"

    with patch(f"{FLOW}._validate_host", return_value=IDENTITY):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"printer": "0"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "scan-uuid"


async def test_options_flow_exposes_scan_interval(hass):
    """The polling interval is configurable; print routing stays configurable too."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="ABC12345DE",
        data={CONF_HOST: "192.0.2.10"},
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    schema = result["data_schema"].schema
    keys = {str(k) for k in schema}
    assert CONF_SCAN_INTERVAL in keys
    assert CONF_CONVERT_OFFICE in keys
    assert CONF_SOFFICE_PATH in keys
    # Feature switches for data not every model can report.
    assert CONF_ENABLE_PAGES in keys
    assert CONF_ENABLE_IPP in keys
    assert CONF_ENABLE_DIAGNOSTICS in keys
    assert CONF_ENABLE_MAINTENANCE in keys

    # Defaults to 5 minutes.
    default = next(k.default() for k in schema if str(k) == CONF_SCAN_INTERVAL)
    assert default == 5

    # Pages / IPP / diagnostics start off; maintenance actions start on.
    flags = {
        str(k): k.default()
        for k in schema
        if str(k)
        in (CONF_ENABLE_PAGES, CONF_ENABLE_IPP, CONF_ENABLE_DIAGNOSTICS, CONF_ENABLE_MAINTENANCE)
    }
    assert flags == {
        CONF_ENABLE_PAGES: False,
        CONF_ENABLE_IPP: False,
        CONF_ENABLE_DIAGNOSTICS: False,
        CONF_ENABLE_MAINTENANCE: True,
    }

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 2,
            CONF_CONVERT_OFFICE: True,
            CONF_ENABLE_PAGES: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_SCAN_INTERVAL] == 2
    assert result["data"][CONF_ENABLE_PAGES] is True


async def test_options_flow_rejects_out_of_range_interval(hass):
    """A 0-minute or 999-minute interval is rejected by the schema."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="ABC12345DE",
        data={CONF_HOST: "192.0.2.10"},
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(vol.Invalid):
        result["data_schema"]({CONF_SCAN_INTERVAL: 0})
    with pytest.raises(vol.Invalid):
        result["data_schema"]({CONF_SCAN_INTERVAL: 999})
