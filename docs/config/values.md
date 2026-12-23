# Values and conditions

Pages, alerts and defs read values from Home Assistant in the same way, and test them with the same conditions.

## Bindings

`bind` connects an element's channels to entities.
An entity id by itself reads the entity's state, and the long form adds options:

```yaml
bind:
  level: sensor.battery_soc
  power: {entity: sensor.battery_kw, scale: 1000, unit: W}
  temperature: {entity: water_heater.tank, attribute: current_temperature}
```

| Key | Meaning |
|---|---|
| `entity` | The entity to read |
| `attribute` | Read this attribute instead of the state |
| `scale` | Multiply a numeric value; `-1` flips its sign |
| `unit` | Replace the entity's unit, after scaling |
| `stat`, `window` | Read a [statistic](#statistics) instead of the state |

Status, flow and readouts all use the scaled value.
States that aren't numbers pass through `scale` unchanged.

### Binding to another element

A channel can read another element's channel, written `element.channel`.
This is most useful for the total of a group, for example `rate: array.power`.
The other element must be a top-level symbol or group on the same page, and its channel can't itself be bound to an element.

### Binding to a condition

A channel can also be bound to a condition, given as `when` or `any`.
It then reads `on` while the condition holds and `off` otherwise.
This suits equipment that has no sensor, such as a furnace blower that follows the thermostat after a delay:

```yaml
bind:
  action: {entity: climate.main, attribute: hvac_action}
  blower: {when: [heat_blower]}      # a condition named in defs.yaml
```

Such a condition can only read entities, not channels.
The channel has no data when every value the condition reads is missing.

## Statistics

A binding or a condition can read a value from Home Assistant's long-term statistics, such as the gas used today:

```yaml
bind:
  value: {entity: sensor.gas_meter_reading, stat: change, window: today}
```

- `stat` is `change` (the amount a total grew by), `mean`, `min` or `max`.
- `window` is `today`, `week` or `month` in Home Assistant's time zone, or a rolling duration such as `24h`.

The server fetches statistics when it starts, every 5 minutes, and within 30 s of a config reload.
A value has no data until it is first fetched.
Home Assistant only keeps statistics for an entity with a `state_class`, and `check` warns about any other.
`stat` can't be combined with `attribute`.

`mfdhome dump-states --config DIR` saves the statistics that a config uses, so that `render` and `check` can work offline.

## Conditions

A condition reads one value and tests it with one predicate:

```yaml
- {entity: sensor.battery_soc, lt: 25}
- {entity: climate.main, attribute: hvac_action, in: [heating, fan]}
- {channel: state, eq: tripped}
```

The value comes from an `entity`, with an optional `attribute` or `stat` and `window`, or from a `channel` of the element that holds the condition.
Alerts have no channels, so their conditions always use `entity`.
Conditions don't take `scale` on the value itself.

| Predicate | Holds when the value |
|---|---|
| `eq`, `ne` | equals, or doesn't equal, the operand; compared as numbers if both are, otherwise as text, ignoring case |
| `in`, `not_in` | is, or isn't, in the list |
| `lt`, `le`, `gt`, `ge` | is a number below, at most, above, or at least the operand |
| `between` | is a number in `[low, high]`, limits included |
| `unavailable: true` | has no data; `false` tests that it has |
| `older_than` | is a timestamp with a time zone, older than the duration |

**Missing data:** every predicate except `unavailable` is false when a value it needs is missing.
A condition therefore never holds because of a dead sensor, unless it asks about availability.

`older_than` suits a last-contact or last-backup time.
For an entity that merely stops reporting, use [`stale_after`](defs.md#stale-data).

### Comparing two values

`lt`, `le`, `gt` and `ge` can compare against another value in place of a number.
The other value is multiplied by `scale` and then has `offset` added, and both are optional:

```yaml
# A room more than 3 degrees below its setpoint
- entity: sensor.bedroom_temperature
  lt: {entity: climate.upstairs, attribute: temperature, offset: -3}
# A port above 80% of its link speed
- {entity: sensor.port_8_rx, gt: {entity: sensor.port_8_link_speed, scale: 0.8}}
```

Both sides must be in the same unit, because units aren't converted here.
On an element, the other value can also be a `channel`.
It can't be a statistic.

### Combining conditions

Two keys combine conditions:

- `when` is a list in which every item must hold.
- `any` is a list in which at least one item must hold. An item can be a group, `{all: [...]}`, whose own items must all hold.

```yaml
any:
  - {entity: binary_sensor.grid_connected, eq: off}
  - all:
      - {entity: sensor.grid_voltage, lt: 210}
      - {entity: sensor.grid_power, gt: 0}
```

`all` is only allowed directly inside `any`.
For anything deeper, name the inner condition and use the name.

### Named conditions

A condition defined in [`defs.yaml`](defs.md#conditions) is used by writing its name as an item:

```yaml
when: [grid_lost, {entity: sensor.battery_soc, lt: 70}]
```

A name can stand wherever a condition can, including inside `all` and inside other named conditions.
