"""Setup / unload / entity tests (Bronze: test-init, test-device, test-entities)."""

from __future__ import annotations

from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.epson_printer.const import (
    CONF_ENABLE_IPP,
    CONF_ENABLE_PAGES,
    CONF_HOST,
    CONF_IPP_UUID,
    CONF_NAME,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_SCHEME,
    DOMAIN,
    KEY_PAGES_TOTAL,
    KEY_SERIAL,
)
from custom_components.epson_printer.diagnostics import (
    async_get_config_entry_diagnostics,
)

pytestmark = pytest.mark.asyncio

HOST = "192.0.2.10"
BASE = f"http://{HOST}"
PRODUCT_URL = f"{BASE}/PRESENTATION/ADVANCED/INFO_PRTINFO/TOP"
MAINT_URL = f"{BASE}/PRESENTATION/ADVANCED/INFO_MENTINFO/TOP"
COMMON_URL = f"{BASE}/PRESENTATION/ADVANCED/COMMON/TOP"

PRODUCT_HTML = """<html><head><title>ET-2750</title></head><body>
<ul class="inksection">
  <li class="tank"><img src="Ink_BK.PNG" height="48"><div>K</div></li>
  <li class="tank"><img src="Ink_C.PNG" height="30"><div>C</div></li>
</ul>
<dl class="values">
  <dt class="key">Serial</dt><dd class="value">ABC12345DE</dd>
</dl></body></html>"""

MAINT_HTML = """<html><body><div class="section">
  <fieldset class="group"><legend>P</legend>
    <dd class="value"><div class="preserve-white-space">1234</div></dd>
  </fieldset></div></body></html>"""


def _entry(**overrides) -> MockConfigEntry:
    data = {
        CONF_HOST: HOST,
        CONF_NAME: "ET-2750",
        CONF_SCHEME: "http",
        CONF_PORT: 80,
        CONF_IPP_UUID: "ABC12345DE",
    }
    data.update(overrides)
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="ABC12345DE",
        data=data,
        options={CONF_ENABLE_PAGES: True, CONF_ENABLE_IPP: True},
    )


def _mock_printer(aioclient_mock) -> None:
    aioclient_mock.get(PRODUCT_URL, text=PRODUCT_HTML)
    aioclient_mock.get(MAINT_URL, text=MAINT_HTML)
    aioclient_mock.post(COMMON_URL, text="")


def _state_id(hass, unique_id_suffix: str) -> str | None:
    """Resolve an entity by its unique_id suffix (stable across translations)."""
    registry = er.async_get(hass)
    for entry in registry.entities.values():
        if entry.platform == DOMAIN and entry.unique_id.endswith(unique_id_suffix):
            return entry.entity_id
    return None


async def test_setup_creates_entities_and_unload_removes_actions(hass, aioclient_mock):
    """A reachable printer sets up, exposes entities, and cleans up on unload."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.online is True
    assert entry.runtime_data.last_success is not None

    # Data really came through the coordinator.
    assert entry.runtime_data.data["product"][KEY_SERIAL] == "ABC12345DE"
    assert entry.runtime_data.data["maintenance"][KEY_PAGES_TOTAL] == 1234

    conn_id = _state_id(hass, "_connection_status")
    assert conn_id is not None
    assert hass.states.get(conn_id).state == "online"

    ink_id = _state_id(hass, "_ink_k")
    assert ink_id is not None
    assert hass.states.get(ink_id).state == "96"

    total_id = _state_id(hass, "_pages_total")
    assert hass.states.get(total_id).state == "1234"

    # Actions are registered while an entry is loaded...
    assert hass.services.has_service(DOMAIN, "print")

    # ...and removed when the last entry goes away.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not hass.services.has_service(DOMAIN, "print")


async def test_offline_startup_keeps_entities_available(hass, aioclient_mock):
    """An unreachable printer must not produce a single ``unavailable`` entity."""
    aioclient_mock.get(PRODUCT_URL, exc=aiohttp.ClientError("boom"))
    aioclient_mock.get(MAINT_URL, exc=aiohttp.ClientError("boom"))
    aioclient_mock.post(COMMON_URL, exc=aiohttp.ClientError("boom"))

    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        side_effect=OSError("unreachable"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.online is False
    # Offline → the slower probe interval.
    assert entry.runtime_data.update_interval.total_seconds() == 600

    conn_id = _state_id(hass, "_connection_status")
    assert conn_id is not None
    assert hass.states.get(conn_id).state == "offline"

    states = [hass.states.get(entity_id) for entity_id in hass.states.async_entity_ids("sensor")]
    assert states, "expected the static sensors to exist even while offline"
    assert all(state.state != STATE_UNAVAILABLE for state in states)
    assert all(state.attributes.get("friendly_name") for state in states)

    # The transition is recorded so "when did it go offline?" is answerable.
    attributes = hass.states.get(conn_id).attributes
    assert attributes["last_offline"]
    assert "last_online" not in attributes
    assert "last_success" not in attributes


async def test_feature_switches_gate_entities_and_actions(hass, aioclient_mock):
    """Optional groups are opt-in: off by default, on when the switch is set."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)
    # Start from the real defaults: pages and IPP both off.
    hass.config_entries.async_update_entry(
        entry, options={CONF_ENABLE_PAGES: False, CONF_ENABLE_IPP: False}
    )

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED

    # Core data is always there: connection state, ink, HTTP printer status.
    assert _state_id(hass, "_connection_status") is not None
    assert _state_id(hass, "_ink_k") is not None
    assert _state_id(hass, "_printer_status") is not None

    # Gated groups are absent while the switch is off.
    assert _state_id(hass, "_pages_total") is None
    assert _state_id(hass, "_ipp_state") is None

    # RAW print + maintenance actions stay available; IPP print does not.
    assert hass.services.has_service(DOMAIN, "print")
    assert hass.services.has_service(DOMAIN, "clean_printhead")
    assert not hass.services.has_service(DOMAIN, "ipp_print_file")


