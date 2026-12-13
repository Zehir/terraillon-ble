# Terraillon BLE

Home Assistant integration for **Terraillon Bluetooth bathroom scales**, fully local: Home Assistant talks to the scale over Bluetooth, no Terraillon app or cloud needed.

The scale is built on a Transtek module and speaks the same protocol as the Trisa Body Analyze supported by [openScale](https://github.com/oliexdev/openScale) (GATT service `0x7802`).

## Supported scales

| Model | Reference | Bluetooth name | Status |
|---|---|---|---|
| Web Coach One | CS4123PB | `01266…` (14 digits) | ✅ Tested |

Other Terraillon scales advertising service `0x7802` are discovered too and may work. Please open an issue with your model and a debug log, working or not.

## Installation

### HACS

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
address: "F0:A8:70:8D:72:42"
weight: 72.4            # kg
timestamp: "2026-12-13T19:57:25+00:00"
latest: true            # newest weighing of this sync
raw: "9f283200fe..."    # raw frame, for debugging
```

Use it to split weighings between people, for example by weight range:

```yaml
triggers:
  - trigger: event
    event_type: terraillon_ble_measurement
    event_data:
      latest: true
conditions:
  - condition: template
    value_template: "{{ 60 <= trigger.event.data.weight <= 80 }}"
actions:
  - action: input_number.set_value
    target:
      entity_id: input_number.weight_alice
    data:
      value: "{{ trigger.event.data.weight }}"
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

## Credits

Protocol knowledge from [openScale](https://github.com/oliexdev/openScale) (Trisa Body Analyze and Terraillon Smart Connect handlers). Not affiliated with Terraillon or Transtek.

## License

MIT
