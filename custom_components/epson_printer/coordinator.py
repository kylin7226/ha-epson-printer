"""DataUpdateCoordinator: fetches HTML status pages (ink/pages) + IPP state.

URL fallback: tries Advanced UI paths first, falls back to Basic UI paths.
Supports printers with /ADVANCED/INFO_PRTINFO/TOP (fieldset) and
/HTML/TOP/PRTINFO.HTML (li.tank) web interfaces.

Offline behaviour
-----------------
The printer is not permanently online (it is powered off, asleep, or off the
network most of the day). A failed poll therefore must never:

* raise ``UpdateFailed`` — that turns every entity into ``unavailable`` and
  makes Home Assistant log an error on each retry;
* wipe the parsed payload — ink levels would disappear.

Instead the coordinator keeps the last successfully parsed sections (also
persisted to ``.storage`` so a restart while offline restores them), returns
them unchanged, and exposes ``DATA_ONLINE`` so entities can show an "offline"
state while still displaying the last known values.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CACHE_SAVE_DELAY_SECONDS,
    CACHE_STORAGE_VERSION,
    COMMON_PATHS,
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_SCHEME,
    DATA_IPP,
    DATA_LAST_OFFLINE,
    DATA_LAST_ONLINE,
    DATA_LAST_SUCCESS,
    DATA_MAINTENANCE,
    DATA_ONLINE,
    DATA_PRODUCT,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    HTTP_TIMEOUT_SECONDS,
    LANG_ENGLISH,
    MAINTENANCE_PATHS,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    OFFLINE_SCAN_MULTIPLIER,
    PRODUCT_STATUS_PATHS,
    get_insecure_ssl_ctx,
)
from .ipp_client import EpsonIppClient
from .offline import merge_section
from .parser import detect_page_format, parse_maintenance, parse_product_status

_LOGGER = logging.getLogger(__name__)

# Errors that simply mean "the printer is not reachable right now".
_OFFLINE_ERRORS = (
    aiohttp.ClientError,
    asyncio.TimeoutError,
    OSError,
    ConnectionError,
)


def _scan_interval_from_options(entry: ConfigEntry) -> timedelta:
    """Full-poll interval from the options flow (minutes), clamped.

    Defaults to ``DEFAULT_SCAN_INTERVAL`` when unset or invalid; the offline
    probe interval is derived from it by ``OFFLINE_SCAN_MULTIPLIER``.
    """
    raw = entry.options.get(CONF_SCAN_INTERVAL, int(DEFAULT_SCAN_INTERVAL.total_seconds() // 60))
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_SCAN_INTERVAL
    minutes = min(max(minutes, MIN_SCAN_INTERVAL_MINUTES), MAX_SCAN_INTERVAL_MINUTES)
    return timedelta(minutes=minutes)


def _local_iso(value: datetime | None) -> str | None:
    """Render a timestamp for the state attributes (local time, no microsecs)."""
    return dt_util.as_local(value).isoformat(timespec="seconds") if value else None


class EpsonPrinterCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls HTML status pages + IPP attributes, merges into one dict."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # Online: user-configurable (default 5 min) with a full poll.
        # Offline: derived from it (×2 by default), status-page probe only.
        online_interval = _scan_interval_from_options(entry)
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({entry.data[CONF_HOST]})",
            update_interval=online_interval,
            config_entry=entry,
        )
        self.entry = entry
        self._session = async_get_clientsession(hass)
        self._language_set = False
        self._page_format: str | None = None
        host = entry.data[CONF_HOST]
        self._ipp_client = EpsonIppClient(host, 631)

        # Last-known-good sections, kept in memory and persisted to .storage.
        self._cache: dict[str, dict[str, Any]] = {
            DATA_MAINTENANCE: {},
            DATA_PRODUCT: {},
            DATA_IPP: {},
        }
        self._store: Store[dict[str, Any]] = Store(
            hass,
            CACHE_STORAGE_VERSION,
            f"{DOMAIN}.{entry.entry_id}.cache",
        )
        self.online: bool | None = None
        self.last_success: datetime | None = None
        # When the printer went offline / came back, so the history survives a
        # restart (persisted in the same cache file).
        self.last_online: datetime | None = None
        self.last_offline: datetime | None = None
        self._offline_logged: bool = False
        self._online_interval: timedelta = online_interval
        self._offline_interval: timedelta = online_interval * OFFLINE_SCAN_MULTIPLIER

    @property
    def base_url(self) -> str:
        scheme = self.entry.data.get(CONF_SCHEME, "https")
        host = self.entry.data[CONF_HOST]
        port = int(self.entry.data.get(CONF_PORT, DEFAULT_PORT))
        default_port = 80 if scheme == "http" else 443
        if port == default_port:
            return f"{scheme}://{host}"
        return f"{scheme}://{host}:{port}"

    def _build_url(self, path: str) -> str:
        """Build an absolute URL for a given path."""
        return f"{self.base_url}{path}"

    # ── Cached payload ─────────────────────────────────────────────────────

    def _snapshot(self) -> dict[str, Any]:
        """Return the current payload, including availability metadata."""
        return {
            DATA_MAINTENANCE: self._cache[DATA_MAINTENANCE],
            DATA_PRODUCT: self._cache[DATA_PRODUCT],
            DATA_IPP: self._cache[DATA_IPP],
            DATA_ONLINE: self.online,
            DATA_LAST_SUCCESS: _local_iso(self.last_success),
            DATA_LAST_ONLINE: _local_iso(self.last_online),
            DATA_LAST_OFFLINE: _local_iso(self.last_offline),
        }

    async def _async_load_cache(self) -> None:
        """Restore the last known values and timestamps (survives restarts)."""
        try:
            stored = await self._store.async_load()
        except Exception as err:  # noqa: BLE001 - cache is best effort
            _LOGGER.debug("Could not read cached printer data: %s", err)
            return
        if not isinstance(stored, dict):
            return

        for key in (DATA_MAINTENANCE, DATA_PRODUCT, DATA_IPP):
            value = stored.get(key)
            if isinstance(value, dict) and value:
                self._cache[key] = value

        self.last_success = self._parse_stored_time(stored, DATA_LAST_SUCCESS)
        self.last_online = self._parse_stored_time(stored, DATA_LAST_ONLINE)
        self.last_offline = self._parse_stored_time(stored, DATA_LAST_OFFLINE)

        # Restoring the previous reachability keeps the offline-since timestamp
        # meaningful: if the printer is still off after a restart, the first
        # probe must not overwrite when it actually went offline.
        if isinstance(stored.get(DATA_ONLINE), bool):
            self.online = stored[DATA_ONLINE]

        if self.online is False:
            self._apply_interval(False)

        _LOGGER.debug(
            "Restored cached printer data (online: %s, last success: %s, "
            "offline since: %s, inks: %s)",
            self.online,
            _local_iso(self.last_success),
            _local_iso(self.last_offline),
            list(self._cache[DATA_PRODUCT].get("ink_levels", {}) or {}),
        )

    @staticmethod
    def _parse_stored_time(stored: dict[str, Any], key: str) -> datetime | None:
        value = stored.get(key)
        return dt_util.parse_datetime(value) if isinstance(value, str) else None

    def _async_schedule_save(self) -> None:
        self._store.async_delay_save(self._data_to_save, CACHE_SAVE_DELAY_SECONDS)

    def _data_to_save(self) -> dict[str, Any]:
        return {
            DATA_MAINTENANCE: self._cache[DATA_MAINTENANCE],
            DATA_PRODUCT: self._cache[DATA_PRODUCT],
            DATA_IPP: self._cache[DATA_IPP],
            DATA_ONLINE: self.online,
            DATA_LAST_SUCCESS: (self.last_success.isoformat() if self.last_success else None),
            DATA_LAST_ONLINE: (self.last_online.isoformat() if self.last_online else None),
            DATA_LAST_OFFLINE: (self.last_offline.isoformat() if self.last_offline else None),
        }

    # ── Refresh ────────────────────────────────────────────────────────────

    async def async_config_entry_first_refresh(self) -> None:
        """First refresh: restore cache, detect page format, then refresh."""
        await self._async_load_cache()
        try:
            first_path = PRODUCT_STATUS_PATHS[0]
            html = await self._fetch_single(first_path)
            self._page_format = detect_page_format(html)
            _LOGGER.info("Detected page format: %s (via %s)", self._page_format, first_path)
        except Exception as exc:  # noqa: BLE001 - printer may be offline
            _LOGGER.debug("Advanced UI probe failed: %s. Trying basic...", exc)
            try:
                basic_path = PRODUCT_STATUS_PATHS[1]
                html = await self._fetch_single(basic_path)
                self._page_format = detect_page_format(html)
                _LOGGER.info("Detected page format: %s (via %s)", self._page_format, basic_path)
            except Exception as exc2:  # noqa: BLE001
                _LOGGER.debug(
                    "Could not detect page format (%s); printer is probably offline. "
                    "Keeping cached values and defaulting to advanced UI.",
                    exc2,
                )
                self._page_format = "advanced"
        await super().async_config_entry_first_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        """Poll the printer.

        Two modes, switched automatically by the previous result:

        * **online** (also the very first poll): the configured interval
          (default 5 min) with a full poll — status page + maintenance page +
          IPP attributes, fetched in parallel;
        * **offline**: the configured interval × ``OFFLINE_SCAN_MULTIPLIER``
          (10 min by default) with a single cheap probe of the status page.
          The maintenance page and the IPP attributes are NOT queried, since
          they cannot answer while the printer is off — their cached values
          are kept.

        Never raises for connectivity problems: an offline printer is a normal
        state, so the last known values are returned with ``online: False``.
        """
        was_offline = self.online is False

        if not self._language_set and not was_offline:
            try:
                await self._set_language_english()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not switch printer UI to English: %s", err)
            else:
                self._language_set = True

        if was_offline:
            # Cheap probe only: is the printer back?
            try:
                product_html = await self._fetch_html(PRODUCT_STATUS_PATHS)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                return self._mark_offline(f"probe failed: {err}")

            if product_html is None:
                return self._mark_offline("no response on any known status path")

            # It answered — refresh everything else in this same cycle.
            try:
                maintenance_html, ipp_data = await asyncio.gather(
                    self._fetch_html(MAINTENANCE_PATHS),
                    self._fetch_ipp(),
                )
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Post-recovery fetch failed (non-fatal): %s", err)
                maintenance_html, ipp_data = None, {}
        else:
            try:
                maintenance_html, product_html, ipp_data = await asyncio.gather(
                    self._fetch_html(MAINTENANCE_PATHS),
                    self._fetch_html(PRODUCT_STATUS_PATHS),
                    self._fetch_ipp(),
                )
            except asyncio.CancelledError:
                raise
            except _OFFLINE_ERRORS as err:
                return self._mark_offline(f"unreachable: {err}")
            except Exception as err:  # noqa: BLE001 - never fail the poll
                return self._mark_offline(f"unexpected error: {err}")

            if product_html is None:
                return self._mark_offline("no response on any known status path")

        try:
            maintenance = await self.hass.async_add_executor_job(
                parse_maintenance, maintenance_html or ""
            )
            product = await self.hass.async_add_executor_job(parse_product_status, product_html)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - broken page, keep last values
            return self._mark_offline(f"could not parse status page: {err}")

        return self._mark_online(maintenance, product, ipp_data or {})

    def _apply_interval(self, online: bool) -> None:
        """Switch the polling interval with the printer's state.

        Online  → the configured interval (default 5 min, full poll).
        Offline → that interval × ``OFFLINE_SCAN_MULTIPLIER`` (10 min by
                  default, status-page probe only).

        Mutating ``update_interval`` here is picked up by the coordinator when
        it schedules the next refresh right after this update returns.
        """
        target = self._online_interval if online else self._offline_interval
        if self.update_interval != target:
            _LOGGER.debug(
                "Polling interval for %s -> %s (%s)",
                self.entry.data[CONF_HOST],
                target,
                "online" if online else "offline",
            )
            self.update_interval = target

    def _mark_online(
        self,
        maintenance: dict[str, Any],
        product: dict[str, Any],
        ipp: dict[str, Any],
    ) -> dict[str, Any]:
        """Store a successful poll, falling back to cached values per field."""
        now = datetime.now(UTC)
        was_offline = self.online is False

        self.online = True
        self.last_success = now
        if was_offline or self.last_online is None:
            # Transition into "online" (or the very first poll).
            self.last_online = now
        self._apply_interval(True)

        if was_offline:
            _LOGGER.info(
                "Printer %s is back online (was offline for %s)",
                self.entry.data[CONF_HOST],
                _local_iso(self.last_offline) or "unknown",
            )
            self._offline_logged = False

        self._cache[DATA_MAINTENANCE] = merge_section(self._cache[DATA_MAINTENANCE], maintenance)
        self._cache[DATA_PRODUCT] = merge_section(self._cache[DATA_PRODUCT], product)
        if ipp:
            self._cache[DATA_IPP] = ipp
        if not product:
            _LOGGER.debug("Status page returned no parsable data; keeping cached values")

        self._async_schedule_save()
        return self._snapshot()

    def _mark_offline(self, reason: str) -> dict[str, Any]:
        """Return the last known values and flag the printer as offline."""
        became_offline = self.online is not False

        if became_offline:
            # Only a transition counts: a restart that restores "offline" from
            # the cache must not move the offline-since timestamp forward.
            self.last_offline = datetime.now(UTC)

        if not self._offline_logged:
            _LOGGER.info(
                "Printer %s is offline (%s). Keeping last known values (last successful poll: %s)",
                self.entry.data[CONF_HOST],
                reason,
                _local_iso(self.last_success) or "never",
            )
            self._offline_logged = True
        else:
            _LOGGER.debug("Printer %s still offline: %s", self.entry.data[CONF_HOST], reason)

        self.online = False
        self._apply_interval(False)

        if became_offline:
            # Persist the transition so "offline since" survives a restart.
            self._async_schedule_save()

        return self._snapshot()

    # ── Transports ─────────────────────────────────────────────────────────

    async def _fetch_single(self, path: str) -> str:
        """Fetch a single HTML page from the printer. Raises on error."""
        url = self._build_url(path)
        timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS)
        kwargs: dict[str, Any] = {}
        if self.base_url.startswith("https"):
            kwargs["ssl_context"] = get_insecure_ssl_ctx()
        else:
            kwargs["ssl"] = False
        async with self._session.get(url, timeout=timeout, **kwargs) as resp:
            resp.raise_for_status()
            return await resp.text(encoding="utf-8", errors="replace")

    async def _fetch_html(self, paths: tuple[str, ...]) -> str | None:
        """Fetch HTML, trying each path in order until one succeeds.

        Returns the first successful response, or ``None`` when every path
        failed (i.e. the printer is offline). Never raises — the caller decides
        whether "no page" means offline.
        """
        errors: list[str] = []
        for path in paths:
            try:
                return await self._fetch_single(path)
            except (aiohttp.ClientResponseError, aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Fetch %s failed: %s", path, err)
                errors.append(f"{path}: {err}")
                continue

        _LOGGER.debug("All paths failed for %s: %s", paths, errors)
        return None

    async def _fetch_ipp(self) -> dict:
        try:
            return await self.hass.async_add_executor_job(self._ipp_client.get_printer_attributes)
        except Exception as err:  # noqa: BLE001 - IPP is optional
            _LOGGER.debug("IPP fetch failed (non-fatal): %s", err)
            return {}

    async def _set_language_english(self) -> None:
        """Set printer language to English via POST.

        Tries advanced COMMON path first, then basic if that fails.
        Basic UI may not have a language endpoint; this is best-effort.
        """
        for path in COMMON_PATHS:
            try:
                url = self._build_url(path)
                timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS)
                kwargs: dict[str, Any] = {"data": {"SEL_LANGA": LANG_ENGLISH}, "timeout": timeout}
                if self.base_url.startswith("https"):
                    kwargs["ssl_context"] = get_insecure_ssl_ctx()
                else:
                    kwargs["ssl"] = False
                async with self._session.post(url, **kwargs) as resp:
                    resp.raise_for_status()
                    _LOGGER.debug("Language set to English via %s", path)
                    return
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Language set via %s failed: %s", path, err)
                continue
        _LOGGER.debug("Could not set language to English (no path worked)")
