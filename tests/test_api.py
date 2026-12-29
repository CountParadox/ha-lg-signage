"""Tests for the protocol client against a simulated LG display."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys

import pytest

# Load api.py on its own so these tests do not need Home Assistant installed.
_SPEC = importlib.util.spec_from_file_location(
    "lg_signage_api",
    Path(__file__).parents[1] / "custom_components" / "lg_signage" / "api.py",
)
api = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = api
_SPEC.loader.exec_module(api)

# The capability list an LG 43SM5KE-BJ returns (shortened), including its "1920x1080".
CAPABILITIES = (
    "4a2ce<#fv*43SM5KE-BJ#platform*40#fz*03.01.70#xb*90A091A192A2C0D0E0E2#kf*0064"
    "#ke*0001#kc*0206#jq*0001020304#kd*0001#kl*0001#dx*0001080203040511#mg*0064"
    "#kg*0064#kh*0064#ki*0064#kk*0032#dy*010203040507#km*0001#fw*0001"
    "#sr02*1920x1080#sn52*01>"
)


class FakeDisplay:
    """Speaks the LG protocol on a local TCP port."""

    def __init__(self) -> None:
        self.online = True
        self.values = {
            "ka": 0x01, "xb": 0x90, "kf": 0x0D, "ke": 0x01, "kd": 0x00, "mg": 0x55,
            "kh": 0x32, "kg": 0x64, "ki": 0x41, "kk": 0x19, "dx": 0x01, "dy": 0x01,
            "jq": 0x00, "kc": 0x02, "km": 0x00, "kl": 0x01, "fw": 0x01, "dn": 0x27,
        }
        self.limits = {"kf": 0x64, "mg": 0x64, "kk": 0x32}
        self.inputs = {0x90, 0xA0, 0x91, 0xA1, 0x92, 0xA2, 0xC0, 0xD0, 0xE0, 0xE2}
        self.keys: list[int] = []
        self.has_tuner = True
        self.channel: str | None = None
        self.log: list[str] = []
        self.server: asyncio.AbstractServer | None = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.server.close()
        await self.server.wait_closed()

    async def _handle(self, reader, writer) -> None:
        try:
            if not self.online:
                return  # switched off: drop the connection without answering
            while line := await reader.readuntil(b"\r"):
                reply = self._reply(line.decode().strip())
                writer.write(reply.encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    def _reply(self, line: str) -> str:
        self.log.append(line)
        command, set_id, data = line.split(" ", 2)
        head = f"{command[1]} 01 "
        data = data.lower()
        if command == "fy":
            return head + "OK901KCMRK6203x"
        if command == "fz":
            return head + "OK030170x"
        if command == "fv":
            return head + "OK" + "43SM5KE-BJ".encode().hex() + "x"
        if command == "ft":
            return head + "OK" + "A823FEA241CE".encode().hex() + "x"
        if command == "sk":
            return head + "OK" + CAPABILITIES + "x"
        if command == "mc":
            if data == "ff":
                return head + "NGffx"
            self.keys.append(int(data, 16))
            return head + f"OK{data}x"
        if command == "ma":
            # LG documents the reply as the data bytes without spaces.
            if not self.has_tuner:
                return head + f"NG{data[:2]}x"
            self.channel = data
            self.values["xb"] = 0x00  # assumed: tuning selects the TV input
            return head + f"OK{data.replace(' ', '')}x"
        if command not in self.values:
            return head + f"NG{data}x"
        if data != "ff":
            value = int(data, 16)
            if value > self.limits.get(command, 0xFF) or (
                command == "xb" and value not in self.inputs
            ):
                return head + f"NG{data}x"
            self.values[command] = value
            if command == "ka" and value == 0:
                self.online = False  # the real display leaves the network
        return head + f"OK{self.values[command]:02x}x"


@pytest.fixture
async def display():
    fake = FakeDisplay()
    await fake.start()
    yield fake, api.LgSignageClient("127.0.0.1", fake.port, timeout=1.0)
    await fake.stop()


async def test_read_and_set(display):
    fake, client = display
    assert await client.command("kf") == "0d"
    assert fake.log[-1] == "kf 01 ff"
    assert await client.command("kf", "20") == "20"
    assert fake.values["kf"] == 0x20


async def test_refused_command(display):
    _, client = display
    with pytest.raises(api.LgSignageCommandError):
        await client.command("kf", "65")
    with pytest.raises(api.LgSignageCommandError):
        await client.command("zz")
    # In a batch a refused command is None and the rest still run.
    assert await client.batch([("ka", "ff"), ("zz", "ff"), ("xb", "ff")]) == [
        "01",
        None,
        "90",
    ]


async def test_info(display):
    _, client = display
    info = await client.async_get_info()
    assert info["model"] == "43SM5KE-BJ"
    assert info["serial"] == "901KCMRK6203"
    assert info["firmware"] == "03.01.70"
    assert info["mac"] == "a8:23:fe:a2:41:ce"
    capabilities = info["capabilities"]
    assert capabilities["sr02"] == "1920x1080"
    assert capabilities["sn52"] == "01"
    assert api.capability_values(capabilities["xb"])[:3] == [0x90, 0xA0, 0x91]
    assert api.capability_values(capabilities["kf"]) == [0x00, 0x64]


async def test_off_display_is_a_connection_error(display):
    fake, client = display
    assert await client.command("ka", "00") == "00"
    with pytest.raises(api.LgSignageConnectionError):
        await client.command("ka")


async def test_unreachable_host():
    client = api.LgSignageClient("127.0.0.1", 9, timeout=1.0)
    with pytest.raises(api.LgSignageConnectionError):
        await client.command("ka")


def test_tune_data():
    # The examples in LG's manuals.
    assert api.tune_data(1, 0x10) == "00 01 10"
    assert api.tune_data(1000, 0x40) == "03 e8 40"
    assert api.tune_data(10, 0x00) == "00 0a 00"


async def test_tune(display):
    fake, client = display
    assert await client.command("ma", api.tune_data(7, 0x10)) == "000710"
    assert fake.log[-1] == "ma 01 00 07 10"


def test_helpers():
    assert api.hex_to_text("3433534d354b452d424a") == "43SM5KE-BJ"
    packet = api.magic_packet("a8:23:fe:a2:41:ce")
    assert len(packet) == 102 and packet[:6] == b"\xff" * 6
    assert packet[6:12] == bytes.fromhex("a823fea241ce")
    with pytest.raises(ValueError):
        api.magic_packet("nope")
    assert api.parse_capabilities("garbage") == {}
    assert api.capability_values("NA") == []
