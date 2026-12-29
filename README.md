# LG Signage Display for Home Assistant

Home Assistant integration for LG commercial and digital signage displays. It uses
LG's RS-232C command set over the network (TCP port 9761), so it works locally with
no cloud and no pairing.

> **Tested with:** LG 43SM5KE-BJ (firmware 03.01.70). Other LG signage models use
> the same command set and should work, but are untested.

## Features

- **Media player**: power on/off, input selection, volume and mute.
- **Picture**: backlight, brightness, contrast, color, sharpness, picture mode,
  aspect ratio, energy saving.
- **Screen off**: blank the panel while the display stays on and reachable.
- **Remote**: send remote-control key presses (menu, arrows, OK, back, ...).
- **Other**: sound mode, remote/key lock, on-screen display, Wake on LAN,
  internal temperature.
- **Set channel action** for displays with a built-in TV tuner.
- **Raw command action** for anything else in LG's control manual.

The display reports which commands and values it supports, and the integration
only creates entities and options for those.

## Requirements

- Network control enabled. On most models this is on by default; if the
  integration cannot connect, look for **LAN** / **Network control** / **IP
  control** in the display's menu.
- **Wake on LAN** enabled if you want to switch the display on from Home
  Assistant (see below). The integration has a switch for it.

## Installation

### Home Assistant Marketplace

[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=CountParadox&repository=ha-lg-signage&category=integration)

1. Press the button above. If the Marketplace doesn't know this repository yet, it
   offers to add it as a custom repository first.
2. Install **LG Signage Display** and restart Home Assistant.

The Marketplace needs Home Assistant 2026.11 or later. On earlier versions, add
`https://github.com/CountParadox/ha-lg-signage` with type **Integration** under
**Custom repositories** in HACS.

### Manual

Copy `custom_components/lg_signage` into your Home Assistant
`config/custom_components` folder and restart.

## Setup

**Settings → Devices & services → Add integration → LG Signage Display**, then
enter the display's IP address. The display must be switched on while you add
it, so the integration can read its model, MAC address and capabilities.

| Field | Default | Notes |
| --- | --- | --- |
| Host | | IP address of the display |
| Port | 9761 | |
| Set ID | 1 | The Set ID from the display's menu. 0 addresses every display. |

Options (the **Configure** button): polling interval and the Wake-on-LAN
broadcast address.

## Power on and off

These displays leave the network when they are switched off. That has two
consequences:

- **Off is detected by the display no longer answering.** A display that is
  unplugged or unreachable also shows as off.
- **Switching on uses Wake-on-LAN.** Home Assistant must be on the same network
  segment as the display, and Wake on LAN must be enabled on the display. After
  the wake packet the display takes roughly 10 to 30 seconds to come back.

If Home Assistant is on a different subnet, set the Wake-on-LAN broadcast
address in the options to the display subnet's broadcast address (for example
`192.168.1.255`) and make sure your router forwards directed broadcasts.

To blank the screen but keep the display reachable, use the **Screen off**
switch instead of turning the display off.

## Entities

| Type | Entities |
| --- | --- |
| Media player | The display: power, input, volume, mute |
| Number | Backlight, Brightness, Contrast, Color, Sharpness |
| Select | Picture mode, Energy saving, Sound mode, Aspect ratio |
| Switch | Screen off, Remote and key lock, On-screen display, Wake on LAN |
| Sensor | Temperature |
| Remote | Remote key presses |

Everything except the media player and remote is unavailable while the display
is off.

Inputs that exist in a normal and a "PC" variant on the display (for example
HDMI 1) are shown once.

## Remote keys

```yaml
action: remote.send_command
target:
  entity_id: remote.lobby_screen_remote
data:
  command:
    - menu
    - down
    - ok
```

Key names: `power`, `input`, `menu`, `settings`, `home`, `ok`, `up`, `down`,
`left`, `right`, `back`, `exit`, `volume_up`, `volume_down`, `mute`, `info`,
`play`, `pause`, `stop`, `rewind`, `fast_forward`, `red`, `green`, `yellow`,
`blue` and `0`-`9`. A two-digit hex IR key code (for example `5B`) also works.

## TV channels

`lg_signage.set_channel` tunes a display that has its own TV tuner:

```yaml
action: lg_signage.set_channel
target:
  entity_id: media_player.lobby_screen
data:
  channel: 7
```

`tuner` is optional and defaults to `digital_antenna` (free-to-air TV). The others
are `digital_antenna_radio`, `digital_cable`, `digital_satellite`, `analog_antenna`
and `analog_cable`.

> This follows LG's published format for Europe, the Middle East and Asia, and has
> only been tested against a simulated display. LG's American and Korean models use
> a different format, which is not supported. Displays without a tuner should refuse
> the command, which shows as an error.

## Raw commands

`lg_signage.send_command` sends any command from LG's control manual and
returns the reply data. `ff` as data reads the current value.

```yaml
action: lg_signage.send_command
target:
  entity_id: media_player.lobby_screen
data:
  command: dn
  data: ff
response_variable: answer
```

## Protocol notes

- Request: `<cmd> <set id> <data>` followed by a carriage return, for example
  `kf 01 0d`. Reply: `f 01 OK0dx`, or `NG` when the command is refused.
- `ma 01 00 07 10` tunes channel 7: channel high byte, channel low byte, then the
  tuner (`10` is a digital antenna).
- `sk` returns the display's capability list, which this integration reads when
  the display is added.

## Development

```bash
pip install pytest-homeassistant
```

```bash
pytest -p pytest_homeassistant tests
```

The protocol client lives in `custom_components/lg_signage/api.py` and has no
Home Assistant dependency. The Home Assistant test harness does not support
Windows.

## Trademark

LG and the LG logo are trademarks of LG Electronics. The logo is used only to
identify the displays this integration controls; this project is not affiliated
with or endorsed by LG.

## More integrations

All of my Home Assistant integrations: <https://countparadox.github.io/ha-integrations/>