async def test_feature_switches_can_be_turned_on(hass, aioclient_mock):
    """Enabling the switches creates the optional entities and the IPP action."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert _state_id(hass, "_pages_total") is not None
    assert _state_id(hass, "_ipp_state") is not None
    assert hass.services.has_service(DOMAIN, "ipp_print_file")


async def test_scan_interval_option_drives_both_intervals(hass, aioclient_mock):
    """A 2-minute option means 2 min online, 4 min offline."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={CONF_SCAN_INTERVAL: 2})

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.runtime_data.online is True
    assert entry.runtime_data.update_interval.total_seconds() == 120
    # Offline probing runs at twice the configured interval.
    assert entry.runtime_data._offline_interval.total_seconds() == 240

    conn_id = _state_id(hass, "_connection_status")
    attributes = hass.states.get(conn_id).attributes
    assert attributes["last_online"]
    assert attributes["last_success"]
    assert "last_offline" not in attributes


async def test_refresh_button_triggers_an_immediate_poll(hass, aioclient_mock):
    """Pressing the button polls the printer without waiting for the interval."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    button_id = _state_id(hass, "_refresh")
    assert button_id is not None, "expected a refresh button entity"

    calls_before = len(aioclient_mock.mock_calls)
    await hass.services.async_call("button", "press", {"entity_id": button_id}, blocking=True)
    await hass.async_block_till_done()

    assert len(aioclient_mock.mock_calls) > calls_before


async def test_ip_address_sensor_and_device_link(hass, aioclient_mock):
    """The printer address is visible as a sensor and as a clickable link."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    ip_id = _state_id(hass, "_ip_address")
    assert ip_id is not None, "expected an IP address sensor"
    state = hass.states.get(ip_id)
    assert state.state == HOST
    assert state.attributes["url"] == f"http://{HOST}/"

    # The device page gets the clickable "visit" link from configuration_url.
    registry = dr.async_get(hass)
    devices = [
        d
        for d in registry.devices.values()
        if (d.configuration_url or "").startswith(f"http://{HOST}")
    ]
    assert devices, "expected the device to carry a configuration_url"
    assert devices[0].configuration_url == f"http://{HOST}/"


async def test_diagnostics_expose_ip_but_redact_identity(hass, aioclient_mock):
    """The LAN address is in the diagnostics; serial/MAC stay hidden."""
    _mock_printer(aioclient_mock)
    entry = _entry()
    entry.add_to_hass(hass)

    with patch(
        "custom_components.epson_printer.ipp_client.EpsonIppClient.get_printer_attributes",
        return_value={"printer-state": 3},
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["network"]["host"] == HOST
    assert result["network"]["url"] == f"http://{HOST}/"
    assert result["network"]["scheme"] == "http"
    assert result["network"]["port"] == 80

    # The address is no longer redacted, the physical identity still is.
    assert result["entry"]["data"]["host"] == HOST
    assert result["product"]["serial"] == "**REDACTED**"
