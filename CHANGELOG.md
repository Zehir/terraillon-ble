# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- README and website: Terraillon BLE is now in the HACS default repositories, so
  the install steps no longer add a custom repository.

## [1.0.0] - 2026-12-28

### Added

- Warn in Home Assistant Repairs when the scale connects several times in a row
  without sending any weighing, and suggest pairing it again.
- CI: run the `pytest` unit and security regression test suite in
  `.github/workflows/validate.yml`.

### Fixed

- Answer `CMD_BROADCAST_ID` (`0x21`) once per session when a scale re-enters
  pairing mode (`0xA0`) with the already stored password, preventing the scale
  from staying stuck in `Pa` mode until session timeout and backoff.

### Security

- Mask the pairing password (`0xA0`) and challenge-response (`0x20`) payloads in
  debug logs, logging only the opcode and payload length.
- Redact the last 4 characters of the Bluetooth address in all integration logs.
- Redact weighing frames in debug logs by default. The new "Show weight in logs"
  option (disabled by default) shows them for troubleshooting.
- Ask for confirmation in Home Assistant Repairs before replacing an already
  stored pairing password.
- Handle malformed or excessive Bluetooth data and connection errors more
  robustly.
- Harden the GitHub Actions workflow.

## [0.3.0] - 2026-12-27

### Changed

- Entity IDs are in English whatever the language of Home Assistant. Existing
  entities keep theirs.
- The minimum version is now Home Assistant 2025.10. Detecting that the scale is
  awake already needed it: 2025.1 was announced by mistake.
- When the scale sends several stored weighings, their events are fired from the
  oldest to the newest.
- To split weighings between people, the documentation now points to
  [People Weight Tracker](https://github.com/Zehir/people-weight-tracker).

## [0.2.0] - 2026-12-14

### Changed

- **Breaking:** sensor unique IDs are now in English: `<address>_weight` and
  `<address>_last_weighing` (previously `<address>_poids` and
  `<address>_derniere_pesee`). There is no migration: after updating, Home
  Assistant creates new entities and the old ones become unavailable. Delete
  the old entities under Settings → Entities, then rename the new ones if you
  want to keep the previous entity IDs. Existing history and long-term
  statistics stay attached to the old entities.
- CI: the HACS validation now runs with no ignored check (the brand icon is
  found in the integration's `brand` folder), as required to be listed in the
  HACS default repositories.

## [0.1.1] - 2026-12-14

### Added

- Integration icon (brand folder, Home Assistant 2026.3+).
- Sponsor, credits and README badges.

## [0.1.0] - 2026-12-13

### Added

- First release: local Bluetooth integration for Terraillon scales (Web Coach One).

[Unreleased]: https://github.com/Zehir/terraillon-ble/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Zehir/terraillon-ble/compare/v0.3.0...v1.0.0
[0.3.0]: https://github.com/Zehir/terraillon-ble/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Zehir/terraillon-ble/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Zehir/terraillon-ble/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Zehir/terraillon-ble/releases/tag/v0.1.0
