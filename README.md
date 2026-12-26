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

The pairing step may be optional: the scale's password turned out to be derived from its Bluetooth address, which the integration uses when it has none stored. If weighings don't come in, pair it.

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
weighing_id: "3f0c..."
person: Alice
```

`weighing_id` and `person` tell which stored weighing it is and who it was assigned to (`null` when in doubt), see below.

## People

One history per person, kept by the integration and shared by all your scales: whichever scale someone uses, the weighing goes to the same history. On the [weighings page](#page-and-card), or under **Settings → Devices & services → Terraillon BLE → Configure**, you can:

- **Add, edit or remove a person.** An approximate weight helps to recognize them until their first weighing.
- **Assign or delete weighings.** Pick one or more weighings, then who they belong to, or delete them.
- **Settings**: the tolerance, 3 kg by default.

A new weighing is assigned on its own when a single person's weight, taken from their closest weighing in time, is within the tolerance. When several people match, or none, it waits for you to assign it. The same goes while someone's weight is unknown (no weighing and no approximate weight).

Once there is at least one person, a **Weighings** device appears with:

| Entity | Description |
|---|---|
| `sensor.weighings_weight_<person>` | Latest weight of this person (kg) |
| `sensor.weighings_to_assign` | Number of weighings assigned to nobody |
| `select.weighings_last_weighing_by` | Who the latest weighing belongs to: pick someone to assign or correct it from a dashboard |

(Entity IDs are in English whatever the language of Home Assistant.)

People, weighings and settings are kept when you remove a scale, even the last one: they come back when you add a scale again. To erase them, remove the people along with their weighings, and delete the weighings to assign, before removing the scale.

### Page and card

The device page has a link (**Visit**) to a page listing the weighings: each one to assign is shown with its weight, its time and one button per person, then a graph of everyone (30 days, 90 days, 1 year or everything), each with their color: click a name to hide or show someone. Click a point to see the weighing, change who it belongs to or delete it. Administrators also get the settings there: people and their colors, tolerance, and whether the buttons to assign a weighing show the weight of each person. The card has its own option for the latter, and one to hide the graph, in its visual editor.

The same content is available as a dashboard card, **Terraillon BLE** in the card picker, with nothing else to install:

```yaml
type: custom:terraillon-ble-card
title: Weighings        # optional
show_chart: false       # optional, hide the graph
show_person_weight: false   # optional, hide the weight under each name when assigning
```

The page and the card are not limited to administrators: every user of Home Assistant can see, assign and delete weighings there. Only administrators can change the settings.

### Graphs

There are three places to see the weight of someone over time:

| Where | Follows corrections | Time of each weighing |
|---|---|---|
| **Weighings page and card** | Yes | Exact |
| **Statistics graph** card, with the statistic `<person> (Terraillon BLE)` | Yes | Rounded to the hour |
| **Sensor history** (its details, History panel) | **No** | When Home Assistant received it |

Home Assistant has no way to correct the history of a sensor: after deleting or reassigning a weighing, the sensor shows the right weight again but its history keeps the wrong value, until it is purged (after 10 days by default).

If that bothers you, keep the sensors but don't record their history. In `configuration.yaml` (complete your `recorder:` section if you already have one):

```yaml
recorder:
  exclude:
    entity_globs:
      - sensor.weighings_weight_*
```

Restart Home Assistant, then run this action once, under **Developer tools → Actions**, to erase what was already recorded:

```yaml
action: recorder.purge_entities
data:
  entity_globs:
    - sensor.weighings_weight_*
  keep_days: 0
```

What you lose: the graph in the details of these sensors, and these sensors in the History panel. Their current value, the statistics and the graphs of the page and card are not affected.

### Actions

| Action | Description |
|---|---|
| `terraillon_ble.get_weighings` | Returns the weighings, optionally of one `person` or only the `unassigned` ones |
| `terraillon_ble.assign_weighing` | Assigns `weighing_id` to `person` (a name), or to nobody without it |
| `terraillon_ble.delete_weighing` | Deletes `weighing_id` |

For example, to be asked on your phone when in doubt:

```yaml
mode: parallel
triggers:
  - trigger: event
    event_type: terraillon_ble_measurement
    event_data:
      latest: true
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.person is none and trigger.event.data.weighing_id is not none }}"
actions:
  - variables:
      id: "{{ trigger.event.data.weighing_id }}"
  - action: notify.mobile_app_my_phone
    data:
      message: "{{ trigger.event.data.weight }} kg: who is it?"
      data:
        actions:
          - action: "ALICE_{{ id }}"
            title: Alice
          - action: "BOB_{{ id }}"
            title: Bob
  - wait_for_trigger:
      - trigger: event
        event_type: mobile_app_notification_action
        event_data:
          action: "ALICE_{{ id }}"
      - trigger: event
        event_type: mobile_app_notification_action
        event_data:
          action: "BOB_{{ id }}"
    timeout: "12:00:00"
    continue_on_timeout: false
  - action: terraillon_ble.assign_weighing
    data:
      weighing_id: "{{ id }}"
      person: "{{ 'Alice' if wait.trigger.event.data.action.startswith('ALICE') else 'Bob' }}"
```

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

Each session logs the scale's services, every frame received and sent.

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
