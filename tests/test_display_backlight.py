"""Regression tests for the automatic Philips display light."""

import pytest

from custom_components.philips_airpurifier_coap import light
from custom_components.philips_airpurifier_coap.const import SWITCH_AUTO, PhilipsApi
from homeassistant.components.light import EFFECT_OFF
from homeassistant.components.light.reproduce_state import async_reproduce_states
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

KEY = PhilipsApi.NEW2_DISPLAY_BACKLIGHT3.partition("#")[0]


@pytest.mark.parametrize("model", ["AC0950", "AC0951"])
async def test_reproducing_saved_light_state_from_auto(
    hass: HomeAssistant, setup_model, model: str
) -> None:
    """Exercise the state restoration path used by Home Assistant scenes."""
    status = {
        PhilipsApi.DEVICE_ID: "ABCD1234567890",
        PhilipsApi.WIFI_VERSION: "test",
        PhilipsApi.NEW2_POWER: 1,
        KEY: 115,
    }
    entry, client = await setup_model(model, status)
    light_row = next(
        row
        for row in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if row.entity_id.startswith("light.")
    )
    saved = hass.states.get(light_row.entity_id)
    assert saved is not None
    assert saved.attributes["brightness"] == 128
    assert saved.attributes["effect"] == EFFECT_OFF

    coord = entry.runtime_data.coordinator
    coord.async_set_updated_data({**coord.data, KEY: 101})
    await hass.async_block_till_done()
    assert hass.states.get(light_row.entity_id).attributes["effect"] == SWITCH_AUTO

    await async_reproduce_states(hass, [saved])
    client.set_control_value.assert_awaited_once_with(KEY, 115)
    result = hass.states.get(light_row.entity_id)
    assert result.attributes["brightness"] == 128
    assert result.attributes["effect"] == EFFECT_OFF


async def _backlight(hass, make_runtime, model, value):
    status = {PhilipsApi.DEVICE_ID: "ABCD1234567890", PhilipsApi.WIFI_VERSION: "test"}
    if value is not None:
        status[KEY] = value
    entry, runtime = make_runtime(model=model, status=status)
    entities: list = []
    await light.async_setup_entry(hass, entry, lambda result, *_: entities.extend(result))
    ent = next(
        e for e in entities if e.entity_description.key == PhilipsApi.NEW2_DISPLAY_BACKLIGHT3
    )
    ent.async_write_ha_state = lambda: None
    return ent, runtime


@pytest.mark.parametrize("model", ["AC0950", "AC0951"])
async def test_display_auto_reported_without_reading_brightness_first(
    hass: HomeAssistant, make_runtime, model: str
) -> None:
    """A newly loaded light reads Auto directly from the first status."""
    ent, _ = await _backlight(hass, make_runtime, model, "101")
    assert ent.unique_id == f"{model}-ABCD1234567890-d03105#1"
    assert ent.effect == SWITCH_AUTO
    assert ent.brightness is None


async def test_device_status_overrides_previous_auto_effect(
    hass: HomeAssistant, make_runtime
) -> None:
    """Manual device state must clear Auto and expose its brightness."""
    ent, runtime = await _backlight(hass, make_runtime, "AC0950", 101)
    assert ent.brightness is None
    runtime.coordinator.data[KEY] = 115
    assert ent.effect == EFFECT_OFF
    assert ent.brightness == 128
    runtime.coordinator.data[KEY] = 0
    assert ent.is_on is False
    assert ent.brightness == 0
    runtime.coordinator.data.pop(KEY)
    assert ent.effect is None
    assert ent.brightness is None


@pytest.mark.parametrize("model", ["AC0950", "AC0951"])
async def test_scene_manual_brightness_wins_over_effect_off(
    hass: HomeAssistant, make_runtime, model: str
) -> None:
    """Reproducing saved manual attributes sends medium, not maximum."""
    ent, runtime = await _backlight(hass, make_runtime, model, 101)
    await ent.async_turn_on(effect=EFFECT_OFF, brightness=128)
    runtime.client.set_control_value.assert_awaited_once_with(KEY, 115)
    assert ent.effect == EFFECT_OFF
    assert ent.brightness == 128


async def test_scene_auto_takes_priority_over_saved_brightness(
    hass: HomeAssistant, make_runtime
) -> None:
    """An explicit Auto request uses the original Auto command."""
    ent, runtime = await _backlight(hass, make_runtime, "AC0951", 115)
    await ent.async_turn_on(effect=SWITCH_AUTO, brightness=128)
    runtime.client.set_control_value.assert_awaited_once_with(KEY, 101)
    assert ent.effect == SWITCH_AUTO
    assert ent.brightness is None
