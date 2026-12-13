"""Epson Printer integration — HTML scraping + IPP state + Raw control."""

from __future__ import annotations

import logging
import os

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import device_registry as dr

from .const import (
    CONF_CONVERT_OFFICE,
    CONF_ENABLE_IPP,
    CONF_ENABLE_MAINTENANCE,
    CONF_IPP_UUID,
    CONF_SOFFICE_PATH,
    DATA_PRODUCT,
    DEFAULT_ENABLE_IPP,
    DEFAULT_ENABLE_MAINTENANCE,
    DEFAULT_SOFFICE_PATH,
    DOMAIN,
    IPP_DOMAIN,
    SERVICE_CLEAN_PRINTHEAD,
    SERVICE_INITIALIZE,
    SERVICE_IPP_PRINT_FILE,
    SERVICE_NOZZLE_CHECK,
    SERVICE_PRINT,
    SERVICE_PRINT_FILE,
    SERVICE_PRINT_TEXT,
)
from .control import EpsonPrinterControl
from .coordinator import EpsonPrinterCoordinator
from .ipp_client import EpsonIppClient
from .offline import has_data
from .print_router import route_print

_LOGGER = logging.getLogger(__name__)

type EpsonConfigEntry = ConfigEntry[EpsonPrinterCoordinator]

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]

# All actions this integration can register, grouped by the option that
# enables them, so unloading the last entry can remove them again.
_ALWAYS_ON_SERVICES: tuple[str, ...] = (
    SERVICE_PRINT_TEXT,
    SERVICE_PRINT_FILE,
    SERVICE_PRINT,
)
_IPP_SERVICES: tuple[str, ...] = (SERVICE_IPP_PRINT_FILE,)
_MAINTENANCE_SERVICES: tuple[str, ...] = (
    SERVICE_CLEAN_PRINTHEAD,
    SERVICE_NOZZLE_CHECK,
    SERVICE_INITIALIZE,
)
_SERVICES: tuple[str, ...] = (
    *_ALWAYS_ON_SERVICES,
    *_IPP_SERVICES,
    *_MAINTENANCE_SERVICES,
)


def _any_option(hass: HomeAssistant, key: str, default: bool) -> bool:
    """True when any configured printer has this option enabled."""
    return any(
        entry.options.get(key, default)
        for entry in hass.config_entries.async_entries(DOMAIN)
    )


def _find_ipp_identifier(hass: HomeAssistant, host: str) -> str | None:
    """Find the IPP device identifier for a host (for device merging)."""
    registry = dr.async_get(hass)
    needle = host.lower()
    for device in registry.devices.values():
        ipp_id: str | None = None
        for identifier_tuple in device.identifiers:
            domain = identifier_tuple[0]
            if domain == IPP_DOMAIN:
                if len(identifier_tuple) >= 2:
                    ipp_id = str(identifier_tuple[1])
                break
        if ipp_id is None:
            continue
        if needle and needle in (device.configuration_url or "").lower():
            return ipp_id
    return None


