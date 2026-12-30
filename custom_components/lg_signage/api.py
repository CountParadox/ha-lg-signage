"""Client for LG signage displays using the RS-232C command set over TCP.

LG commercial displays accept the serial control protocol on TCP port 9761:

    request:  <cmd1><cmd2> <set id> <data>\\r        e.g. "kf 01 0d"
    reply:    <cmd2> <set id> OK<data>x            e.g. "f 01 OK0dx"
              <cmd2> <set id> NG<data>x            when the command is refused

Data "ff" reads the current value. This module only uses asyncio so it can be
tested without Home Assistant.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 9761
READ = "ff"

# Commands
CMD_POWER = "ka"
CMD_ASPECT = "kc"
CMD_SCREEN_OFF = "kd"
CMD_MUTE = "ke"  # 00 muted, 01 unmuted
CMD_VOLUME = "kf"
CMD_CONTRAST = "kg"
CMD_BRIGHTNESS = "kh"
CMD_COLOR = "ki"
CMD_TINT = "kj"
CMD_SHARPNESS = "kk"
CMD_OSD = "kl"
CMD_REMOTE_LOCK = "km"
CMD_BALANCE = "kt"
CMD_BACKLIGHT = "mg"
CMD_INPUT = "xb"
CMD_COLOR_TEMPERATURE = "xu"
CMD_PICTURE_MODE = "dx"
CMD_SOUND_MODE = "dy"
CMD_ENERGY_SAVING = "jq"
CMD_TEMPERATURE = "dn"
CMD_WAKE_ON_LAN = "fw"
CMD_KEY = "mc"
CMD_TUNE = "ma"
CMD_MODEL = "fv"
CMD_SERIAL = "fy"
CMD_FIRMWARE = "fz"
CMD_MAC = "ft"
CMD_CAPABILITIES = "sk"

INPUT_TV = 0x00
TUNER_TV = 0x10
TUNER_RADIO = 0x20

# What commercial TVs (tested: UU640C) accept. They have no capability list, so
# this stands in for it, less the commands a TV refuses to read.
TV_CAPABILITIES: dict[str, str] = {
    CMD_INPUT: "00909192",
    CMD_VOLUME: "0064",
    CMD_MUTE: "0001",
    CMD_SCREEN_OFF: "000110",
    CMD_BACKLIGHT: "0064",
    CMD_BRIGHTNESS: "0064",
    CMD_CONTRAST: "0064",
    CMD_COLOR: "0064",
    CMD_TINT: "0064",
    CMD_COLOR_TEMPERATURE: "0064",
    CMD_SHARPNESS: "0032",
    CMD_BALANCE: "0064",
    CMD_PICTURE_MODE: "0001020304050811",
    CMD_SOUND_MODE: "010203040507",
    CMD_ENERGY_SAVING: "0001020304",
    CMD_ASPECT: "01020609",
    CMD_REMOTE_LOCK: "0001",
    CMD_OSD: "0001",
    CMD_WAKE_ON_LAN: "0001",
    CMD_TEMPERATURE: "",
}

# Inputs tried by the input scan.
SCAN_INPUTS = (
    0x00, 0x20, 0x40, 0x60, 0x70, 0x80, 0x90, 0x91, 0x92, 0x93, 0x95, 0x96, 0xC0, 0xE0,
)  # fmt: skip
# The TV refuses channels it has while its tuner is still starting.
TUNER_SETTLE_SECONDS = 5.0
INPUT_SETTLE_SECONDS = 1.0
SCAN_CHUNK = 25

_REPLY_RE = re.compile(r"^(\w) (\w\w) (OK|NG)(.*)x$", re.DOTALL)


def _reply_complete(raw: bytes) -> bool:
    """True once a whole reply has arrived.

    Replies end in "x", but a capability list also contains "x" characters, so
    once its "<" has been seen only the closing ">x" ends it. A display without
    the command refuses it with a plain "k 01 NGffx".
    """
    return raw.endswith(b">x" if b"<" in raw else b"x")


class LgSignageError(Exception):
    """Base error."""


class LgSignageConnectionError(LgSignageError):
    """The display did not accept a connection (it is off or unreachable)."""


class LgSignageScanInterrupted(LgSignageError):
    """Someone changed the input or switched the display off during a scan."""


class LgSignageCommandError(LgSignageError):
    """The display refused a command (NG)."""

    def __init__(self, command: str, reply: str) -> None:
        super().__init__(f"Display refused '{command}' ({reply.strip()})")
        self.command = command
        self.reply = reply


def hex_to_text(data: str) -> str:
    """Decode a reply that carries ASCII as hex digits (model name, MAC)."""
    try:
        return bytes.fromhex(data).decode("ascii").strip("\x00 ")
    except ValueError:
        return data


def parse_capabilities(data: str) -> dict[str, str]:
    """Parse the 'sk' reply: ...<#kf*0064#xb*9091C0#...> into {command: values}."""
    start, end = data.find("<"), data.rfind(">")
    if start < 0 or end < 0:
        return {}
    result: dict[str, str] = {}
    for item in data[start + 1 : end].split("#"):
        key, sep, value = item.partition("*")
        if sep and key:
            result[key] = value
    return result


