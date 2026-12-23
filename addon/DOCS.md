# MFD Home

This add-on serves status pages for your house to displays around it, such as tablets, mirrors and e-paper panels.
The pages come from a config that you write, which the add-on pulls from a git repository.

## Install

1. In Home Assistant, go to **Settings → Apps → App store**. In older versions, this is **Settings → Add-ons → Add-on store**.
2. Open the **⋮** menu, choose **Repositories**, and add `https://github.com/mattkab2/MfdHome`.
3. Find **MFD Home** in the store and install it. The image is built on your device, which takes a few minutes on a Raspberry Pi 5.
4. Give it your house config, as described below, and start it.

The add-on connects to Home Assistant by itself, and needs no access token.

## Your house config

The config is a set of YAML files in a git repository of your own.
If you don't have one yet, [Starting a house config](https://github.com/mattkab2/MfdHome/blob/main/docs/new-house.md) explains how to make it.

For a private repository, the add-on needs a read-only **deploy key**:

1. On any computer, make a key pair with no passphrase:

   ```bash
   ssh-keygen -t ed25519 -N "" -C mfdhome -f mfdhome_deploy_key
   ```

2. On GitHub, open the repository's **Settings → Deploy keys → Add deploy key**. Paste the contents of `mfdhome_deploy_key.pub`, and leave **Allow write access** unticked.
3. In the add-on's **Configuration** tab, paste the private key from `mfdhome_deploy_key` into **Deploy key**, with one entry per line of the file. In YAML mode, the options look like this:

   ```yaml
   config_repo: git@github.com:you/your-house-config.git
   config_branch: main
   config_path: config
   deploy_key:
     - "-----BEGIN OPENSSH PRIVATE KEY-----"
     - "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW"
     - "..."
     - "-----END OPENSSH PRIVATE KEY-----"
   ```

4. Delete both key files from the computer.

## Options

| Option | Meaning |
|---|---|
| `config_repo` | The repository's git URL. If it is empty, the add-on reads the files that you copy to its own config folder, `/addon_configs/<id>_mfdhome/`. |
| `config_branch` | The branch to serve; default `main`. Some versions of git name the first branch `master`. |
| `config_path` | The folder that holds the config in the repository; default `config`. Leave it empty if the files are at the top. |
| `deploy_key` | The private key, for a private repository |
| `display_token` | Optional. If it is set, every display URL needs `?token=<value>`. |
| `config_poll` | How often to pull the repository; default `5m`. With `0`, it is only pulled at start. |

## Changing the config

Check the config on your computer with `mfdhome check`, and then push it.
The add-on reloads it after the next pull, while displays keep their page and alerts keep their state.

If something goes wrong, the add-on keeps running:

| Problem | What happens |
|---|---|
| The new config doesn't load | The errors are logged, and the previous config stays in service |
| The config doesn't load when the add-on starts | Every display shows a CONFIG ERROR page with the problems, until a config loads |
| The repository can't be reached | The current copy stays in service, and the add-on tries again at the next pull |

Each pull discards any edits made to the copy on the device.

## Displays

Each display in `displays.yaml` has its own address, `http://homeassistant.local:8099/display/<id>`, which you open in its kiosk browser.
`http://homeassistant.local:8099/` lists them all.
If a device can't resolve `homeassistant.local`, use Home Assistant's IP address.

E-paper panels fetch an image instead.
[E-paper panels](https://github.com/mattkab2/MfdHome/blob/main/docs/e-paper.md) describes how, with a complete ESPHome example.

Displays connect to the port directly and not through Home Assistant's sidebar, because kiosks and panels can't log in to Home Assistant.
Keep the port on your local network, and set a `display_token` if other people use your Wi-Fi.
You can change the port in the **Network** section.

## Notifications

The add-on fires an `mfdhome_alert` event in Home Assistant whenever an alert is raised, escalated, cleared or acknowledged.
An automation can send these to a phone.
[`examples/ha/notify.yaml`](https://github.com/mattkab2/MfdHome/blob/main/examples/ha/notify.yaml) is a starting point, and [Alert events](https://github.com/mattkab2/MfdHome/blob/main/docs/running.md#alert-events) lists the fields.

## Backups

Home Assistant's backups include the alert history and which alerts are acknowledged.
