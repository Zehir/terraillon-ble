# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- One history per person, shared by all the scales: add people on the weighings
  page or in the integration's options. Weighings are
  assigned on their own when a single person matches, and wait to be assigned
  otherwise.
- Assign, correct or delete weighings from the options, with the
  `get_weighings`, `assign_weighing` and `delete_weighing` actions, or, for the
  latest one, with a select entity.
- Page linked from the device, and dashboard card, to assign, correct and delete
  weighings with their weight and time in view. The page also has the settings.
- Graph of everyone's weight on the page and card, at the exact time of each
  weighing, with a color per person. Click a point to correct or delete it.
- Weight sensor and long-term statistic for each person, and a sensor counting
  the weighings to assign.
- `weighing_id` and `person` in the `terraillon_ble_measurement` event.

### Changed

- Entity IDs are in English whatever the language of Home Assistant. Existing
  entities keep theirs.
- The minimum version is now Home Assistant 2025.10. Detecting that the scale is
  awake already needed it: 2025.1 was announced by mistake.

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
