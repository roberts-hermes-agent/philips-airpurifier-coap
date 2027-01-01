"""Regression tests for the final hours of a Philips filter counter."""

import pytest

from custom_components.philips_airpurifier_coap import sensor
from custom_components.philips_airpurifier_coap.const import FanAttributes, PhilipsApi
from homeassistant.core import HomeAssistant


@pytest.mark.parametrize(
    ("key", "total_key", "total", "hours", "expected"),
    [
        (
            PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER,
            PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER_TOTAL,
            720,
            hours,
            percent,
        )
        for hours, percent in ((0, 0), (1, 1), (3, 1), (72, 10), (720, 100))
    ]
    + [
        (
            PhilipsApi.NEW2_FILTER_NANOPROTECT,
            PhilipsApi.NEW2_FILTER_NANOPROTECT_TOTAL,
            9600,
            hours,
            percent,
        )
        for hours, percent in ((0, 0), (1, 1), (48, 1), (960, 10), (9600, 100))
    ],
)
async def test_filter_percentage_only_hits_zero_when_due(
    hass: HomeAssistant,
    make_runtime,
    key: str,
    total_key: str,
    total: int,
    hours: int,
    expected: int,
) -> None:
    """Both counters keep their raw remaining hours and show 0% only at zero."""
    entry, runtime = make_runtime(
        model="AC0950",
        status={
            PhilipsApi.DEVICE_ID: "ABCD1234567890",
            PhilipsApi.WIFI_VERSION: "test",
            key: hours,
            total_key: total,
        },
    )
    entities: list = []
    await sensor.async_setup_entry(hass, entry, lambda result, *_: entities.extend(result))
    ent = next(e for e in entities if e.entity_description.key == key)
    assert ent.native_value == expected
    assert ent.extra_state_attributes[FanAttributes.TIME_REMAINING] == str(hours)
    assert ent.extra_state_attributes[FanAttributes.TOTAL] == total