async def async_setup_entry(hass: HomeAssistant, entry: EpsonConfigEntry) -> bool:
    """Set up Epson Printer from a config entry."""
    host = entry.data.get(CONF_HOST)
    if host:
        registry_ipp_id = _find_ipp_identifier(hass, host)
        if registry_ipp_id and registry_ipp_id != entry.data.get(CONF_IPP_UUID):
            _LOGGER.debug(
                "Updating ipp_uuid for entry %s: %r -> %r",
                entry.entry_id,
                entry.data.get(CONF_IPP_UUID),
                registry_ipp_id,
            )
            hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_IPP_UUID: registry_ipp_id},
            )

    coordinator = EpsonPrinterCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    # Modern per-entry storage: typed, no global hass.data registry.
    entry.runtime_data = coordinator

    # Register RAW print control services
    _register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _schedule_entity_backfill(hass, entry, coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EpsonConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        # Actions are registered globally (once), so they must be removed with
        # the last entry — otherwise they survive an uninstall until restart.
        if len(hass.config_entries.async_entries(DOMAIN)) <= 1:
            for service in _SERVICES:
                hass.services.async_remove(DOMAIN, service)
        else:
            # Another printer is still configured: re-sync, because the entry
            # that just went away may have been the one enabling an optional
            # action.
            _register_services(hass)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: EpsonConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _schedule_entity_backfill(
    hass: HomeAssistant,
    entry: EpsonConfigEntry,
    coordinator: EpsonPrinterCoordinator,
) -> None:
    """Reload once when the first successful poll reveals the printer's data.

    Entities are built from the data known at setup time. If the printer was
    offline (or asleep) during startup, model-specific entities — ink colours,
    function counters, diagnostics — could not be created yet. A single reload
    after the printer answers backfills them, so the user never has to restart
    Home Assistant by hand.
    """
    if has_data((coordinator.data or {}).get(DATA_PRODUCT)):
        return

    reload_scheduled = False

    @callback
    def _maybe_reload() -> None:
        nonlocal reload_scheduled
        if reload_scheduled or not has_data(
            (coordinator.data or {}).get(DATA_PRODUCT)
        ):
            return
        reload_scheduled = True
        _LOGGER.info(
            "Printer data became available for %s; reloading once to create the "
            "full entity set",
            entry.data[CONF_HOST],
        )
        hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))

    entry.async_on_unload(coordinator.async_add_listener(_maybe_reload))


# ── Service registration ───────────────────────────────────────────────────

def _resolve_printer_entry_id(
    hass: HomeAssistant, call: ServiceCall
) -> str | None:
    """Resolve the target entry_id from service call data.

    Priority:
      1. ``entry_id`` parameter in the service call
      2. ``host`` parameter in the service call (match by host)
      3. First available entry (single-printer fallback)

    Returns ``None`` when no entry is configured or found.
    """
    entries = hass.config_entries.async_entries(DOMAIN)

    # 1. Explicit entry_id
    entry_id = str(call.data.get("entry_id", "") or "")
    for entry in entries:
        if entry.entry_id == entry_id:
            return entry.entry_id

    # 2. Match by host
    host = str(call.data.get("host", "") or "")
    if host:
        for entry in entries:
            if entry.data.get(CONF_HOST) == host:
                return entry.entry_id

    # 3. First available entry
    for entry in entries:
        return entry.entry_id

    _LOGGER.error("No Epson printer entries configured")
    return None


