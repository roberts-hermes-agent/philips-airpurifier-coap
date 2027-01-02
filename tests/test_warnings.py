"""Backport coverage for device warnings and stale startup status."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.philips_airpurifier_coap.const import CONF_STATUS, PhilipsApi as P
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

BASE = {P.DEVICE_ID: "ABCD1234567890", P.WIFI_VERSION: "test"}
AC095X = {
    **BASE,
    P.NEW2_POWER: 1,
    P.NEW2_PM25: 9,
    P.NEW2_ERROR_CODE: 0,
    P.NEW2_FILTER_NANOPROTECT_PREFILTER: 0,
    P.NEW2_FILTER_NANOPROTECT_PREFILTER_TOTAL: 720,
    P.NEW2_FILTER_NANOPROTECT: 900,
    P.NEW2_FILTER_NANOPROTECT_TOTAL: 9600,
}


def entities(hass, entry):
    return {
        r.unique_id.rsplit("-", 1)[-1]: r.entity_id
        for r in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if r.disabled_by is None
    }


async def report(hass, client, status):
    await client.queue.put(status)
    await hass.async_block_till_done()


@pytest.mark.parametrize("model", ["AC0950", "AC0951"])
async def test_cached_status_only_registers_entities(hass, setup_model, model):
    """Even a connected but quiet device must not show its setup-time values."""
    entry, client = await setup_model(model, AC095X, initial_report=False)
    before = entities(hass, entry)
    assert {
        "pre_filter_reset",
        "nanoprotect_filter_reset",
        "filter_alert",
        "warning",
    } <= before.keys()
    assert sum(e.startswith("button.") for e in before.values()) == 2
    assert all(hass.states.get(e).state == STATE_UNAVAILABLE for e in before.values())
    assert entry.runtime_data.coordinator.client is client
    assert not entry.runtime_data.coordinator.last_update_success
    fresh = {**AC095X, P.NEW2_POWER: 0, P.NEW2_PM25: 27, P.NEW2_FILTER_NANOPROTECT_PREFILTER: 42}
    await report(hass, client, fresh)
    assert entry.data[CONF_STATUS] == AC095X
    assert entities(hass, entry) == before
    assert all(hass.states.get(e).state != STATE_UNAVAILABLE for e in before.values())
    assert hass.states.get(next(e for e in before.values() if e.startswith("fan."))).state == "off"
    assert hass.states.get(before[P.NEW2_PM25.lower()]).state == "27"
    assert hass.states.get(before["warning"]).state == "none"
    client.set_control_value.assert_not_awaited()


@pytest.mark.parametrize(
    ("raw", "pre", "nano", "expected"),
    [
        (0, 3, 5, []),
        (49155, 20, 1, ["clean_pre_filter"]),
        (0, 0, 0, ["clean_pre_filter", "replace_nanoprotect_filter"]),
        (32782, 10, 3, ["unknown_warning"]),
        ("-16383", 1, 1, ["clean_pre_filter"]),
        ("n/a", False, None, []),
        (0, "0", 200, ["clean_pre_filter"]),
    ],
)
async def test_air_purifier_warnings(hass, setup_model, freezer, raw, pre, nano, expected):
    """Support signed and malformed reports and no bogus humidifier entity."""
    entry, _ = await setup_model(
        "AC0950",
        {
            **AC095X,
            P.NEW2_ERROR_CODE: raw,
            P.NEW2_FILTER_NANOPROTECT_PREFILTER: 30,
            P.NEW2_FILTER_NANOPROTECT: 10,
        },
    )
    found = entities(hass, entry)
    assert "humidifier_warning" not in found
    sensor_id = found["warning"]
    client = entry.runtime_data.coordinator.client
    # Do not feed malformed counter values to the existing filter entities, whose behavior is unchanged.
    if pre is False or isinstance(pre, str) or nano is None:
        ent = hass.data["sensor"].get_entity(sensor_id)
        status = {
            **AC095X,
            P.NEW2_ERROR_CODE: raw,
            P.NEW2_FILTER_NANOPROTECT_PREFILTER: pre,
            P.NEW2_FILTER_NANOPROTECT: nano,
        }
        with patch.object(type(ent), "_device_status", property(lambda _: status)):
            assert ent.extra_state_attributes["warnings"] == expected
        return
    await report(
        hass,
        client,
        {
            **AC095X,
            P.NEW2_ERROR_CODE: raw,
            P.NEW2_FILTER_NANOPROTECT_PREFILTER: pre,
            P.NEW2_FILTER_NANOPROTECT: nano,
        },
    )
    state = hass.states.get(sensor_id)
    assert state.attributes["warnings"] == expected
    assert state.attributes["error_code"] == int(raw)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).state == (expected[-1] if expected else "none")


async def test_warning_only_when_supported(hass, setup_model):
    entry, _ = await setup_model("AC0951", {**BASE, P.NEW2_POWER: 0})
    assert "warning" not in entities(hass, entry)


async def test_humidifier_warning_history_clear_and_unload(hass, setup_model, freezer):
    """Separate humidifier faults and clean up scheduled warning writes."""
    status = {
        **BASE,
        P.ERROR_CODE: 32768,
        P.FILTER_WICK: 50,
        P.FILTER_WICK_TOTAL: 100,
        P.FILTER_HEPA: 40,
        P.FILTER_HEPA_TOTAL: 100,
        P.FILTER_ACTIVE_CARBON: 0,
        P.FILTER_ACTIVE_CARBON_TYPE: "none",
    }
    entry, client = await setup_model("AC2729", status)
    found = entities(hass, entry)
    warning, humidifier = found["warning"], found["humidifier_warning"]
    assert hass.states.get(warning).state == "none"
    assert hass.states.get(humidifier).state == "water_tank_missing"
    await report(hass, client, {**status, P.ERROR_CODE: 49411, P.FILTER_HEPA: 0, P.FILTER_WICK: 0})
    assert hass.states.get(warning).state == "clean_pre_filter"
    assert hass.states.get(humidifier).state == "no_water"
    await report(hass, client, {**status, P.ERROR_CODE: 49411, P.FILTER_HEPA: 0, P.FILTER_WICK: 0})
    assert hass.states.get(warning).state == "clean_pre_filter"
    freezer.tick(timedelta(seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(warning).state == "replace_hepa_filter"
    assert hass.states.get(humidifier).state == "replace_wick"
    await report(hass, client, {**status, P.ERROR_CODE: 0, P.FILTER_HEPA: 0})
    assert hass.states.get(warning).state == "replace_hepa_filter"
    assert hass.states.get(humidifier).state == "none"
    await report(hass, client, {**status, P.ERROR_CODE: 0})
    await report(hass, client, {**status, P.ERROR_CODE: 49411, P.FILTER_HEPA: 0})
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(warning).state == STATE_UNAVAILABLE
