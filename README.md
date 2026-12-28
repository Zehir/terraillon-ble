# Terraillon BLE

[![Home Assistant minimum version](https://img.shields.io/badge/Home%20Assistant-2025.10%2B-%232C3E50?logo=homeassistant&logoColor=41BDF5&style=for-the-badge)](https://www.home-assistant.io/)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-%232C3E50?logo=homeassistantcommunitystore&logoColor=41BDF5&style=for-the-badge)](https://hacs.xyz/docs/faq/custom_repositories/)
[![GitHub Release](https://img.shields.io/github/v/release/Zehir/terraillon-ble?sort=semver&display_name=release&style=for-the-badge&color=2980B9)](https://github.com/Zehir/terraillon-ble/releases/latest)
[![Validate](https://img.shields.io/github/actions/workflow/status/Zehir/terraillon-ble/validate.yml?branch=main&label=Validate&style=for-the-badge&color=2980B9)](https://github.com/Zehir/terraillon-ble/actions/workflows/validate.yml)
[![GitHub Repo stars](https://img.shields.io/github/stars/Zehir/terraillon-ble?style=for-the-badge&color=16A085)](https://github.com/Zehir/terraillon-ble/stargazers)
[![GitHub Sponsors](https://img.shields.io/github/sponsors/Zehir?style=for-the-badge&color=16A085)](https://github.com/sponsors/Zehir)

<!-- description_start -->

Home Assistant integration for **Terraillon Bluetooth bathroom scales** (smart scale Web Coach One, CS4123PB), fully local: Home Assistant talks to the scale over Bluetooth, no Terraillon app or cloud needed.

Requires [Home Assistant 2025.10](https://www.home-assistant.io/)+ with Bluetooth (a local adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html)).

<!-- description_end -->

Website: [English](https://zehir.github.io/terraillon-ble/) · [Français](https://zehir.github.io/terraillon-ble/fr/)

<p align="center">
  <img src="https://raw.githubusercontent.com/Zehir/terraillon-ble/main/custom_components/terraillon_ble/brand/icon@2x.png" width="160" />
</p>

> 🇫🇷 **En français :** intégration Home Assistant pour les **pèse-personnes connectés Terraillon** (balance Bluetooth Web Coach One). Le poids remonte directement dans Home Assistant en Bluetooth, en local, sans l'application Terraillon ni le cloud. Fonctionne avec un adaptateur Bluetooth ou un proxy Bluetooth ESPHome.

The scale is built on a Transtek module and speaks the same protocol as the Trisa Body Analyze supported by [openScale](https://github.com/oliexdev/openScale) (GATT service `0x7802`).

## Supported scales

| Model | Reference | Bluetooth name | Status |
|---|---|---|---|
| Web Coach One | CS4123PB | `01266…` (14 digits) | ✅ Tested |

Other Terraillon scales advertising service `0x7802` are discovered too and may work, as may other Transtek-based scales using the same protocol. Got one? Please [report your scale](https://github.com/Zehir/terraillon-ble/issues/new?template=new_scale.yml) with its model and a debug log, working or not, so it can be added to this table.

## Installation

### HACS

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Zehir&repository=terraillon-ble&category=integration)

Or by hand:

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/Zehir/terraillon-ble`, category **Integration**.
2. Install **Terraillon BLE**, then restart Home Assistant.

### Manual

Copy `custom_components/terraillon_ble` into your `config/custom_components/` folder, then restart Home Assistant.

## Setup

Home Assistant needs Bluetooth: a local adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) near the scale.

1. Step on the scale to wake it up. It is discovered under **Settings → Devices & services** (or add **Terraillon BLE** by hand).
2. **Pair it once**: hold the **UNIT** button on the back of the scale until the display shows the `Pa` animation. Home Assistant connects and stores the password the scale hands out.

The pairing step may be optional: the scale's password turned out to be derived from its Bluetooth address, which the integration uses when it has none stored.

If weighings don't come in, pair it: after 3 sessions in a row without any, a warning in **Settings → System → Repairs** suggests it too.

## Entities and events

| Entity | Description |
|---|---|
| `sensor.<name>_weight` | Weight of the latest weighing (kg) |
| `sensor.<name>_last_weighing` | Time of the latest weighing (from the scale's clock, which the integration sets) |

Both keep their value across restarts.

Every weighing, including older ones the scale kept in memory while Home Assistant was out of reach, fires an event `terraillon_ble_measurement`:

```yaml
address: "AA:BB:CC:DD:EE:FF"
weight: 72.4            # kg
timestamp: "2026-12-13T19:57:25+00:00"
latest: true            # newest weighing of this sync
raw: "9f283200fe..."    # raw frame, for debugging
```

(Entity IDs are in English whatever the language of Home Assistant.)

## Several people

This integration only talks to the scale. To keep one history per person, use [People Weight Tracker](https://github.com/Zehir/people-weight-tracker): it assigns each weighing to the right person on its own, lets you choose when in doubt, correct mistakes, and see everyone on a graph. It works with any scale, and gets the exact time and the stored weighings from this one.

## How it works

When the scale wakes up it advertises; Home Assistant connects, then:

1. Pairing mode only: the scale sends `A0` + a 4-byte password, stored by the integration, which answers `21`.
2. The scale sends `A1` + a 4-byte challenge on characteristic `0x8A82`; the integration answers on `0x8A81` with `20` + (challenge XOR password), `02` + the current time (seconds since 2010-01-01 UTC), then `22`.
3. The scale sends its stored weighings on `0x8A21`: a flags byte, the weight (24-bit mantissa + signed base-10 exponent) and a timestamp.

Home Assistant only calls back a Bluetooth listener when the advertisement content changes, and the scale's never does: the integration also checks every 2 seconds when the adapters last heard the scale, and connects when it is awake.

## Debugging

```yaml
logger:
  logs:
    custom_components.terraillon_ble: debug
```

Each session logs the scale's services and frames exchanged. By default, pairing and authentication secrets (`0xA0`/`0x20`), the last 4 characters of the Bluetooth MAC address, and weighing/append frames are redacted. If raw weighing frames are needed for troubleshooting, you can enable **Show weight in logs** in the integration options (**Settings → Devices & services → Terraillon BLE → Configure**); remember to disable it afterwards and review logs before sharing them publicly.

## Community

Questions, feedback or a scale to share? Join the discussion:

- [Home Assistant community forum thread](https://community.home-assistant.io/t/terraillon-ble-local-bluetooth-integration-for-terraillon-bathroom-scales-web-coach-one/1041272)
- [Reddit post on r/homeassistant](https://www.reddit.com/r/homeassistant/comments/1ytdzpw/i_made_a_fully_local_bluetooth_integration_for/)

Bugs and scale reports go to [GitHub issues](https://github.com/Zehir/terraillon-ble/issues).

## Support

If this integration is useful to you, you can support its development through [GitHub Sponsors](https://github.com/sponsors/Zehir).

## Credits

The code of this integration was entirely generated by Claude Opus 5.5, and tested working on a real scale by the maintainer.

See [CREDITS.md](CREDITS.md). Not affiliated with Terraillon or Transtek.

## License

[MIT](LICENSE.md) © Zehir