def _register_services(hass: HomeAssistant) -> None:
    """Register the print/control actions enabled by the current options.

    ``print`` / ``print_text`` / ``print_file`` always exist (RAW 9100 works on
    every model). The IPP and maintenance actions are opt-in, so an action that
    can never succeed does not show up in the UI as a button that does nothing.
    """

    def _entry_host(call: ServiceCall) -> str | None:
        entry_id = _resolve_printer_entry_id(hass, call)
        if entry_id is None:
            return None
        return hass.config_entries.async_get_entry(entry_id).data[CONF_HOST]

    async def _handle_print_text(call: ServiceCall):
        host = _entry_host(call)
        if host is None:
            return
        control = EpsonPrinterControl(host, 9100)
        text = call.data.get("text", "")
        if not await hass.async_add_executor_job(control.print_text, text):
            _LOGGER.error("Failed to print text")

    async def _handle_print_file(call: ServiceCall):
        host = _entry_host(call)
        if host is None:
            return
        control = EpsonPrinterControl(host, 9100)
        filepath = call.data.get("filepath", "")
        if not await hass.async_add_executor_job(control.print_file, filepath):
            _LOGGER.error("Failed to print file: %s", filepath)

    async def _handle_ipp_print_file(call: ServiceCall):
        """Print a file via IPP (supports JPEG, PNG, PDF)."""
        host = _entry_host(call)
        if host is None:
            return
        file_path = call.data.get("file_path", "")
        job_name = call.data.get("job_name")

        if not file_path:
            _LOGGER.error("IPP print: no file_path provided")
            return

        # MIME type hint — print_job auto-converts JPEG/PNG/BMP to PWG-Raster
        ext = os.path.splitext(file_path)[1].lower()
        mime_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".pdf": "application/pdf",
            ".tif": "image/tiff",
            ".tiff": "image/tiff",
            ".bmp": "image/bmp",
        }
        doc_format = mime_map.get(ext, "application/octet-stream")

        try:
            with open(file_path, "rb") as f:
                file_bytes = f.read()
        except OSError as err:
            _LOGGER.error("IPP print: cannot read file %s: %s", file_path, err)
            return

        ipp = EpsonIppClient(host, 631, use_ssl=True)
        result = await hass.async_add_executor_job(
            ipp.print_job, file_bytes, doc_format, job_name
        )
        if not result or result.get("job_id") is None:
            _LOGGER.error("IPP print failed for %s", file_path)

    async def _handle_clean_printhead(call: ServiceCall):
        host = _entry_host(call)
        if host is None:
            return
        if not await hass.async_add_executor_job(
            EpsonPrinterControl(host, 9100).clean_printhead,
            call.data.get("deep", False),
        ):
            _LOGGER.error("Failed to clean printhead")

    async def _handle_nozzle_check(call: ServiceCall):
        host = _entry_host(call)
        if host is None:
            return
        if not await hass.async_add_executor_job(
            EpsonPrinterControl(host, 9100).nozzle_check
        ):
            _LOGGER.error("Failed to run nozzle check")

    async def _handle_initialize(call: ServiceCall):
        """Send ESC @ to reset the printer to its initial state."""
        host = _entry_host(call)
        if host is None:
            return
        if not await hass.async_add_executor_job(
            EpsonPrinterControl(host, 9100).initialize
        ):
            _LOGGER.error("Failed to initialize printer")

    async def _handle_print(call: ServiceCall):
        """Unified print entry point (smart routing via print_router)."""
        entry_id = _resolve_printer_entry_id(hass, call)
        if entry_id is None:
            return
        entry = hass.config_entries.async_get_entry(entry_id)
        host = entry.data[CONF_HOST]
        content = call.data.get("content", "")
        content_type = call.data.get("content_type", "auto")
        job_name = call.data.get("job_name")
        convert_office = entry.options.get(CONF_CONVERT_OFFICE, False)
        soffice = entry.options.get(CONF_SOFFICE_PATH, DEFAULT_SOFFICE_PATH)
        result = await hass.async_add_executor_job(
            route_print,
            host,
            content,
            content_type,
            job_name,
            convert_office,
            soffice,
        )
        if not result.get("ok"):
            _LOGGER.error(
                "Print failed: %s (channel=%s)",
                result.get("note"),
                result.get("channel"),
            )

    handlers = {
        SERVICE_PRINT_TEXT: _handle_print_text,
        SERVICE_PRINT_FILE: _handle_print_file,
        SERVICE_IPP_PRINT_FILE: _handle_ipp_print_file,
        SERVICE_CLEAN_PRINTHEAD: _handle_clean_printhead,
        SERVICE_NOZZLE_CHECK: _handle_nozzle_check,
        SERVICE_INITIALIZE: _handle_initialize,
        SERVICE_PRINT: _handle_print,
    }

    enabled = set(_ALWAYS_ON_SERVICES)
    if _any_option(hass, CONF_ENABLE_IPP, DEFAULT_ENABLE_IPP):
        enabled.update(_IPP_SERVICES)
    if _any_option(hass, CONF_ENABLE_MAINTENANCE, DEFAULT_ENABLE_MAINTENANCE):
        enabled.update(_MAINTENANCE_SERVICES)

    for name, handler in handlers.items():
        if name in enabled:
            if not hass.services.has_service(DOMAIN, name):
                hass.services.async_register(DOMAIN, name, handler)
        elif hass.services.has_service(DOMAIN, name):
            _LOGGER.debug("Removing disabled action %s.%s", DOMAIN, name)
            hass.services.async_remove(DOMAIN, name)
