# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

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

[Unreleased]: https://github.com/Zehir/terraillon-ble/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Zehir/terraillon-ble/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Zehir/terraillon-ble/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Zehir/terraillon-ble/releases/tag/v0.1.0
