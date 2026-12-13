"""Sensor platform for Epson Printer — HTML-scraped ink/pages + IPP state."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_ENABLE_DIAGNOSTICS,
    CONF_ENABLE_IPP,
    CONF_ENABLE_PAGES,
    CONNECTION_STATES,
    DATA_IPP,
    DATA_LAST_OFFLINE,
    DATA_LAST_ONLINE,
    DATA_LAST_SUCCESS,
    DATA_MAINTENANCE,
    DATA_ONLINE,
    DATA_PRODUCT,
    DEFAULT_ENABLE_DIAGNOSTICS,
    DEFAULT_ENABLE_IPP,
    DEFAULT_ENABLE_PAGES,
    FUNCTION_KEYS,
    INK_COLORS,
    KEY_CONNECTION_STATUS,
    KEY_EPSON_CONNECT_STATUS,
    KEY_FIRMWARE,
    KEY_FIRST_PRINT_DATE,
    KEY_INK_LEVELS,
    KEY_IP_ADDRESS,
    KEY_MAC_ADDRESS,
    KEY_MAINTENANCE_BOX,
    KEY_PAGES_BW,
    KEY_PAGES_BY_FUNCTION,
    KEY_PAGES_BY_LANGUAGE,
    KEY_PAGES_BY_SIZE,
    KEY_PAGES_COLOR,
    KEY_PAGES_DUPLEX,
    KEY_PAGES_SIMPLEX,
    KEY_PAGES_TOTAL,
    KEY_PAPER_SOURCE,
    KEY_PRINT_STATUS,
    KEY_PRINTER_STATUS,
    KEY_SCANNER_STATUS,
    KEY_SERIAL,
    PRINT_STATE_ERROR,
    PRINT_STATE_IDLE,
    PRINT_STATE_OFFLINE,
    PRINT_STATE_PRINTING,
    PRINT_STATES,
    STATE_OFFLINE,
    STATE_ONLINE,
)
from .coordinator import EpsonPrinterCoordinator
from .entity import EpsonPrinterEntity

_LOGGER = logging.getLogger(__name__)

UNIT_PAGES = "pages"

# Every entity reads from the shared coordinator, so there is nothing to
# throttle per entity (HA requires the constant to be defined per platform).
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EpsonSensorDescription(SensorEntityDescription):
    """Sensor description with a callable value extractor."""

    value_fn: Callable[[Mapping[str, Any]], Any]


# ── Helpers ────────────────────────────────────────────────────────────────


def _maintenance(data: Mapping[str, Any], key: str) -> Any:
    return data.get(DATA_MAINTENANCE, {}).get(key)


def _product(data: Mapping[str, Any], key: str) -> Any:
    return data.get(DATA_PRODUCT, {}).get(key)


def _function_count(data: Mapping[str, Any], key: str) -> Any:
    return data.get(DATA_MAINTENANCE, {}).get(KEY_PAGES_BY_FUNCTION, {}).get(key)


def _size_total(size_vals: Mapping[str, Any]) -> int:
    """Sum all simplex/duplex × bw/color sub-counts for one paper size."""
    return sum(v for v in size_vals.values() if v)


def _size_count(data: Mapping[str, Any], size_key: str) -> int:
    return _size_total(data.get(DATA_MAINTENANCE, {}).get(KEY_PAGES_BY_SIZE, {}).get(size_key, {}))


def _language_count(data: Mapping[str, Any], lang_key: str) -> Any:
    return data.get(DATA_MAINTENANCE, {}).get(KEY_PAGES_BY_LANGUAGE, {}).get(lang_key)


def _ink_level(data: Mapping[str, Any], colour: str) -> Any:
    return data.get(DATA_PRODUCT, {}).get(KEY_INK_LEVELS, {}).get(colour)


def _ipp_attr(data: Mapping[str, Any], attr: str) -> Any:
    return data.get(DATA_IPP, {}).get(attr)


def _is_online(data: Mapping[str, Any]) -> bool:
    """True when the last poll reached the printer (missing flag = online)."""
    return bool(data.get(DATA_ONLINE, True))


def _ipp_state(data: Mapping[str, Any]) -> str | None:
    """Live IPP state, or ``offline`` while the printer cannot be reached.

    A stale "idle" would be misleading, so an unreachable printer reports
    ``offline`` instead of the last known state.
    """
    if not _is_online(data):
        return STATE_OFFLINE
    return _format_printer_state(_ipp_attr(data, "printer-state"))


def _ipp_live_attr(data: Mapping[str, Any], attr: str) -> Any:
    """IPP attribute that is only meaningful while the printer answers."""
    if not _is_online(data):
        return None
    return _ipp_attr(data, attr)


def _yes_no(value: Any) -> str | None:
    if value is None:
        return None
    return "Yes" if value else "No"


# Substrings that identify an error/warning state. Checked BEFORE the idle
# keywords, because "unavailable" contains "available".
_ERROR_HINTS: tuple[str, ...] = (
    "unavailable",
    "not available",
    "error",
    "jam",
    "no paper",
    "out of paper",
    "paper empty",
    "cover",
    "no ink",
    "ink low",
    "maintenance",
    "warning",
    "offline",
    "not ready",
    "busy",
)
_IDLE_HINTS: tuple[str, ...] = ("available", "ready", "idle", "waiting", "sleep")


def _print_status(data: Mapping[str, Any]) -> str | None:
    """Normalise the HTTP status text into a stable enum.

    ``printer_status`` holds the model-specific string scraped from the web UI
    ("Available.", "Printing.", …). Automations cannot reasonably match on
    that, so this maps it to ``idle`` / ``printing`` / ``error`` / ``offline``.
    """
    if not _is_online(data):
        return PRINT_STATE_OFFLINE

    raw = _product(data, KEY_PRINTER_STATUS)
    if raw is None:
        return None

    text = str(raw).strip().lower()
    if not text:
        return None

    # "Printing." / "Printing (Copy)" — but not "printer ...".
    if "printing" in text or text.startswith("print "):
        return PRINT_STATE_PRINTING
    if any(hint in text for hint in _ERROR_HINTS):
        return PRINT_STATE_ERROR
    if any(hint in text for hint in _IDLE_HINTS):
        return PRINT_STATE_IDLE
    return None


def _parse_date(val: Any) -> date | None:
    """Convert a date string to a date object."""
    if val is None:
        return None
    try:
        parts = str(val).split("-")
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError, TypeError):
        return None


def _icon_for_function(name: str) -> str:
    """Return an appropriate icon for a printer function key."""
    icons = {
        "print": "mdi:printer",
        "copy": "mdi:content-copy",
        "scan": "mdi:scanner",
        "fax": "mdi:fax",
    }
    return icons.get(name, "mdi:file-document")


# ── Sensor descriptions ────────────────────────────────────────────────────

# The printer is not always on, so its reachability is reported as an explicit
# state — 在线 / 离线 — instead of Home Assistant's "unavailable". This is the
# only entity that changes when the printer disappears; everything else keeps
# the last value it read.
CONNECTION_DESCRIPTION = EpsonSensorDescription(
    key=KEY_CONNECTION_STATUS,
    translation_key="connection_status",
    device_class=SensorDeviceClass.ENUM,
    options=list(CONNECTION_STATES),
    value_fn=lambda d: STATE_ONLINE if _is_online(d) else STATE_OFFLINE,
)

# What the printer is doing right now, scraped over HTTP. Normalised to an
# enum so automations can trigger on "printing" without matching a
# model-specific string like "Available.".
PRINT_STATUS_DESCRIPTION = EpsonSensorDescription(
    key=KEY_PRINT_STATUS,
    translation_key="print_status",
    icon="mdi:printer",
    device_class=SensorDeviceClass.ENUM,
    options=list(PRINT_STATES),
    value_fn=_print_status,
)

PAGE_DESCRIPTIONS: tuple[EpsonSensorDescription, ...] = (
    EpsonSensorDescription(
        key=KEY_PAGES_TOTAL,
        translation_key="pages_total",
        icon="mdi:file-document-multiple",
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: _maintenance(d, KEY_PAGES_TOTAL),
    ),
    EpsonSensorDescription(
        key=KEY_PAGES_BW,
        translation_key="pages_bw",
        icon="mdi:file-document-outline",
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _maintenance(d, KEY_PAGES_BW),
    ),
    EpsonSensorDescription(
        key=KEY_PAGES_COLOR,
        translation_key="pages_color",
        icon="mdi:palette",
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _maintenance(d, KEY_PAGES_COLOR),
    ),
    EpsonSensorDescription(
        key=KEY_PAGES_SIMPLEX,
        translation_key="pages_simplex",
        icon="mdi:file-document-outline",
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _maintenance(d, KEY_PAGES_SIMPLEX),
    ),
    EpsonSensorDescription(
        key=KEY_PAGES_DUPLEX,
        translation_key="pages_duplex",
        icon="mdi:file-compare",
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _maintenance(d, KEY_PAGES_DUPLEX),
    ),
)

FUNCTION_DESCRIPTIONS: tuple[EpsonSensorDescription, ...] = tuple(
    EpsonSensorDescription(
        key=f"function_{name}",
        translation_key=f"function_{name}",
        icon=_icon_for_function(name),
        native_unit_of_measurement=UNIT_PAGES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda d, name=name: _function_count(d, name),
    )
    for name in FUNCTION_KEYS
)

# Core status, scraped over HTTP. Every supported model reports it, so it is
# always created — this is the one place the printer's own state is shown.
# Identity fields live here too: they are the same values the device page uses.
STATUS_DESCRIPTIONS: tuple[EpsonSensorDescription, ...] = (
    EpsonSensorDescription(
        key=KEY_PRINTER_STATUS,
        translation_key="printer_status",
        icon="mdi:printer-check",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_PRINTER_STATUS),
    ),
    EpsonSensorDescription(
        key=KEY_SERIAL,
        translation_key="serial",
        icon="mdi:barcode",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_SERIAL),
    ),
    EpsonSensorDescription(
        key=KEY_MAC_ADDRESS,
        translation_key="mac_address",
        icon="mdi:network",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_MAC_ADDRESS),
    ),
    EpsonSensorDescription(
        key=KEY_EPSON_CONNECT_STATUS,
        translation_key="epson_connect_status",
        icon="mdi:wifi-check",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_EPSON_CONNECT_STATUS),
    ),
)

# Optional diagnostics. Models without these pages (or without an IPP service)
# report nothing, so the whole group is behind the "diagnostics" switch and is
# off by default — no permanently-empty rows in the UI.
DIAGNOSTIC_DESCRIPTIONS: tuple[EpsonSensorDescription, ...] = (
    EpsonSensorDescription(
        key=KEY_FIRMWARE,
        translation_key="firmware",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _product(d, KEY_FIRMWARE),
    ),
    EpsonSensorDescription(
        key=KEY_SCANNER_STATUS,
        translation_key="scanner_status",
        icon="mdi:scanner",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_SCANNER_STATUS),
    ),
    EpsonSensorDescription(
        key=KEY_MAINTENANCE_BOX,
        translation_key="maintenance_box",
        icon="mdi:broom",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _product(d, KEY_MAINTENANCE_BOX),
    ),
    EpsonSensorDescription(
        key=KEY_FIRST_PRINT_DATE,
        translation_key="first_print_date",
        icon="mdi:calendar",
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _parse_date(_maintenance(d, KEY_FIRST_PRINT_DATE)),
    ),
)

# IPP-based sensors (real-time printer state). Values are only reported while
# the printer answers; a stale queue counter or uptime would be misleading.
IPP_DESCRIPTIONS: tuple[EpsonSensorDescription, ...] = (
    EpsonSensorDescription(
        key="ipp_state",
        translation_key="ipp_state",
        icon="mdi:printer-eye",
        value_fn=_ipp_state,
    ),
    EpsonSensorDescription(
        key="ipp_state_reason",
        translation_key="ipp_state_reason",
        icon="mdi:information-outline",
        entity_registry_enabled_default=False,
        value_fn=lambda d: _ipp_live_attr(d, "printer-state-reasons"),
    ),
    EpsonSensorDescription(
        key="ipp_uptime",
        translation_key="ipp_uptime",
        icon="mdi:clock-outline",
        native_unit_of_measurement="s",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _ipp_live_attr(d, "printer-up-time"),
    ),
    EpsonSensorDescription(
        key="ipp_model",
        translation_key="ipp_model",
        icon="mdi:label-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _ipp_attr(d, "printer-make-and-model"),
    ),
    EpsonSensorDescription(
        key="ipp_queued_jobs",
        translation_key="ipp_queued_jobs",
        icon="mdi:format-list-numbered",
        native_unit_of_measurement="jobs",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: _ipp_live_attr(d, "queued-job-count"),
    ),
    EpsonSensorDescription(
        key="ipp_accepting_jobs",
        translation_key="ipp_accepting_jobs",
        icon="mdi:check-circle-outline",
        value_fn=lambda d: _yes_no(_ipp_live_attr(d, "printer-is-accepting-jobs")),
    ),
    EpsonSensorDescription(
        key="ipp_pages_per_minute",
        translation_key="ipp_pages_per_minute",
        icon="mdi:speedometer",
        entity_registry_enabled_default=False,
        value_fn=lambda d: _ipp_live_attr(d, "pages-per-minute"),
    ),
)


def _format_printer_state(val: Any) -> str | None:
    states = {3: "idle", 4: "printing", 5: "stopped"}
    if val is None:
        return None
    return states.get(val, f"unknown ({val})")


# ── Platform setup ─────────────────────────────────────────────────────────


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 - HA signature
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Epson Printer sensors from a config entry."""
    _LOGGER.debug("sensor.async_setup_entry called for %s", entry.entry_id)
    coordinator: EpsonPrinterCoordinator = entry.runtime_data

    # Feature switches. Groups that a given model cannot answer are opt-in, so
    # the UI only shows entities that can actually hold a value.
    options = entry.options
    enable_pages: bool = options.get(CONF_ENABLE_PAGES, DEFAULT_ENABLE_PAGES)
    enable_ipp: bool = options.get(CONF_ENABLE_IPP, DEFAULT_ENABLE_IPP)
    enable_diagnostics: bool = options.get(CONF_ENABLE_DIAGNOSTICS, DEFAULT_ENABLE_DIAGNOSTICS)

    # Detect which ink colours are actually available on this printer.
    # When the printer happens to be offline at startup (and no cached values
    # exist yet) nothing is known: fall back to the full colour list, but keep
    # those entities disabled by default so no dead sensors show up. Existing
    # registry entries keep whatever the user already enabled.
    available_inks: set[str] = set()
    if coordinator.data and DATA_PRODUCT in coordinator.data:
        inks = coordinator.data[DATA_PRODUCT].get(KEY_INK_LEVELS, {}) or {}
        available_inks = set(inks)
        _LOGGER.debug(
            "Available inks: %s, coordinator.data has keys: %s",
            available_inks,
            list(coordinator.data.keys()),
        )
    else:
        _LOGGER.debug(
            "coordinator.data is %s, DATA_PRODUCT in data: %s",
            coordinator.data is None,
            DATA_PRODUCT in (coordinator.data or {}),
        )

    inks_known = bool(available_inks)
    ink_colours = tuple(c for c in INK_COLORS if c in available_inks) if inks_known else INK_COLORS

    ink_descriptions = tuple(
        EpsonSensorDescription(
            key=f"ink_{colour.lower()}",
            translation_key=f"ink_{colour.lower()}",
            icon="mdi:water",
            native_unit_of_measurement=PERCENTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            entity_registry_enabled_default=inks_known,
            value_fn=lambda d, colour=colour: _ink_level(d, colour),
        )
        for colour in ink_colours
    )

    data = coordinator.data or {}

    # Data-driven counters: one sensor per paper size / print language the
    # printer actually reports. The parser already extracts these dimensions
    # (pages_by_size / pages_by_language) but they were previously discarded.
    # Building them dynamically means no permanently-unavailable dead entities.
    maint = data.get(DATA_MAINTENANCE, {}) or {}
    by_size = maint.get(KEY_PAGES_BY_SIZE, {}) or {}
    by_language = maint.get(KEY_PAGES_BY_LANGUAGE, {}) or {}

    size_descriptions = tuple(
        EpsonSensorDescription(
            key=f"pages_size_{size_key}",
            name=f"Pages {size_key.replace('_', '/').upper()}",
            icon="mdi:file-document-outline",
            native_unit_of_measurement=UNIT_PAGES,
            state_class=SensorStateClass.TOTAL_INCREASING,
            entity_registry_enabled_default=False,
            value_fn=lambda d, sk=size_key: _size_count(d, sk),
        )
        for size_key in by_size
    )
    language_descriptions = tuple(
        EpsonSensorDescription(
            key=f"pages_language_{lang_key}",
            name=f"Pages {lang_key.replace('_', '/').upper()}",
            icon="mdi:translate",
            native_unit_of_measurement=UNIT_PAGES,
            state_class=SensorStateClass.TOTAL_INCREASING,
            entity_registry_enabled_default=False,
            value_fn=lambda d, lk=lang_key: _language_count(d, lk),
        )
        for lang_key in by_language
    )

    descriptions: list[EpsonSensorDescription] = [
        CONNECTION_DESCRIPTION,
        PRINT_STATUS_DESCRIPTION,
    ]

    # The address is configuration, not something the printer reports, so it is
    # always available — even while the printer is switched off.
    host = entry.data[CONF_HOST]
    descriptions.append(
        EpsonSensorDescription(
            key=KEY_IP_ADDRESS,
            translation_key="ip_address",
            icon="mdi:ip-network",
            entity_category=EntityCategory.DIAGNOSTIC,
            value_fn=lambda _d, host=host: host,
        )
    )

    descriptions += list(STATUS_DESCRIPTIONS)

    if enable_pages:
        descriptions += list(PAGE_DESCRIPTIONS)

        # Only expose function counters the printer actually reports. Many
        # models publish only a subset (e.g. copy/scan/fax but no print
        # counts), so creating the rest just yields dead entities.
        for desc in FUNCTION_DESCRIPTIONS:
            fname = desc.key.split("_", 1)[1]
            if _function_count(data, fname) is not None:
                descriptions.append(desc)

    descriptions += list(ink_descriptions)

    if enable_diagnostics:
        # Only expose diagnostic sensors that have a value on this printer
        # (e.g. scanner_status / maintenance_box are absent on many models).
        for desc in DIAGNOSTIC_DESCRIPTIONS:
            if desc.value_fn(data) is not None:
                descriptions.append(desc)

    # Paper source (current tray size + media type). Only when the printer
    # actually reports it — many models expose no paper-source page, so
    # building the sensors unconditionally would yield dead entities.
    paper_source = data.get(DATA_PRODUCT, {}).get(KEY_PAPER_SOURCE) or {}
    if enable_diagnostics and (paper_source.get("size") or paper_source.get("type")):
        descriptions.append(
            EpsonSensorDescription(
                key="paper_source_size",
                translation_key="paper_source_size",
                icon="mdi:file-document",
                entity_category=EntityCategory.DIAGNOSTIC,
                value_fn=lambda d: (d.get(DATA_PRODUCT, {}).get(KEY_PAPER_SOURCE) or {}).get(
                    "size"
                ),
            )
        )
        descriptions.append(
            EpsonSensorDescription(
                key="paper_source_type",
                translation_key="paper_source_type",
                icon="mdi:file-document",
                entity_category=EntityCategory.DIAGNOSTIC,
                value_fn=lambda d: (d.get(DATA_PRODUCT, {}).get(KEY_PAPER_SOURCE) or {}).get(
                    "type"
                ),
            )
        )

    if enable_ipp:
        descriptions += list(IPP_DESCRIPTIONS)

    if enable_pages:
        descriptions += list(size_descriptions)
        descriptions += list(language_descriptions)

    async_add_entities(EpsonPrinterSensor(coordinator, description) for description in descriptions)


