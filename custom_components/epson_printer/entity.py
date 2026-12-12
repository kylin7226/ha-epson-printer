"""Shared base entity for the Epson Printer integration.

Centralises the three things every entity needs: a stable unique id, the
device registry entry, and — most importantly — availability semantics.

Availability rule
-----------------
The printer can be powered off at any moment. Home Assistant's default
``CoordinatorEntity.available`` is ``coordinator.last_update_success``, which
would flip every entity to ``unavailable`` on the first failed poll. The
coordinator therefore never fails a poll; it keeps the last known values and
reports ``DATA_ONLINE = False``. Entities stay available and keep showing those
values, while a dedicated connection-status entity shows the offline state.
"""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_IPP_UUID,
    DATA_PRODUCT,
    DOMAIN,
    IPP_DOMAIN,
    KEY_FIRMWARE,
    KEY_MAC_ADDRESS,
    KEY_MODEL,
    KEY_SERIAL,
    MANUFACTURER,
)
from .coordinator import EpsonPrinterCoordinator


class EpsonPrinterEntity(CoordinatorEntity[EpsonPrinterCoordinator]):
    """Base entity: stable unique ids, device info, offline-tolerant state."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EpsonPrinterCoordinator) -> None:
        super().__init__(coordinator)

    @property
    def product(self) -> dict[str, Any]:
        """Parsed product-status section (may be cached while offline)."""
        data = self.coordinator.data or {}
        return data.get(DATA_PRODUCT, {}) or {}

    @property
    def device_unique_id(self) -> str:
        ipp_uuid = self.coordinator.entry.data.get(CONF_IPP_UUID)
        if ipp_uuid:
            return ipp_uuid
        serial = self.product.get(KEY_SERIAL)
        if serial:
            return serial
        return self.coordinator.entry.data[CONF_HOST].lower()

    @property
    def device_info(self) -> DeviceInfo:
        serial = self.product.get(KEY_SERIAL)
        ipp_uuid = self.coordinator.entry.data.get(CONF_IPP_UUID)
        mac = self.product.get(KEY_MAC_ADDRESS)

        identifiers: set[tuple[str, str]] = (
            {(IPP_DOMAIN, ipp_uuid)} if ipp_uuid else {(DOMAIN, self.device_unique_id)}
        )

        connections: set[tuple[str, str]] = set()
        if mac:
            connections.add(("mac", mac))

        return DeviceInfo(
            identifiers=identifiers,
            manufacturer=MANUFACTURER,
            model=self.product.get(KEY_MODEL),
            name=self.coordinator.entry.data.get(CONF_NAME)
            or self.product.get(KEY_MODEL)
            or self.coordinator.entry.data[CONF_HOST],
            sw_version=self.product.get(KEY_FIRMWARE),
            serial_number=serial,
            connections=connections,
            configuration_url=f"{self.coordinator.base_url}/",
        )

    @property
    def available(self) -> bool:
        """Stay available while the printer is offline.

        Values may be stale (last successful poll) but they are real, and a
        ``unavailable`` entity cannot be used in dashboards/automations at all.
        """
        return super().available
