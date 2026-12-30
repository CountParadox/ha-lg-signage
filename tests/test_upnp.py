"""Tests for identifying a display from its UPnP descriptions."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("aiohttp")

_SPEC = importlib.util.spec_from_file_location(
    "lg_signage_upnp",
    Path(__file__).parents[1] / "custom_components" / "lg_signage" / "upnp.py",
)
upnp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(upnp)


def test_parse_reply():
    reply = (
        "HTTP/1.1 200 OK\r\nLocation: http://192.0.2.10:1828/\r\n"
        "WAKEUP: MAC=A8:23:FE:00:00:01;Timeout=60\r\n\r\n"
    )
    assert upnp.parse_reply(reply) == ("http://192.0.2.10:1828/", "a8:23:fe:00:00:01")
    assert upnp.parse_reply("HTTP/1.1 200 OK\r\n\r\n") == (None, None)


def test_parse_description():
    def xml(name, number, maker="LG Electronics"):
        return (
            f"<friendlyName>{name}</friendlyName><manufacturer>{maker}</manufacturer>"
            f"<modelNumber>{number}</modelNumber>"
        )

    assert upnp.parse_description(xml("810KCZPQ0000 UU640C", "WEBOS")) == {
        "serial": "810KCZPQ0000",
        "model": "UU640C",
    }
    assert upnp.parse_description(xml("LG SIGNAGE", "02.70.73")) == {"firmware": "02.70.73"}
    # A renamed TV, and another maker's device.
    assert upnp.parse_description(xml("Lounge TV", "WEBOS")) == {}
    assert upnp.parse_description(xml("810KCZPQ0000 X", "02.70.73", "Other")) == {}
