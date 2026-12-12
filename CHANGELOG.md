# Changelog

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
