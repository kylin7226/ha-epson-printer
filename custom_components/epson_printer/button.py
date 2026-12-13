"""Button platform for Epson Printer — poll the printer right now.

The coordinator polls on a schedule (5 min by default, 10 min while offline).
When the user wants the current state immediately — after loading paper, after
closing the scanner lid — pressing this button triggers a refresh without
waiting for the next interval.
"""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import EpsonPrinterCoordinator
from .entity import EpsonPrinterEntity

_LOGGER = logging.getLogger(__name__)

# One press issues one HTTP round trip; no need to serialise across entities.
PARALLEL_UPDATES = 1

REFRESH_DESCRIPTION = ButtonEntityDescription(
    key="refresh",
    translation_key="refresh",
    icon="mdi:refresh",
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 - HA signature
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the refresh button."""
    coordinator: EpsonPrinterCoordinator = entry.runtime_data
    async_add_entities([EpsonRefreshButton(coordinator, REFRESH_DESCRIPTION)])


class EpsonRefreshButton(EpsonPrinterEntity, ButtonEntity):
    """Poll the printer immediately instead of waiting for the interval."""

    entity_description: ButtonEntityDescription

    def __init__(
        self,
        coordinator: EpsonPrinterCoordinator,
        description: ButtonEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{self.device_unique_id}_{description.key}"

    async def async_press(self) -> None:
        """Trigger a coordinator refresh right away."""
        _LOGGER.debug("Manual refresh requested for %s", self.coordinator.base_url)
        # ``async_refresh`` (not ``async_request_refresh``) so a press is never
        # swallowed by the 10 s request-refresh cooldown.
        await self.coordinator.async_refresh()