# ── Sensor entity ──────────────────────────────────────────────────────────


class EpsonPrinterSensor(EpsonPrinterEntity, SensorEntity):
    """Generic sensor backed by ``EpsonSensorDescription.value_fn``.

    Availability comes from ``EpsonPrinterEntity``: the sensor stays available
    (and keeps reporting the last known value) while the printer is offline.
    """

    entity_description: EpsonSensorDescription

    def __init__(
        self,
        coordinator: EpsonPrinterCoordinator,
        description: EpsonSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{self.device_unique_id}_{description.key}"

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def icon(self) -> str | None:
        """Return the icon."""
        if self.entity_description and self.entity_description.icon:
            return self.entity_description.icon
        return super().icon

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose when the printer was last seen, and the raw status text."""
        data = self.coordinator.data or {}

        if self.entity_description.key == KEY_PRINT_STATUS:
            raw = _product(data, KEY_PRINTER_STATUS)
            return {"raw_status": raw} if raw else None

        if self.entity_description.key == KEY_IP_ADDRESS:
            return {"url": f"{self.coordinator.base_url}/"}

        if self.entity_description.key != KEY_CONNECTION_STATUS:
            return None

        attributes = {
            "last_success": data.get(DATA_LAST_SUCCESS),
            "last_online": data.get(DATA_LAST_ONLINE),
            "last_offline": data.get(DATA_LAST_OFFLINE),
        }
        return {key: value for key, value in attributes.items() if value} or None
