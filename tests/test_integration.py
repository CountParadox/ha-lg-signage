"""Set the integration up inside Home Assistant against the simulated display.

Skipped unless pytest-homeassistant is installed.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError  # noqa: E402
from pytest_homeassistant.common import MockConfigEntry  # noqa: E402
from test_api import FakeDisplay, FakeTv  # noqa: E402
import voluptuous as vol  # noqa: E402

DOMAIN = "lg_signage"
PLAYER = "media_player.lobby_screen"


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations):
    """Load custom_components."""


@pytest.fixture
async def fake_display():
    fake = FakeDisplay()
    await fake.start()
    yield fake
    await fake.stop()


async def _add(hass: HomeAssistant, fake: FakeDisplay) -> None:
    """Add the display through the config flow, as a user would."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": fake.port, "set_id": 1, "name": "Lobby screen"},
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.unique_id == "a8:23:fe:a2:41:ce"
    assert entry.data["mac"] == "a8:23:fe:a2:41:ce"
    assert entry.data["model"] == "43SM5KE-BJ"


async def test_config_flow_cannot_connect(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": 9, "set_id": 1}
    )
    assert result["type"] == "form"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_entities_and_control(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    await _add(hass, fake_display)

    player = hass.states.get(PLAYER)
    assert player.state == "on"
    assert player.attributes["source"] == "HDMI 1"
    assert player.attributes["source_list"] == [
        "HDMI 1",
        "HDMI 2",
        "HDMI 3 / OPS / DVI-D",
        "DisplayPort",
        "webOS player",
        "Multi screen",
    ]
    assert player.attributes["volume_level"] == 0.13
    assert player.attributes["is_volume_muted"] is False
    assert hass.states.get("number.lobby_screen_backlight").state == "85"
    assert hass.states.get("number.lobby_screen_sharpness").attributes["max"] == 50
    assert hass.states.get("select.lobby_screen_picture_mode").state == "General"
    assert hass.states.get("select.lobby_screen_energy_saving").attributes["options"] == [
        "Off",
        "Minimum",
        "Medium",
        "Maximum",
        "Automatic",
    ]
    assert hass.states.get("switch.lobby_screen_screen_off").state == "off"
    assert hass.states.get("switch.lobby_screen_wake_on_lan").state == "on"
    assert hass.states.get("sensor.lobby_screen_temperature").state == "39"
    assert hass.states.get("remote.lobby_screen_remote").state == "on"

    async def call(domain, service, entity_id, **data):
        return await hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )

    await call("media_player", "select_source", PLAYER, source="DisplayPort")
    assert fake_display.values["xb"] == 0xC0
    assert hass.states.get(PLAYER).attributes["source"] == "DisplayPort"

    await call("media_player", "volume_set", PLAYER, volume_level=0.4)
    assert fake_display.values["kf"] == 40
    await call("media_player", "volume_mute", PLAYER, is_volume_muted=True)
    assert fake_display.values["ke"] == 0
    assert hass.states.get(PLAYER).attributes["is_volume_muted"] is True

    await call("number", "set_value", "number.lobby_screen_backlight", value=30)
    assert fake_display.values["mg"] == 30
    await call("select", "select_option", "select.lobby_screen_picture_mode", option="APS")
    assert fake_display.values["dx"] == 0x08
    await call("switch", "turn_on", "switch.lobby_screen_screen_off")
    assert fake_display.values["kd"] == 1

    await call("remote", "send_command", "remote.lobby_screen_remote", command=["menu", "5B"])
    assert fake_display.keys == [0x43, 0x5B]

    response = await hass.services.async_call(
        DOMAIN,
        "send_command",
        {"entity_id": PLAYER, "command": "dn"},
        blocking=True,
        return_response=True,
    )
    assert response == {PLAYER: {"response": "27"}}


async def test_set_channel(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    await _add(hass, fake_display)

    async def tune(**data):
        await hass.services.async_call(
            DOMAIN, "set_channel", {"entity_id": PLAYER, **data}, blocking=True
        )

    await tune(channel=7)
    assert fake_display.channel == "00 07 10"
    await hass.async_block_till_done()
    assert hass.states.get(PLAYER).attributes["source"] == "DTV"

    await tune(channel=350)
    assert fake_display.channel == "01 5e 10"
    await tune(channel=10, tuner="analog_antenna")
    assert fake_display.channel == "00 0a 00"

    with pytest.raises(ServiceValidationError):
        await tune(channel=200, tuner="analog_antenna")
    with pytest.raises(vol.Invalid):
        await tune(channel=10000)
    assert fake_display.channel == "00 0a 00"

    fake_display.has_tuner = False
    with pytest.raises(HomeAssistantError, match="no TV tuner"):
        await tune(channel=7)

    fake_display.online = False
    with pytest.raises(HomeAssistantError, match="Cannot reach display"):
        await tune(channel=7)


async def test_power_off_and_wake(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    await _add(hass, fake_display)

    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": PLAYER}, blocking=True
    )
    assert fake_display.online is False
    assert hass.states.get(PLAYER).state == "off"
    assert hass.states.get("number.lobby_screen_backlight").state == "unavailable"

    def wake(mac, addresses):
        # The magic packet switches the display back on.
        assert mac == "a8:23:fe:a2:41:ce"
        assert addresses == ["255.255.255.255", "127.0.0.1"]
        fake_display.online = True
        fake_display.values["ka"] = 1

    with (
        patch("custom_components.lg_signage.coordinator.send_wake_on_lan", wake),
        patch("custom_components.lg_signage.coordinator.WAKE_RETRY_SECONDS", 0),
    ):
        await hass.services.async_call(
            "media_player", "turn_on", {"entity_id": PLAYER}, blocking=True
        )
        await hass.async_block_till_done()
        from homeassistant.util import dt as dt_util
        from pytest_homeassistant.common import async_fire_time_changed

        async_fire_time_changed(hass, dt_util.utcnow() + __import__("datetime").timedelta(seconds=1))
        await hass.async_block_till_done()

    assert hass.states.get(PLAYER).state == "on"
    assert hass.states.get("number.lobby_screen_backlight").state == "85"


async def test_setup_while_display_is_off(hass: HomeAssistant, fake_display: FakeDisplay) -> None:
    fake_display.online = False
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Lobby screen",
        unique_id="a8:23:fe:a2:41:ce",
        data={"host": "127.0.0.1", "port": fake_display.port, "set_id": 1, "capabilities": {}},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PLAYER).state == "off"
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
async def fake_tv():
    fake = FakeTv()
    await fake.start()
    with (
        patch("custom_components.lg_signage.api.TUNER_SETTLE_SECONDS", 0),
        patch("custom_components.lg_signage.api.INPUT_SETTLE_SECONDS", 0),
        patch("custom_components.lg_signage.coordinator.asyncio.sleep"),
        patch(
            "custom_components.lg_signage.config_flow.async_identify",
            return_value={
                "model": "UU640C",
                "serial": "810KCZPQ0000",
                "mac": "a8:23:fe:00:00:01",
                "firmware": "02.70.73",
            },
        ),
    ):
        yield fake
    await fake.stop()


