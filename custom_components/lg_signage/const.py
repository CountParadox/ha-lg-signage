"""Constants for the LG signage display integration."""

DOMAIN = "lg_signage"
MANUFACTURER = "LG Electronics"

CONF_SET_ID = "set_id"
CONF_CAPABILITIES = "capabilities"
CONF_MODEL = "model"
CONF_SERIAL = "serial"
CONF_FIRMWARE = "firmware"
CONF_BROADCAST_ADDRESS = "broadcast_address"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_IS_TV = "is_tv"
CONF_CHANNELS = "channels"
CONF_SCAN_NOW = "scan_now"
CONF_LAST_CHANNEL = "last_channel"

DEFAULT_SCAN_INTERVAL = 15
DEFAULT_BROADCAST_ADDRESS = "255.255.255.255"
# Highest channel number the channel scan tries.
DEFAULT_LAST_CHANNEL = 999

# How long to keep checking for the display after a wake packet.
WAKE_RETRY_SECONDS = 5
WAKE_TIMEOUT_SECONDS = 75

# After tuning or changing the input, the display reports the old input for a
# moment (up to 0.7 seconds on a UU640C).
INPUT_LAG_SECONDS = 2

SERVICE_SEND_COMMAND = "send_command"
SERVICE_SET_CHANNEL = "set_channel"

# Tuner codes for the channel command.
DEFAULT_TUNER = "digital_antenna"
TUNERS: dict[str, int] = {
    "digital_antenna": 0x10,
    "digital_antenna_radio": 0x20,
    "digital_cable": 0x90,
    "digital_satellite": 0x40,
    "analog_antenna": 0x00,
    "analog_cable": 0x80,
}
MAX_CHANNEL = 9999
MAX_ANALOG_CHANNEL = 199

# Input codes -> name. The PC-labelled variants of an input share its name.
INPUTS: dict[int, str] = {
    0x00: "DTV",
    0x20: "AV",
    0x40: "Component",
    0x60: "RGB",
    0x70: "DVI-D",
    0x80: "DVI-D",
    0x90: "HDMI 1",
    0xA0: "HDMI 1",
    0x91: "HDMI 2",
    0xA1: "HDMI 2",
    0x92: "HDMI 3 / OPS / DVI-D",
    0xA2: "HDMI 3 / OPS / DVI-D",
    0x95: "OPS / DVI-D",
    0xA5: "OPS / DVI-D",
    0x96: "HDMI 3 / DVI-D",
    0xA6: "HDMI 3 / DVI-D",
    0xC0: "DisplayPort",
    0xD0: "DisplayPort",
    0xE0: "webOS player",
    0xE1: "Others",
    0xE2: "Multi screen",
}

# Commercial TVs have plain HDMI ports behind the codes signage models share.
TV_INPUTS: dict[int, str] = {
    **INPUTS,
    0x00: "TV",
    0x92: "HDMI 3",
    0xA2: "HDMI 3",
}

PICTURE_MODES: dict[int, str] = {
    0x00: "Mall / QSR",
    0x01: "General",
    0x02: "Gov. / Corp.",
    0x03: "Transportation",
    0x04: "Education",
    0x05: "Expert 1",
    0x06: "Expert 2",
    0x08: "APS",
    0x09: "Photos",
    0x10: "Touch",
    0x11: "Calibration",
}

SOUND_MODES: dict[int, str] = {
    0x01: "Standard",
    0x02: "Music",
    0x03: "Cinema",
    0x04: "Sports",
    0x05: "Game",
    0x07: "News",
}

ENERGY_SAVING: dict[int, str] = {
    0x00: "Off",
    0x01: "Minimum",
    0x02: "Medium",
    0x03: "Maximum",
    0x04: "Automatic",
    0x05: "Screen off",
}

ASPECT_RATIOS: dict[int, str] = {
    0x01: "4:3",
    0x02: "Full wide",
    0x04: "Zoom",
    0x06: "Original",
    0x09: "Just scan",
}

# Remote-control keys for the remote entity (IR key codes sent with "mc").
KEYS: dict[str, int] = {
    "power": 0x08,
    "input": 0x0B,
    "menu": 0x43,
    "settings": 0x43,
    "home": 0x7C,
    "ok": 0x44,
    "up": 0x40,
    "down": 0x41,
    "left": 0x07,
    "right": 0x06,
    "back": 0x28,
    "exit": 0x5B,
    "volume_up": 0x02,
    "volume_down": 0x03,
    "mute": 0x09,
    "info": 0xAA,
    "channel_up": 0x00,
    "channel_down": 0x01,
    "last_channel": 0x1A,
    "channel_list": 0x53,
    "guide": 0xAB,
    "favorites": 0x1E,
    "quick_menu": 0x45,
    "subtitle": 0x39,
    "teletext": 0x20,
    "hdmi_1": 0xCE,
    "hdmi_2": 0xCC,
    "hdmi_3": 0xE9,
    "play": 0xB0,
    "pause": 0xBA,
    "stop": 0xB1,
    "rewind": 0x8F,
    "fast_forward": 0x8E,
    "red": 0x72,
    "green": 0x71,
    "yellow": 0x63,
    "blue": 0x61,
    "0": 0x10,
    "1": 0x11,
    "2": 0x12,
    "3": 0x13,
    "4": 0x14,
    "5": 0x15,
    "6": 0x16,
    "7": 0x17,
    "8": 0x18,
    "9": 0x19,
}

# Keys that can change the channel, after which the channel is unknown.
CHANNEL_KEYS = frozenset({0x00, 0x01, 0x1A, 0x44, *range(0x10, 0x1A)})
