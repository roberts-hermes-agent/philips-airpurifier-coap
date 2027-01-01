"""Tests for the filter-reset buttons."""

import pytest

from custom_components.philips_airpurifier_coap import button, sensor
from custom_components.philips_airpurifier_coap.const import PhilipsApi
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

_BASE = {
    PhilipsApi.DEVICE_ID: "ABCD1234567890",
    PhilipsApi.WIFI_VERSION: "AWS_Philips_AIR@1.0.0",
}


async def _setup(hass, make_runtime, model, status):
    """Run the button setup and return the created entities."""
    entry, runtime = make_runtime(model=model, status={**_BASE, **status})
    added: list = []
    await button.async_setup_entry(hass, entry, lambda entities, *_: added.extend(entities))
    return added, runtime


async def test_filter_reset_button_press(hass: HomeAssistant, make_runtime) -> None:
    """Pressing a reset button writes the total life back to the remaining-life key."""
    status = {
        PhilipsApi.FILTER_HEPA: 5,
        PhilipsApi.FILTER_HEPA_TOTAL: 100,
        PhilipsApi.FILTER_HEPA_TYPE: "A3",
    }
    entities, runtime = await _setup(hass, make_runtime, "AC3033", status)
    btn = next(e for e in entities if e._value_key == PhilipsApi.FILTER_HEPA)
    btn.async_write_ha_state = lambda: None
    assert btn.unique_id == "AC3033-ABCD1234567890-hepa_filter_reset"

    await btn.async_press()
    runtime.client.set_control_value.assert_awaited_with(PhilipsApi.FILTER_HEPA, 100)


async def test_filter_reset_no_total_is_noop(hass: HomeAssistant, make_runtime) -> None:
    """A press is a no-op when the total life is no longer known."""
    status = {PhilipsApi.FILTER_HEPA: 5, PhilipsApi.FILTER_HEPA_TOTAL: 100}
    entities, runtime = await _setup(hass, make_runtime, "AC3033", status)
    btn = next(e for e in entities if e._value_key == PhilipsApi.FILTER_HEPA)
    btn.async_write_ha_state = lambda: None

    btn._device_status.pop(PhilipsApi.FILTER_HEPA_TOTAL, None)
    await btn.async_press()
    runtime.client.set_control_value.assert_not_awaited()


@pytest.mark.parametrize("model", ["AC0950", "AC0951"])
async def test_filter_reset_waits_for_device_report(
    hass: HomeAssistant, make_runtime, model
) -> None:
    """An acknowledged write is not a report that the counter has reset."""
    pre = PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER
    hepa = PhilipsApi.NEW2_FILTER_NANOPROTECT
    status = {
        pre: 3,
        PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER_TOTAL: 720,
        hepa: 6000,
        PhilipsApi.NEW2_FILTER_NANOPROTECT_TOTAL: 9600,
    }
    entry, runtime = make_runtime(model=model, status={**_BASE, **status})
    buttons: list = []
    sensors: list = []
    await button.async_setup_entry(hass, entry, lambda entities, *_: buttons.extend(entities))
    await sensor.async_setup_entry(hass, entry, lambda entities, *_: sensors.extend(entities))
    assert {e.unique_id for e in buttons} == {
        f"{model}-ABCD1234567890-pre_filter_reset",
        f"{model}-ABCD1234567890-nanoprotect_filter_reset",
    }
    btn = next(e for e in buttons if e._value_key == pre)
    btn.async_write_ha_state = lambda: None
    pre_sensor = next(e for e in sensors if e.entity_description.key == pre)
    before = pre_sensor.native_value

    await btn.async_press()
    runtime.client.set_control_value.assert_awaited_once_with(pre, 720)
    assert runtime.coordinator.data[pre] == 3
    assert pre_sensor.native_value == before
    assert runtime.coordinator.data[hepa] == 6000

    runtime.coordinator.async_set_updated_data({**runtime.coordinator.data, pre: 720})
    assert pre_sensor.native_value == 100
    assert runtime.coordinator.data[hepa] == 6000


async def test_filter_reset_preserves_command_errors(hass: HomeAssistant, make_runtime) -> None:
    """A failed reset is surfaced to Home Assistant and never changes the counter."""
    status = {PhilipsApi.FILTER_HEPA: 5, PhilipsApi.FILTER_HEPA_TOTAL: 100}
    entities, runtime = await _setup(hass, make_runtime, "AC3033", status)
    runtime.client.set_control_value.side_effect = OSError("offline")
    with pytest.raises(HomeAssistantError) as err:
        await entities[0].async_press()
    assert err.value.translation_key == "command_failed"
    assert runtime.coordinator.data[PhilipsApi.FILTER_HEPA] == 5


async def test_button_unknown_model(hass: HomeAssistant, make_runtime) -> None:
    """An unknown model still exposes reset buttons for the filters in the status."""
    entry, runtime = make_runtime(
        model="AC3033",
        status={**_BASE, PhilipsApi.FILTER_HEPA: 50, PhilipsApi.FILTER_HEPA_TOTAL: 100},
    )
    runtime.device_information.model = "UNKNOWN9999"
    added: list = []
    await button.async_setup_entry(hass, entry, lambda entities, *_: added.extend(entities))
    assert any(e._value_key == PhilipsApi.FILTER_HEPA for e in added)