def capability_values(value: str | None) -> list[int]:
    """Split a capability such as '9091C0' into [0x90, 0x91, 0xC0]."""
    if not value or len(value) % 2:
        return []
    try:
        return [int(value[i : i + 2], 16) for i in range(0, len(value), 2)]
    except ValueError:
        return []


def tune_data(channel: int, tuner: int) -> str:
    """Data for the 'ma' command as LG documents it for DVB regions.

    Channel high byte, channel low byte, tuner; channel 7 on a digital antenna
    is "00 07 10". American and Korean models use a longer, different format.
    """
    return f"{channel >> 8:02x} {channel & 0xFF:02x} {tuner:02x}"


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(re.sub(r"[^0-9A-Fa-f]", "", mac))
    if len(raw) != 6:
        raise ValueError(f"Invalid MAC address: {mac}")
    return b"\xff" * 6 + raw * 16


def send_wake_on_lan(mac: str, addresses: list[str]) -> None:
    """Send Wake-on-LAN magic packets (blocking; run in an executor)."""
    packet = magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            for address in addresses:
                for port in (9, 7):
                    try:
                        sock.sendto(packet, (address, port))
                    except OSError as err:
                        _LOGGER.debug("Wake-on-LAN to %s failed: %s", address, err)


class LgSignageClient:
    """One display. A connection is opened per request batch and closed again."""

    def __init__(
        self, host: str, port: int = DEFAULT_PORT, set_id: int = 1, timeout: float = 3.0
    ) -> None:
        self.host = host
        self.port = port
        self.set_id = f"{set_id:02x}"
        self._timeout = timeout
        self._lock = asyncio.Lock()

    async def _exchange(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        command: str,
        data: str,
    ) -> str:
        request = f"{command} {self.set_id} {data}"
        writer.write(f"{request}\r".encode("ascii"))
        await writer.drain()
        raw = b""
        while not _reply_complete(raw):
            chunk = await reader.read(4096)
            if not chunk:
                raise ConnectionError("connection closed")
            raw += chunk
        reply = raw.decode("ascii", errors="replace").strip()
        _LOGGER.debug("%s -> %s", request, reply)
        match = _REPLY_RE.match(reply)
        if not match or match.group(3) == "NG":
            raise LgSignageCommandError(request, reply)
        return match.group(4)

    async def batch(self, commands: list[tuple[str, str]]) -> list[str | None]:
        """Send commands over one connection. A refused command yields None."""
        async with self._lock:
            writer = None
            try:
                async with asyncio.timeout(self._timeout):
                    reader, writer = await asyncio.open_connection(self.host, self.port)
                results: list[str | None] = []
                for command, data in commands:
                    try:
                        async with asyncio.timeout(self._timeout):
                            results.append(
                                await self._exchange(reader, writer, command, data)
                            )
                    except LgSignageCommandError as err:
                        _LOGGER.debug("%s", err)
                        results.append(None)
                return results
            except (TimeoutError, OSError) as err:
                raise LgSignageConnectionError(
                    f"Cannot reach display at {self.host}:{self.port}: "
                    f"{err or type(err).__name__}"
                ) from err
            finally:
                if writer is not None:
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except OSError:
                        pass

    async def command(self, command: str, data: str = READ) -> str:
        """Send one command and return the reply data; raises if it is refused."""
        (result,) = await self.batch([(command, data)])
        if result is None:
            raise LgSignageCommandError(f"{command} {self.set_id} {data}", "NG")
        return result

    async def async_get_info(self) -> dict:
        """Model, serial, firmware, MAC and the capability list."""
        model, serial, firmware, mac, capabilities = await self.batch(
            [
                (CMD_MODEL, READ),
                (CMD_SERIAL, READ),
                (CMD_FIRMWARE, READ),
                (CMD_MAC, READ),
                (CMD_CAPABILITIES, READ),
            ]
        )
        info: dict = {"capabilities": parse_capabilities(capabilities or "")}
        if not info["capabilities"]:
            info["capabilities"] = await self._async_probe_commands()
            info["is_tv"] = True
        if model:
            info["model"] = hex_to_text(model)
        elif info["capabilities"].get(CMD_MODEL):
            info["model"] = info["capabilities"][CMD_MODEL]
        if serial:
            info["serial"] = serial
        if firmware and len(firmware) == 6:
            info["firmware"] = f"{firmware[0:2]}.{firmware[2:4]}.{firmware[4:6]}"
        elif firmware:
            info["firmware"] = firmware
        if mac:
            text = re.sub(r"[^0-9A-Fa-f]", "", hex_to_text(mac))
            if len(text) == 12:
                info["mac"] = ":".join(
                    text[i : i + 2] for i in range(0, 12, 2)
                ).lower()
        return info

    async def _async_probe_commands(self) -> dict[str, str]:
        """Capabilities of a display without a list, by reading each command."""
        commands = list(TV_CAPABILITIES)
        replies = await self.batch([(command, READ) for command in commands])
        return {
            command: TV_CAPABILITIES[command]
            for command, reply in zip(commands, replies, strict=True)
            if reply is not None
        }

    async def async_scan_inputs(self) -> list[int]:
        """Find the inputs by switching to each one, then switch back.

        Some codes are accepted as another name for an input (70 selects HDMI 1),
        so what counts is the input the display reports afterwards.
        """
        original = await self.command(CMD_INPUT)
        found: list[int] = []
        try:
            for code in SCAN_INPUTS:
                (accepted,) = await self.batch([(CMD_INPUT, f"{code:02x}")])
                if accepted is None:
                    continue
                await asyncio.sleep(INPUT_SETTLE_SECONDS)
                current = int(await self.command(CMD_INPUT), 16)
                if current == code and code not in found:
                    found.append(code)
        finally:
            await self.batch([(CMD_INPUT, original)])
        return found

    async def async_scan_channels(self, last: int) -> dict[int, list[int]]:
        """Find channels 1 to last by tuning to each: {tuner: channel numbers}.

        The display is left on the TV input. A radio channel is only listed when
        no TV channel has its number, because TV numbers are accepted as radio too.
        """
        await self.command(CMD_INPUT, f"{INPUT_TV:02x}")
        await asyncio.sleep(TUNER_SETTLE_SECONDS)
        found = await self._async_try_channels(TUNER_TV, range(1, last + 1))
        # Try the gaps again, in case the tuner needed longer than expected.
        gaps = sorted(set(range(1, max(found, default=0))) - set(found))
        found = sorted(found + await self._async_try_channels(TUNER_TV, gaps))
        rest = sorted(set(range(1, last + 1)) - set(found))
        radio = await self._async_try_channels(TUNER_RADIO, rest)
        return {TUNER_TV: found, TUNER_RADIO: radio}

    async def _async_try_channels(self, tuner: int, channels) -> list[int]:
        found: list[int] = []
        for start in range(0, len(channels), SCAN_CHUNK):
            # In chunks, so that other commands get a turn in between.
            chunk = channels[start : start + SCAN_CHUNK]
            current, *replies = await self.batch(
                [
                    (CMD_INPUT, READ),
                    *((CMD_TUNE, tune_data(channel, tuner)) for channel in chunk),
                ]
            )
            if current is None or int(current, 16) != INPUT_TV:
                raise LgSignageScanInterrupted("The input changed during the scan")
            found += [c for c, r in zip(chunk, replies, strict=True) if r is not None]
        return found
