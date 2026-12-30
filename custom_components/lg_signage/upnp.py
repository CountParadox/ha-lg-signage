"""Identify a display from its UPnP descriptions.

Commercial TVs such as the UU640C refuse the model, serial, firmware and MAC
commands, but answer a search sent straight to them on UDP port 1900 with links
to small XML files that carry the same facts, and with their MAC address.
"""

from __future__ import annotations

import asyncio
from html import unescape
import logging
import re
import socket
from urllib.parse import urlsplit

import aiohttp

_LOGGER = logging.getLogger(__name__)

SSDP_PORT = 1900
SEARCH_TARGETS = (
    "urn:dial-multiscreen-org:service:dial:1",
    "urn:schemas-upnp-org:device:LGSignageWG:1",
)
_MAX_DESCRIPTION = 65536


def parse_reply(reply: str) -> tuple[str | None, str | None]:
    """The description link and the MAC address from a search reply."""
    location = re.search(r"^LOCATION:\s*(\S+)", reply, re.IGNORECASE | re.MULTILINE)
    mac = re.search(
        r"^WAKEUP:.*MAC=((?:[0-9a-f]{2}:){5}[0-9a-f]{2})",
        reply,
        re.IGNORECASE | re.MULTILINE,
    )
    return (
        location.group(1) if location else None,
        mac.group(1).lower() if mac else None,
    )


def parse_description(xml: str) -> dict[str, str]:
    """Model, serial and firmware, as far as this description has them."""

    def tag(name: str) -> str:
        match = re.search(rf"<{name}>([^<]*)</{name}>", xml)
        return unescape(match.group(1)).strip() if match else ""

    info: dict[str, str] = {}
    if "LG" not in tag("manufacturer"):
        return info
    # The factory name is "<serial> <model>", e.g. "810KCZPQ0000 UU640C".
    if match := re.fullmatch(r"(\d{3}[A-Z0-9]{9}) (\S+)", tag("friendlyName")):
        info["serial"], info["model"] = match.groups()
    if re.fullmatch(r"\d\d\.\d\d\.\d\d", tag("modelNumber")):
        info["firmware"] = tag("modelNumber")
    return info


class _Search(asyncio.DatagramProtocol):
    def __init__(self, address: str) -> None:
        self._address = address
        self.replies: list[str] = []

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        # Compare the address only: replies come from another port than 1900.
        if addr[0] == self._address:
            self.replies.append(data.decode("utf-8", errors="replace"))

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("UPnP search failed: %s", exc)


async def async_identify(
    session: aiohttp.ClientSession, host: str, wait: float = 2.0
) -> dict[str, str]:
    """Whatever the display tells about itself; empty if it does not answer."""
    loop = asyncio.get_running_loop()
    try:
        address = (
            await loop.getaddrinfo(
                host, SSDP_PORT, family=socket.AF_INET, type=socket.SOCK_DGRAM
            )
        )[0][4][0]
        transport, search = await loop.create_datagram_endpoint(
            lambda: _Search(address), local_addr=("0.0.0.0", 0)
        )
    except OSError as err:
        _LOGGER.debug("UPnP search to %s failed: %s", host, err)
        return {}
    try:
        for target in SEARCH_TARGETS:
            transport.sendto(
                f'M-SEARCH * HTTP/1.1\r\nHOST: {host}:{SSDP_PORT}\r\n'
                f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {target}\r\n\r\n'.encode(),
                (address, SSDP_PORT),
            )
        await asyncio.sleep(wait)
    finally:
        transport.close()

    info: dict[str, str] = {}
    locations: list[str] = []
    for reply in search.replies:
        location, mac = parse_reply(reply)
        if mac:
            info["mac"] = mac
        # Only follow links back to the display itself.
        if (
            location
            and location not in locations
            and _host(location) == address
        ):
            locations.append(location)
    for location in locations[:4]:
        try:
            async with session.get(
                location,
                timeout=aiohttp.ClientTimeout(total=5),
                allow_redirects=False,
            ) as response:
                body = await response.content.read(_MAX_DESCRIPTION)
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Reading %s failed: %s", location, err)
            continue
        info.update(parse_description(body.decode("utf-8", errors="replace")))
    return info


def _host(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        return parts.hostname if parts.scheme == "http" else None
    except ValueError:
        return None
