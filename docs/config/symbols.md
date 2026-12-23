# Symbols

This page lists every built-in symbol type.
[Pages](pages.md#symbols) describes the keys that all symbols share, and [Glyphs](defs.md#glyphs) describes how to define your own.

In the tables below:

- **Size** is width x height in canvas units, when horizontal and with default params. `at` is the symbol's center.
- **Channels** marks required channels in bold. The first is the primary channel, which decides whether the symbol has data.
  All channels are numeric except `state`, `action`, `heating` and `blower`.
- **Ports** are listed in addition to the edges and corners that every symbol has.

Params go under `params`.
Many of them are lists of the states that mean something, such as `closed: [on, closed]`.
A list given in the config replaces the default, and case is ignored.

## Orientation and mirroring

Symbols with a flow through them, such as a breaker, meter or valve, run from left to right.
`orientation: vertical` turns them to run from top to bottom.

`params: {mirror: true}` reverses a symbol whose sides differ.
A symbol with a flow through it then runs right to left, or bottom to top when vertical.
The `water_heater`, `tank`, `router`, `outlet`, `furnace`, `air_handler`, `condenser` and `humidifier` swap left and right.
Text inside the symbol stays upright.
Symbols whose sides match, such as `battery` and `load_panel`, don't accept `mirror`.

## Electrical

| Type | Size | Channels | Ports |
|---|---|---|---|
| `battery` | 60 x 108 | **`level`**, `power` | |
| `breaker` | 40 x 40 | **`state`** | `in`, `out` |
| `smart_breaker` | 40 x 40 | **`state`**, `power` | `in`, `out` |
| `transfer_switch` | 56 x 40 | **`state`** | `grid`, `load` |
| `load_panel` | 60 x 80 | `power` | `l1` to `l4`, `r1` to `r4` |
| `solar_panel` | 40 x 60 | **`power`** | |
| `combiner` | 60 x 80 | `power` | `in1` to `in4`, `out` |
| `electric_meter` | 40 x 40 | `power`, `energy` | `in`, `out` |
| `generator` | 40 x 40 | `state`, `power`, `fuel` | `out` |
| `ev_charger` | 40 x 56 | `state`, `power` | `in` (top) |
| `appliance` | 48 x 40 | `state`, `power` | |

- **`battery`**: `level` is a percentage and sets the fill.
- **`breaker`**, **`smart_breaker`**: `closed` lists the closed states (default `[on, closed]`).
  A smart breaker is a remotely switched one, drawn with an actuator box. Displays show its state but never switch it.
- **`transfer_switch`**: a switch that isolates the house from the grid, as in whole-home battery backup.
  `connected` lists the states that mean connected to the grid (default `[on, connected, grid, closed]`).
- **`load_panel`**: each breaker it draws has a port, numbered from the top down the left and right sides.
- **`combiner`**: joins several circuits, such as microinverter strings, onto one output.
  `inputs` is the number of circuits, from 1 to 4 (default 2).
  When vertical, the inputs are along the top, with `in1` on the right.
- **`electric_meter`**: `label` is up to 5 characters drawn inside (default `kWh`).
  Negative power means export.
- **`generator`**: `running` lists the running states (default `[on, running, exercising]`).
- **`ev_charger`**: the cable is drawn in the `plugged` states, and the plug fills in the `charging` states (default `[charging]`).
  The default for `plugged` covers the common integrations and OCPP: `[on, connected, plugged, plugged_in, preparing, suspended_ev, suspendedev, suspended_evse, suspendedevse, finishing, charging]`.
- **`appliance`**: `code` is up to 3 characters, such as `DRY`, and the box fills in the `running` states (default `[on, running]`).
  An appliance on a smart plug has no state of its own, so bind `state` to its power sensor and give a `threshold` instead of `running`:

  ```yaml
  - id: dryer
    type: appliance
    at: [260, 420]
    params: {code: DRY, threshold: 10}       # running above 10 W
    bind: {state: sensor.dryer_power, power: sensor.dryer_power}
    readouts: [power]
  ```

## Water and gas

| Type | Size | Channels | Ports |
|---|---|---|---|
| `water_meter` | 40 x 40 | `flow`, `total` | `in`, `out` |
| `gas_meter` | 40 x 40 | `flow`, `total` | `in`, `out` |
| `ball_valve` | 40 x 24 | **`state`**, `position` | `in`, `out` |
| `globe_valve` | 40 x 24 | **`state`**, `position` | `in`, `out` |
| `check_valve` | 32 x 24 | `state` | `in`, `out` |
| `backflow_preventer` | 64 x 28 | `state` | `in`, `out` |
| `prv` | 40 x 38 | `pressure` | `in`, `out` |
| `tank` | 40 x 56 | `state` | set by `connections` |
| `pump` | 32 x 32 | `state`, `power` | `in`, `out` |
| `water_heater` | 44 x 80 | `temperature`, `heating` | `cold`, `hot`, `gas` |
| `outlet` | 56 x 28 | `state` | `in`, or `cold` and `hot` |

- **`water_meter`**, **`gas_meter`**: `label` is up to 5 characters drawn inside (default `GAL` and `CCF`).
- **`ball_valve`**, **`globe_valve`**: the valve is outlined when open and filled when closed, and half filled while moving.
  `open` lists the open states (default `[open, on]`) and `moving` the moving ones (default `[opening, closing]`).
  Any other state counts as closed. `actuated: true` marks a motorized valve, and makes the symbol 16 units taller at the top.
- **`check_valve`**, **`backflow_preventer`**, **`prv`**: these work by themselves, so they need no binding.
  A `prv` is a pressure reducing valve, and `pressure` is the pressure after it.
- **`tank`**: a softener, filter or expansion tank. `tag` is up to 4 characters drawn inside, such as `SOFT`.
  `connections` sets the ports:

  | `connections` | Ports | For |
  |---|---|---|
  | `top` (default) | `in` and `out` on top | A softener |
  | `sides` | `in` on the left, `out` on the right | An inline filter |
  | `bottom` | `port` underneath | An expansion tank |

- **`pump`**: fills in the `running` states (default `[on, running]`).
- **`water_heater`**: the burner flame fills while the `heating` channel is in one of the `heating` states (default `[on, heating]`).
  Home Assistant reports the temperature as an attribute, so bind `temperature: {entity: water_heater.tank, attribute: current_temperature}`.
- **`outlet`**: a point of use, such as a sink or a hose tap, or the place where a line leaves the page.
  `label` is up to 5 characters (default `OUT`), and `outdoor: true` draws the wall that the pipe passes through.
  `inlets: 2` replaces `in` with `cold` and `hot`. An outlet is always horizontal and fed from the left, or from the right with `mirror`.

## HVAC

| Type | Size | Channels | Ports |
|---|---|---|---|
| `furnace` | 64 x 84 | `action`, `blower` | `supply` (top), `return` (left), `gas` (right), `refrigerant` (right) |
| `air_handler` | 64 x 72 | `action`, `blower` | `supply` (top), `return` (left), `refrigerant` (right) |
| `condenser` | 64 x 64 | `action`, `power` | `refrigerant` (left) |
| `humidifier` | 40 x 40 | `action`, `humidity`, `setpoint`, `panel` | `in`, `out`, `water` (bottom) |
| `damper` | 36 x 24 | **`state`**, `position` | `in`, `out` |
| `thermostat` | 128 x 60 | **`temperature`**, `setpoint`, `action` | |

- **`furnace`**, **`air_handler`**: a cabinet with a fan. A furnace adds a gas burner, and an air handler adds a cooling coil.
  `coil: true` gives a furnace a coil as well, which makes it 24 units taller and adds the `refrigerant` port.
  Bind `action` to the thermostat's `hvac_action` attribute. These params list the actions that run each part:

  | Param | Fills | Default |
  |---|---|---|
  | `heating` | The burner | `[heating, on]` |
  | `cooling` | The coil | `[cooling]` |
  | `blowing` | The fan | `[heating, cooling, fan, on]` |

  A blower often starts and stops later than the burner. To show this, bind `blower` to a sensor or a [held condition](defs.md#held-conditions).
  The fan then follows `blower` instead of `action`, and runs in the `blower_on` states (default `[on, true, running]`).
  It isn't shown running while `blower` has no data.
- **`condenser`**: the outdoor unit. Its fan fills in the `running` actions (default `[cooling, on]`).
- **`humidifier`**: the drop fills in the `humidifying` actions (default `[humidifying, on]`).
  `panel` is the remaining life of the water panel, as a percentage.
- **`damper`**: takes the same params as a valve. The blade lies along the duct when open and across it when closed.
- **`thermostat`**: shows the temperature, the setpoint and the action in words.
  `format` applies to both temperatures (default `"{:.0f}°"`).

  ```yaml
  - id: upstairs
    type: thermostat
    at: [690, 440]
    bind:
      temperature: {entity: climate.upstairs, attribute: current_temperature}
      setpoint: {entity: climate.upstairs, attribute: temperature}
      action: {entity: climate.upstairs, attribute: hvac_action}
  ```

Room temperatures read well as a group of gauges, one group per floor, with the room in the format (`"BD1 {:.0f}°"`).
Ducts are lines tagged `SA` for supply and `RA` for return.

## Sensors

| Type | Size | Channels | Ports |
|---|---|---|---|
| `sensor` | 28 x 28 | `state` | |
| `gauge` | 64 x 24 | **`value`** | |
| `radon` | 120 x 32 | **`value`** | |

- **`sensor`**: an on/off detector for leaks, smoke, gas or motion.
  `code` is up to 3 characters drawn inside, such as `W` or `CO`, and the symbol fills in the `active` states (default `[on]`).
- **`gauge`**: a reading in a small box. `format` works as in a [readout](pages.md#names-and-readouts) (default `auto`).
- **`radon`**: a gauge with the radiation trefoil, whose `format` defaults to `"{:.1f} pCi/L"`.
  Home Assistant reports radon in Bq/m³, so convert it when binding.

Filling a sensor doesn't change its color, so give it a `status` as well:

```yaml
- {id: leak_basement, type: sensor, at: [640, 520], params: {code: W},
   bind: {state: binary_sensor.leak_basement}, status: {map: {on: warning}}}
- {id: radon, type: radon, at: [420, 250],
   bind: {value: {entity: sensor.radon_1day_average, scale: 0.027027}},
   status: {thresholds: {caution_high: 4}}}      # the EPA action level
```

## Network

| Type | Size | Channels | Ports |
|---|---|---|---|
| `router` | 60 x 40 | `state`, `cpu`, `memory`, `temperature` | set by `lan` and `wan` |
| `network_switch` | 84 x 28 | `state`, `cpu`, `memory`, `temperature` | |
| `access_point` | 44 x 32 | `state`, `cpu`, `memory`, `temperature`, `clients` | |
| `host` | 48 x 44 | `state`, `cpu`, `memory`, `temperature` | |
| `radio` | 32 x 46 | `state`, `rssi`, `snr`, `noise_floor`, `hops`, `battery` | |

These symbols look the same in every state, so use `status` to show a fault.
Devices of one make share the same states, which makes a [named map](defs.md#thresholds-and-maps) convenient.

- **`router`**: `lan: [1, 2, 3]` draws those LAN ports down the right edge, as ports `lan1`, `lan2` and `lan3`.
  `wan: 5` draws the WAN port on the left edge, as port `wan`. The router grows to fit, and accepts up to 12 LAN ports.
- **`host`**: a server, such as the one that runs Home Assistant.
- **`radio`**: a LoRa node. `hops` is the number of repeaters its messages pass through, and is 0 when it is heard directly.

## Floorplan and security

| Type | Size | Channels | Ports |
|---|---|---|---|
| `opening` | 36 x 41 | `state` | |
| `stairs` | 100 x 30 | none | |
| `alarm_panel` | 200 x 36 | **`state`** | |

- **`opening`**: a door or window on a contact sensor, which cuts the wall beneath it.
  Its size includes the swing of the door, while `at` is the middle of the opening on the wall.

  | Param | Meaning |
  |---|---|
  | `kind` | `door` (default), `window` or `overhead` (a garage door) |
  | `length` | Along the wall, from 8 to 400 (default 36) |
  | `swing` | The side it opens toward: `up` (default) or `down`, or `left` or `right` in a vertical wall |
  | `hinge` | The hinged end: `start` (default, the left or top) or `end` |
  | `angle` | Degrees clockwise from pointing right, from -180 to 180, for a diagonal wall; replaces `orientation` |
  | `open` | The open states; default `[on, open]` |

- **`stairs`**: a flight with an arrow pointing up it. `length` (default 100) runs along the flight and `width` (default 30) across it.
  `treads` is from 2 to 40, and defaults to one per 10 units. `up: start` points the arrow to the left or top end instead of the other.
- **`alarm_panel`**: the panel's state in words. Displays never arm, disarm or silence anything.