async def _add_tv(hass: HomeAssistant, fake: FakeTv, scan: bool):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "127.0.0.1", "port": fake.port, "set_id": 1, "name": "Lobby screen"},
    )
    assert result["step_id"] == "scan", result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"scan_now": scan}
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done(wait_background_tasks=True)
    return result["result"]


async def test_tv_scan_and_channels(hass: HomeAssistant, fake_tv: FakeTv) -> None:
    entry = await _add_tv(hass, fake_tv, scan=True)
    assert entry.unique_id == "a8:23:fe:00:00:01"
    assert entry.data["model"] == "UU640C"
    assert entry.data["channels"] == {"tv": [1, 2, 3, 7, 20], "radio": [25, 200]}
    assert "scan_now" not in entry.data
    assert fake_tv.values["xb"] == 0x91  # input and sound are back
    assert fake_tv.values["ke"] == 1

    player = hass.states.get(PLAYER)
    assert player.attributes["source"] == "HDMI 2"
    assert player.attributes["source_list"] == ["TV", "HDMI 1", "HDMI 2", "HDMI 3"]
    channel = "select.lobby_screen_channel"
    assert hass.states.get(channel).attributes["options"] == [
        "1", "2", "3", "7", "20", "25 (radio)", "200 (radio)",
    ]  # fmt: skip
    # Refused by this TV, so not offered.
    assert hass.states.get("sensor.lobby_screen_temperature") is None
    assert hass.states.get("switch.lobby_screen_wake_on_lan") is None
    assert hass.states.get("number.lobby_screen_tint").state == "50"

    async def call(domain, service, entity_id, **data):
        await hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await call("media_player", "media_next_track", PLAYER)  # on HDMI 2

    await call("select", "select_option", channel, option="25 (radio)")
    assert fake_tv.channel == "00 19 20"
    # The next poll still reads HDMI 2, which must not lose the channel.
    await entry.runtime_data.async_refresh()
    assert hass.states.get(channel).state == "25 (radio)"
    assert hass.states.get(PLAYER).attributes["source"] == "TV"
    assert hass.states.get(PLAYER).attributes["media_channel"] == "25"

    await call(
        "media_player", "play_media", PLAYER,
        media_content_type="channel", media_content_id="7",
    )  # fmt: skip
    assert fake_tv.channel == "00 07 10"
    await call("media_player", "media_next_track", PLAYER)
    assert fake_tv.keys == [0x00]
    assert hass.states.get(channel).state == "unknown"
    with pytest.raises(HomeAssistantError, match="refused channel 8"):
        await call(DOMAIN, "set_channel", PLAYER, channel=8)

    await call("switch", "turn_on", "switch.lobby_screen_video_mute")
    assert fake_tv.values["kd"] == 0x10
    assert hass.states.get("switch.lobby_screen_screen_off").state == "off"


async def test_tv_standby(hass: HomeAssistant, fake_tv: FakeTv) -> None:
    entry = await _add_tv(hass, fake_tv, scan=False)
    assert "channels" not in entry.data
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": PLAYER}, blocking=True
    )
    assert fake_tv.online and fake_tv.values["ka"] == 0
    await entry.runtime_data.async_refresh()
    assert hass.states.get(PLAYER).state == "off"
    with pytest.raises(HomeAssistantError, match="Switch the display on"):
        entry.runtime_data.async_start_scan(inputs=True)

    with patch("custom_components.lg_signage.coordinator.send_wake_on_lan"):
        await hass.services.async_call(
            "media_player", "turn_on", {"entity_id": PLAYER}, blocking=True
        )
    assert fake_tv.values["ka"] == 1
    await entry.runtime_data.async_refresh()
    assert hass.states.get(PLAYER).state == "on"


async def test_tv_in_standby_cannot_be_added(hass: HomeAssistant, fake_tv: FakeTv) -> None:
    fake_tv.values["ka"] = 0
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": fake_tv.port, "set_id": 1}
    )
    assert result["errors"] == {"base": "display_off"}
