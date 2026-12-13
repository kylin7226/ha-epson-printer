# Changelog

## [0.4.1] - 2026-12-13

### Added

- Feature switches in the options flow for data that not every model can
  report. Each group is only created while its switch is on, so the UI never
  shows rows that can never hold a value:
  - **Page counters** (off by default) — `pages_*`, `function_*`,
    `pages_size_*`, `pages_language_*`
  - **IPP** (off by default) — `ipp_*` sensors **and** the `ipp_print_file`
    action
  - **Diagnostics** (off by default) — firmware, maintenance box, scanner
    status, first print date, paper source
  - **Maintenance actions** (on by default) — `clean_printhead`,
    `nozzle_check`, `initialize`
- `printer_status` and the ink-level sensors are always on: they are scraped
  over HTTP and every supported model reports them. Serial number, MAC address
  and Epson Connect status are always on too — the device page uses the same
  values
- **`print_status` sensor** (`device_class: enum`) — what the printer is doing
  right now, scraped over HTTP and normalised to `idle` / `printing` / `error` /
  `offline`, so automations do not have to match a model-specific string such
  as `Available.`. The raw text is exposed as the `raw_status` attribute
- **`ip_address` sensor** — the printer's address, always available (it comes
  from the config entry, not from the printer), with the full web UI URL in the
  `url` attribute. The device page already carries a clickable link via
  `configuration_url`
- **Diagnostics now include the connection details** — a `network` block with
  `host`, `port`, `scheme`, `url`, `ipp_port` and `raw_port`. The LAN address is
  no longer redacted (it is what a bug report needs); serial number, MAC address
  and IPP identifiers stay hidden
- **`button.refresh`** — polls the printer immediately instead of waiting for
  the next interval (uses `async_refresh`, so a press is never swallowed by the
  request-refresh cooldown)

### Changed

- Actions are registered per option instead of unconditionally, so a disabled
  group no longer leaves a button in the UI that cannot work
- `printer_status` is split out of the diagnostics group and stays available
  even when diagnostics are switched off

## [0.4.0] - 2026-12-12

### Added

- `connection_status` sensor (`device_class: enum`, states 在线/离线 —
  Online/Offline) — the only entity that changes when the printer disappears.
  Attributes: `last_success` (last successful read), `last_online` (last
  transition to online), `last_offline` (last transition to offline)
- Last-known-value cache in `.storage`: ink levels / counters / identity **and
  the online/offline timestamps** are restored when Home Assistant restarts
  while the printer is powered off. A restart no longer moves `last_offline`
  forward — the real moment the printer went offline is preserved
- One-time automatic entry reload when the printer first answers after an
  offline startup, so model-specific entities (ink colours, counters,
  diagnostics) are created without a manual HA restart
- `offline.py` helpers (`merge_section`, `has_data`, `is_empty`) + tests
- Adaptive polling: the interval follows the printer state — the configured
  interval (default 5 min) with a full poll while online, twice that interval
  while offline
- Configurable polling interval back in the options flow (minutes, default 5,
  range 1–60)

### Changed

- **An offline printer is no longer an error — it is a state**: an
  unreachable printer used to surface as `unavailable` + a logged error; it now
  surfaces as `离线` / `Offline` on `connection_status`, while every other
  entity stays available and keeps showing the last successfully read values.
  `_async_update_data` never raises `UpdateFailed`; logging is a single `info`
  on the transition and `debug` afterwards
- While offline only the status page is probed: the maintenance page and the
  IPP attributes are no longer requested (their cached values are kept), so an
  offline printer costs one HTTP request per cycle instead of three plus IPP
- `ipp_state` reports `offline` while unreachable; live IPP metrics (queued
  jobs, uptime, accepting jobs, state reason, ppm) report `unknown` instead of
  stale numbers
- Missing values now surface as `unknown` rather than `unavailable`
- Ink sensors fall back to the full colour list (disabled by default) when no
  ink data is known yet, instead of not being created at all
- Device/entity data is stored on `entry.runtime_data` instead of
  `hass.data[DOMAIN]`; actions are removed when the last entry is unloaded
- `unique_id` is now strictly the IPP UUID or the serial number — the flow
  refuses to create an entry when neither can be read (an IP-based id would
  duplicate the device after a DHCP lease change)
- Added `diagnostics.py` (redacted) and a Home Assistant test suite
  (`tests/test_config_flow.py`, `tests/test_init.py`); added `pyproject.toml`
  with ruff + pytest configuration

## [0.3.2] - 2026-09-13

### Added

- hassfest CI (home-assistant/actions/hassfest@master)
- HACS validate CI (hacs/action@main)
- tag-triggered auto Release workflow
- PR template + Issue template

### Fixed

- manifest: remove deprecated keys (authors/icon/homeassistant)
- manifest: canonical key order (domain, name, then alphabetical)
- services.yaml: remove deprecated device target filters
- .gitignore: allow CHANGELOG.md and PR template (were excluded by `*.md`)

## [0.3.1] - 2026-07-11

- Full Chinese localization (README + HA UI translations)
- services.yaml cleanup
