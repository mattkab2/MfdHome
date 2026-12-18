# Upgrading a house config

What to change in a house config for each release that breaks the format.
An old config fails to load with an error naming the new form, and the
server keeps serving the last config that loaded, so push the changed
config before updating the add-on (`docs/releasing.md`).

## 0.16

### Named conditions are bare names

Wherever conditions go (`when`, `any`, `all`, `clear`, `flow`, levels,
links, defs), a condition from defs is its name:

```yaml
# before
when: [{use: grid_lost}, {entity: sensor.soc, lt: 70}]
flow: {when: [{use: main_running}]}
# after
when: [grid_lost, {entity: sensor.soc, lt: 70}]
flow: {when: [main_running]}
```

### Status levels replace `rules`

```yaml
# before
status:
  rules:
    - {level: caution, when: [{use: grid_lost}]}
    - level: warning
      any: [{channel: state, eq: tripped}, {channel: state, eq: off}]
# after
status:
  caution: [grid_lost]
  warning: {any: [{channel: state, eq: tripped}, {channel: state, eq: off}]}
```

Two rules at the same level become one `{any: [...]}`, each old `when`
list an `all:` item in it. A `level: normal` rule never changed anything:
drop it.
