# Scenarios and demos

mfdhome can run without Home Assistant, from a file of saved states or from a scripted scenario.
This lets you build pages anywhere, test alerts, and show the displays to other people.

## Developing without Home Assistant

A states file holds one fixed moment:

```bash
mfdhome serve config --states fixtures/house.json
```

A scenario changes the states over time, so that you can watch an alert being raised, latched and acknowledged:

```bash
mfdhome serve examples/config --scenario examples/scenarios/grid_outage.yaml
```

The scenarios in `examples/scenarios/` all run on the example house:

| Scenario | Shows |
|---|---|
| `grid_outage.yaml` | The house running on its battery, and a brief loss of Home Assistant |
| `water_leak.yaml` | A leak that the smart shutoff closes off |
| `break_in.yaml` | Arming, an entry and the alarm |
| `network_outage.yaml` | One alert for a failed switch, and none for the access point behind it |
| `spiky_loads.yaml` | Averaged values on e-paper beside live ones on a tablet |

Steps play in real time, or faster with `--speed 10`.
The board and history are kept in memory only, unless you give `--board` or `--history`.

## Writing a scenario

A scenario is a file of starting states and a list of timed steps:

```yaml
states: house_normal.json            # relative to this file
loop: 4m                             # optional: start over after this long
steps:
  - at: 20s
    set:
      binary_sensor.grid_connected: off
      sensor.grid_power: {state: "0", attributes: {unit_of_measurement: W}}
  - {at: 90s, ack: banner, by: tablet}
  - {at: 2m, connected: false}
  - {at: 130s, connected: true}
  - {at: 3m, remove: [sensor.grid_power]}
```

Each step has a time, `at`, and any of these keys:

| Key | Effect |
|---|---|
| `set` | Changes entities. A plain state keeps the entity's attributes, while `{state, attributes}` replaces them. |
| `remove` | Makes entities disappear |
| `connected` | `false` disconnects Home Assistant, and `true` connects it again |
| `ack` | Acknowledges `banner` (the alert that the banner names), `all`, or a list of alert ids |
| `by` | Who acknowledges; default `scenario` |
| `caption` | A line of text shown on top of every display, until the next caption; `""` clears it |
| `advance` | Moves the clock on, so that hold times and escalation pass at once |

The clock starts at the time of the newest report in the starting states.
Those states never go stale while the scenario runs, so to show a sensor going quiet, set it to `unavailable`.

## Testing alerts

`simulate` plays a scenario once through the same alert logic as the server, without waiting for real time:

```bash
mfdhome simulate examples/config examples/scenarios/grid_outage.yaml
```

It prints one line per change:

```
   0:00:20  RAISED    WARNING  grid_lost: GRID POWER LOST
   0:00:20  BANNER    grid_lost
   0:01:30  RAISED    CAUTION  battery: BATTERY LOW
   0:02:00  CONNECTION LOST
```

A scenario becomes a test when you add `expect`.
`simulate` prints each expectation that isn't met and then exits with an error:

```yaml
expect:
  - {at: 30s, lit: [grid_lost], banner: grid_lost}
  - {at: 3m, includes: [battery]}
```

| Key | Expects |
|---|---|
| `lit` | Exactly these alerts to be active, or cleared but not acknowledged; `[]` for none |
| `includes` | At least these to be lit |
| `banner` | This alert to be named in the banner; `null` for no banner |

Expectations are checked after the steps of the same moment.
An alert that is already lit in the starting states counts as well, so use `includes` with a dump of a real house.

The simulation ends after the last step or expectation, once the holds and escalations that began during the scenario have finished.
`--until 2h` ends it at a set time, and `--start TIME` sets the clock.

## Recording

`record` plays a scenario in the same way, and draws a frame for each display whenever its content changes:

```bash
mfdhome record examples/config examples/demo/demo.yaml --action grid_story
```

Each display gets numbered PNG files and an animated GIF, in the folder `record-<scenario>`.
`-o` names another folder, and `--display ID` limits the recording to one display and can be repeated.
Each frame of the GIF is shown for 2.5 to 5 s, depending on how much time it covers.
Flashing and pulsing alerts are drawn steady.

## Demos

`mfdhome serve --demo` serves the example house, and needs a clone of the repository or the standalone image.
Open `http://localhost:8099/demo` to see every display beside a column of buttons.
Three of the buttons tell a story with captions, three cause a single event, and RESET returns the house to normal.

### Buttons of your own

The buttons are the `actions` of a scenario, and any scenario that has them gets a `/demo` page.
The steps of an action are timed from the press:

```yaml
states: house_normal.json
actions:
  door_open:
    label: DOOR LEFT OPEN            # default: the name in capitals
    steps:
      - {at: 0s, set: {binary_sensor.front_door: on}}
      - {at: 2s, advance: 10m}
```

A scenario with `actions` can't also `loop`.
`simulate` and `record` leave them out, unless `--action NAME` asks for one.

### The real house

`--freeze` starts a scenario from Home Assistant's states at this moment, in place of its `states` file:

```bash
mfdhome serve config --scenario demo.yaml --freeze
```

Alerts that are active at home start out unacknowledged.
Begin the scenario with `{at: 0s, ack: all}` for a quiet start.
Over a VPN, set `HA_URL` to Home Assistant's address, because `homeassistant.local` doesn't resolve there.

### Taking an e-paper panel along

A panel fetches its image from the `server` that its firmware names, over the Wi-Fi network it knows.
To use one away from home:

1. Give the panel a network. Either run a hotspot on the laptop with the name and password of the home Wi-Fi, or flash the panel with the venue's Wi-Fi.
2. Flash the panel with `server` set to the laptop's address on that network, for example `esphome -s server http://10.42.0.1:8099 run ...`. That address is the default for a NetworkManager hotspot.
3. Allow port 8099 through the laptop's firewall.
4. Start one of these on the laptop:

   | Command | Shows |
   |---|---|
   | `mfdhome serve --demo` | The example house |
   | `mfdhome serve CONFIG --scenario FILE --freeze` | Your house as it is now, with the scenario's buttons |
   | `mfdhome relay <address>` | Your house, live over a VPN, where `<address>` is the server at home |

5. Flash the panel back afterwards.

With `relay`, the panel's keys and touches act on the real house, including acknowledgements.
