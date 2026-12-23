# Alerts

`alerts.yaml` lists the house's systems and the alerts that belong to them:

```yaml
systems: [GRID, BATT]

alerts:
  - id: grid_lost
    severity: warning
    system: GRID
    message: GRID POWER LOST
    short: LOST
    for: 30s
    when: [grid_lost]
```

A system groups alerts under one plate, which reads the system's id.
The order of `systems` and `alerts` sets the order on the alert panel.
Keep a system to about seven alerts, so that it fits in one column.

| Key | Meaning |
|---|---|
| `severity` | `advisory`, `caution` or `warning`; see [Choosing a severity](#choosing-a-severity) |
| `system` | One of `systems` |
| `message` | The text in the banner and the log |
| `short` | The text on the [tile](#tile-labels); default `message` |
| `when`, `any` | The [condition](values.md#conditions), which can only read entities |
| `for`, `clear` | [Hold time and clearing](#hold-time-and-clearing) |
| `levels`, `escalate` | [Severity that changes](#severity-that-changes) |
| `each` | [One alert for each of several sensors](#alerts-with-instances) |
| `requires` | [Links](#links) the alert depends on |
| `life_safety` | `true` names this alert before others of its severity. Use it for smoke, gas, CO and a triggered alarm. |

## What an alert does

An alert is raised while its condition holds.
What happens next depends on its severity:

- An **advisory** clears by itself when the condition stops.
- A **caution** or **warning** latches. It stays lit until someone acknowledges it, even if the condition has already stopped.

One acknowledgement counts for the whole house.
Until then, a banner along the bottom of every page names the most urgent alert.
Once everything is acknowledged, the banner turns quiet, and names the most urgent caution or warning that is still active and not covered by the page's own band or alert panel.
Alerts never change the page that a display shows.

All alerts are frozen while Home Assistant is disconnected, so a network fault neither raises nor clears anything.

Alert conditions are always judged on live readings, even when a display shows averages.

## Tile labels

A tile has room for two lines of 7 characters.
A longer label wraps at a space, so `GRID DIS` reads `GRID` over `DIS`.
A label that still doesn't fit is a load error, which abbreviations such as `HI` and `LO` usually solve.
The plate already names the system, so the label needn't repeat it.

## Hold time and clearing

`for` stops a reading that hovers at its limit from raising an alert repeatedly.
The condition must hold for that long before the alert is raised, and must stop for that long before it clears.
A brief interruption starts the wait again.
Conditions are checked on every change and at least every 30 seconds, so a hold can last up to 30 seconds longer than written.

`clear` gives the alert a different condition for clearing.
It is a list that must all hold:

```yaml
- id: too_hot
  severity: caution
  system: HVAC
  message: ATTIC HOT
  when: [{entity: sensor.attic_temperature, gt: 120}]
  clear: [{entity: sensor.attic_temperature, lt: 110}]    # stays raised down to 110
```

The alert clears once its own condition has stopped and `clear` holds.

## Severity that changes

`levels` lets one alert follow one thing as it gets worse.
It replaces `severity` and the condition, and the alert takes the highest level whose condition holds:

```yaml
- id: battery
  system: BATT
  message: BATTERY LOW
  short: LOW
  levels:
    - {severity: caution, when: [{entity: sensor.battery_soc, le: 25}]}
    - {severity: warning, message: BATTERY CRITICAL, short: CRIT,
       when: [{entity: sensor.battery_soc, le: 10}]}
```

Each severity can appear once, with its own `message` and `short` if needed.
Write each level's condition for its own severity, because nothing can check that a warning limit lies beyond the caution one.

`escalate` raises the severity with time instead.
The alert moves one step above its lowest level once it has been active for that long:

```yaml
- id: door_open
  severity: advisory
  escalate: 2h                       # a caution after two hours
  system: SEC
  message: DOOR OPEN
  short: DOOR
  when: [{entity: binary_sensor.front_door, eq: on}]
```

A warning can't escalate, because there is nothing above it.

A caution or warning responds to a change of level as follows:

| While active | The alert |
|---|---|
| Its level rises | Shows the higher severity and needs acknowledging again |
| Its level falls before it is acknowledged | Keeps showing the highest severity it reached |
| Its level falls after it is acknowledged | Follows the level down silently |
| It clears before it is acknowledged | Latches at the highest severity it reached |

While an alert is at advisory it behaves like any other advisory, and needs no acknowledgement.

## Alerts with instances

`each` defines the same alert for several sensors:

```yaml
- id: leak
  severity: warning
  system: LEAK
  message: LEAK DETECTED
  short: LEAK
  each:
    - {entity: binary_sensor.leak_basement, short: BSM, name: BASEMENT}
    - {entity: binary_sensor.leak_kitchen, short: KTCH, name: KITCHEN}
  when: [{eq: on}]                   # tests each instance's entity
```

Every instance is an alert of its own, with the id `<id>.<short>` in lower case, such as `leak.bsm`.
It is raised, acknowledged and logged separately.
The instances share one tile while dark, which reads `LEAK`.
Each lit instance then gets its own tile, reading `LEAK` over `BSM`, and its message ends with its name, as in `LEAK DETECTED: BASEMENT`.
The two parts share a line when every instance's label fits in 7 characters.

| Instance key | Meaning |
|---|---|
| `short` | Required. Ends the tile's label, and forms the id. |
| `name` | Ends the message; default `short` |
| `entity` | Fills in every condition item that names no entity |
| `when`, `any` | A condition for this instance, if the alert has none of its own |
| `severity`, `for` | Replace the alert's |

Instances needn't be entities.
Here each one has its own condition:

```yaml
- id: water_pressure
  severity: caution
  system: WATER
  message: WATER PRESSURE
  short: PRESS
  for: 2m
  each:
    - {short: LO, name: LOW, when: [{entity: sensor.water_pressure, lt: 30}]}
    - {short: HI, name: HIGH, when: [{entity: sensor.water_pressure, gt: 80}], severity: warning}
```

An element's `status` can name the alert (`alerts: [leak]`) for any instance, or a single instance (`alerts: [leak.bsm]`).
To share one list of sensors between two alerts, use a YAML anchor, as `examples/config/alerts.yaml` does.

## Links

When a controller fails, everything behind it goes quiet at once.
A link keeps that from raising an alert for every device.
It is a condition that holds while the controller is up:

```yaml
links:
  unifi: {when: [{entity: sensor.gateway_state, eq: connected}]}

alerts:
  - id: switch_offline
    severity: caution
    system: NET
    message: SWITCH OFFLINE
    short: SWITCH
    requires: [unifi]
    when: [{entity: sensor.switch_state, eq: disconnected}]
```

While the link is down, an alert that requires it is frozen: it is neither raised nor cleared, and its tile keeps its last look.
Add a separate alert for the loss of the controller itself.

## Combining options

| Together | Behavior |
|---|---|
| `for` and `levels` | The hold delays every change of level, up or down |
| `for` and `escalate` | The `escalate` time starts when the alert is raised, and the escalation then waits for another hold. With `for: 30m` and `escalate: 2h`, a caution becomes a warning 3 hours after the condition began. |
| `escalate` and `levels` | The alert escalates one step above its lowest level, unless a higher level already holds |
| `clear` and `levels` | While only `clear` keeps the alert raised, it sits at its lowest level |
| `requires` and `for` | A hold in progress is dropped when the link goes down, and starts again when it returns |
| `levels` and `each` | Each instance's entity fills in the conditions of every level. An instance can't then have its own condition or `severity`. |

## Logged state changes

Some changes aren't alerts but belong beside them in the log, such as arming the alarm.
List those entities under `log`:

```yaml
log:
  - {entity: alarm_control_panel.house, label: ALARM PANEL, system: SEC}
```

Each change becomes a row such as `ALARM PANEL  ARMED AWAY`.
The first state seen after a start or a reconnection is only a baseline, so a restart logs nothing.

## Time of day

Conditions have no clock of their own.
To limit an alert to certain hours, create a Schedule helper in Home Assistant and test it like any entity:

```yaml
when:
  - {entity: cover.garage_door, eq: open}
  - {entity: schedule.night, eq: on}
```

## Choosing a severity

- A **warning** is a hazard to people or property that is happening now.
- A **caution** needs attention soon, or means that something isn't as it should be.
- An **advisory** is information.

Three rules keep the set useful:

- Give every alert on a sensor that can bounce a `for`.
- Raise one alert for one fault. When a switch fails, the devices behind it shouldn't each raise their own, so use a [link](#links) or test the switch in their conditions.
- On security and life-safety systems, treat a sensor that stops reporting as a caution, because a dead detector protects nothing.

These are typical choices:

| System | Warning | Caution | Advisory |
|---|---|---|---|
| LEAK | Sensor wet | Sensor offline | Sensor battery low |
| WATER | | Main shut off unexpectedly; flow with nothing in use (`for: 30m`); pressure out of range (`for: 2m`); water heater cold (`for: 1h`) | Filter service due; irrigation running |
| GAS | Gas or CO detected | Detector offline | |
| HVAC | House near freezing | A zone more than 3° off its setpoint (`for: 30m`); thermostat offline | Filter overdue; humidity out of range |
| SEC | Alarm triggered | Armed with a zone open; zone trouble; panel offline | Zone battery low; door left open (`for: 10m`) |
| FIRE | Smoke detected | Detector offline | Detector battery low |
| NET | Internet down (`for: 2m`); controller unreachable | Switch, access point or radio offline (`for: 5m`) | Slow link; repeater gone quiet |
