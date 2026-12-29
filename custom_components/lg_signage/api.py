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
CMD_SHARPNESS = "kk"
CMD_OSD = "kl"
CMD_REMOTE_LOCK = "km"
CMD_BACKLIGHT = "mg"
CMD_INPUT = "xb"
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

_REPLY_RE = re.compile(r"^(\w) (\w\w) (OK|NG)(.*)x$", re.DOTALL)


class LgSignageError(Exception):
    """Base error."""


class LgSignageConnectionError(LgSignageError):
    """The display did not accept a connection (it is off or unreachable)."""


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
        # The capability list contains "x" characters, so wait for its closing ">x".
        terminator = b">x" if command == CMD_CAPABILITIES else b"x"
        raw = b""
        while not raw.endswith(terminator):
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
