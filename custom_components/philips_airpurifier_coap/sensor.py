"""Philips Air Purifier & Humidifier sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
import logging
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
import homeassistant.const as _ha_const
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import StateType

from .const import ICON, FanAttributes, PhilipsApi
from .devices import PhilipsEntity, collect_class_attribute, model_to_class

# CONCENTRATION_MICROGRAMS_PER_CUBIC_METER is deprecated since HA 2026.8
# (removal planned for 2027.8) in favour of UnitOfDensity, which only exists
# since HA 2026.7 — fall back for the supported 2025.12–2026.6 range. Both
# spell the identical unit string, so recorded statistics are unaffected.
_MICROGRAMS_PER_CUBIC_METER: str = (
    _ha_const.UnitOfDensity.MICROGRAMS_PER_CUBIC_METER
    if hasattr(_ha_const, "UnitOfDensity")
    else _ha_const.CONCENTRATION_MICROGRAMS_PER_CUBIC_METER
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .config_entry_data import ConfigEntryData
    from .const import PhilipsConfigEntry

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

# Icon-by-value tables for the filter sensors. The regular sensors use the
# native range-based icons in icons.json (HA 2025.6+) instead, but the filter
# sensors cannot: FILTER_PRE and FILTER_NANOPROTECT_CLEAN share the
# "pre_filter" translation key (frozen — it is part of their unique_id) with
# two different icon tables, and icons.json only allows one entry per key.
IconMap = tuple[tuple[float, str], ...]


def _icon_from_map(value: Any, icon_map: IconMap | None) -> str | None:
    """Pick the icon for ``value`` from an ascending (level, icon) map."""
    if not icon_map:
        return None
    icon = icon_map[0][1]
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return icon
    for level, level_icon in icon_map:
        if numeric >= level:
            icon = level_icon
    return icon


@dataclass(frozen=True, kw_only=True)
class PhilipsSensorEntityDescription(SensorEntityDescription):
    """Describe a Philips sensor entity."""

    value_fn: Callable[[Any, dict[str, Any]], StateType] | None = None


@dataclass(frozen=True, kw_only=True)
class PhilipsFilterEntityDescription(SensorEntityDescription):
    """Describe a Philips filter sensor entity."""

    icon_map: IconMap | None = None
    total_key: str = ""
    type_key: str = ""


SENSOR_TYPES: tuple[PhilipsSensorEntityDescription, ...] = (
    PhilipsSensorEntityDescription(
        key=PhilipsApi.INDOOR_ALLERGEN_INDEX,
        translation_key=FanAttributes.INDOOR_ALLERGEN_INDEX,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW_INDOOR_ALLERGEN_INDEX,
        translation_key=FanAttributes.INDOOR_ALLERGEN_INDEX,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_INDOOR_ALLERGEN_INDEX,
        translation_key=FanAttributes.INDOOR_ALLERGEN_INDEX,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.PM25,
        device_class=SensorDeviceClass.PM25,
        translation_key=FanAttributes.PM25,
        native_unit_of_measurement=_MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW_PM25,
        device_class=SensorDeviceClass.PM25,
        translation_key=FanAttributes.PM25,
        native_unit_of_measurement=_MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_PM25,
        device_class=SensorDeviceClass.PM25,
        translation_key=FanAttributes.PM25,
        native_unit_of_measurement=_MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_GAS,
        translation_key=FanAttributes.GAS,
        native_unit_of_measurement="L",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW_GAS,
        translation_key=FanAttributes.GAS,
        native_unit_of_measurement="L",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.TOTAL_VOLATILE_ORGANIC_COMPOUNDS,
        translation_key=FanAttributes.TOTAL_VOLATILE_ORGANIC_COMPOUNDS,
        native_unit_of_measurement="L",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.HUMIDITY,
        device_class=SensorDeviceClass.HUMIDITY,
        translation_key=FanAttributes.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        native_unit_of_measurement=PERCENTAGE,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_HUMIDITY,
        device_class=SensorDeviceClass.HUMIDITY,
        translation_key=FanAttributes.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        native_unit_of_measurement=PERCENTAGE,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW_HUMIDITY,
        device_class=SensorDeviceClass.HUMIDITY,
        translation_key=FanAttributes.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        native_unit_of_measurement=PERCENTAGE,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_REMAINING_TIME,
        device_class=SensorDeviceClass.DURATION,
        translation_key=FanAttributes.TIME_REMAINING,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        native_unit_of_measurement=UnitOfTime.MINUTES,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        translation_key=FanAttributes.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW2_TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        translation_key=FanAttributes.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda value, _: value / 10,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.NEW_TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        translation_key=FanAttributes.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.WATER_LEVEL,
        translation_key=FanAttributes.WATER_LEVEL,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda value, status: (
            0 if status.get(PhilipsApi.ERROR_CODE) in (32768, 49408) else value
        ),
    ),
    PhilipsSensorEntityDescription(
        key=PhilipsApi.RSSI,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        translation_key=FanAttributes.RSSI,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


FILTER_TYPES: tuple[PhilipsFilterEntityDescription, ...] = (
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_PRE,
        translation_key=FanAttributes.FILTER_PRE,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (72, "mdi:dots-grid")),
        total_key=PhilipsApi.FILTER_PRE_TOTAL,
        type_key=PhilipsApi.FILTER_PRE_TYPE,
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_HEPA,
        translation_key=FanAttributes.FILTER_HEPA,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (72, "mdi:dots-grid")),
        total_key=PhilipsApi.FILTER_HEPA_TOTAL,
        type_key=PhilipsApi.FILTER_HEPA_TYPE,
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_ACTIVE_CARBON,
        translation_key=FanAttributes.FILTER_ACTIVE_CARBON,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (72, "mdi:dots-grid")),
        total_key=PhilipsApi.FILTER_ACTIVE_CARBON_TOTAL,
        type_key=PhilipsApi.FILTER_ACTIVE_CARBON_TYPE,
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_WICK,
        translation_key=FanAttributes.FILTER_WICK,
        icon_map=((0, ICON.PREFILTER_WICK_CLEANING), (72, "mdi:dots-grid")),
        total_key=PhilipsApi.FILTER_WICK_TOTAL,
        type_key=PhilipsApi.FILTER_WICK_TYPE,
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_NANOPROTECT,
        translation_key=FanAttributes.FILTER_NANOPROTECT,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.FILTER_NANOPROTECT_TOTAL,
        type_key=PhilipsApi.FILTER_NANOPROTECT_TYPE,
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.FILTER_NANOPROTECT_PREFILTER,
        translation_key=FanAttributes.FILTER_NANOPROTECT_CLEAN,
        icon_map=((0, ICON.PREFILTER_CLEANING), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.FILTER_NANOPROTECT_CLEAN_TOTAL,
        type_key="",
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.NEW2_FILTER_NANOPROTECT,
        translation_key=FanAttributes.FILTER_NANOPROTECT,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.NEW2_FILTER_NANOPROTECT_TOTAL,
        type_key="",
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER,
        translation_key=FanAttributes.FILTER_NANOPROTECT_CLEAN,
        icon_map=((0, ICON.PREFILTER_CLEANING), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.NEW2_FILTER_NANOPROTECT_PREFILTER_TOTAL,
        type_key="",
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.NEW2_FILTER_ACTIVE_CARBON,
        translation_key=FanAttributes.FILTER_ACTIVE_CARBON,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.NEW2_FILTER_ACTIVE_CARBON_TOTAL,
        type_key="",
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.NEW2_FILTER_WICK,
        translation_key=FanAttributes.FILTER_WICK,
        icon_map=((0, ICON.PREFILTER_WICK_CLEANING), (10, ICON.NANOPROTECT_FILTER)),
        total_key=PhilipsApi.NEW2_FILTER_WICK_TOTAL,
        type_key="",
    ),
    PhilipsFilterEntityDescription(
        key=PhilipsApi.NEW_FILTER_ACTIVE_CARBON,
        translation_key=FanAttributes.FILTER_ACTIVE_CARBON,
        icon_map=((0, ICON.FILTER_REPLACEMENT), (72, "mdi:dots-grid")),
        total_key=PhilipsApi.NEW_FILTER_ACTIVE_CARBON_TOTAL,
        type_key="",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PhilipsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor platform."""
    config_entry_data = entry.runtime_data
    model = config_entry_data.device_information.model
    status = config_entry_data.latest_status or {}

    model_class = model_to_class.get(model)
    unavailable_sensors = []
    unavailable_filters = []
    if model_class:
        unavailable_sensors = collect_class_attribute(model_class, "UNAVAILABLE_SENSORS")
        unavailable_filters = collect_class_attribute(model_class, "UNAVAILABLE_FILTERS")

    entities: list[SensorEntity] = [
        PhilipsSensor(hass, entry, config_entry_data, description)
        for description in SENSOR_TYPES
        if description.key in status and description.key not in unavailable_sensors
    ]
    filters = [
        description
        for description in FILTER_TYPES
        if description.key in status and description.key not in unavailable_filters
    ]
    entities.extend(PhilipsFilterSensor(hass, entry, config_entry_data, desc) for desc in filters)
    warning_filters = [desc for desc in filters if status.get(desc.type_key) != "none"]
    if warning_filters or any(key in status for key in ERROR_CODES):
        entities.append(
            PhilipsWarningSensor(hass, entry, config_entry_data, WARNING, warning_filters)
        )
    if model_class and collect_class_attribute(model_class, "AVAILABLE_HUMIDIFIERS"):
        entities.append(
            PhilipsWarningSensor(
                hass, entry, config_entry_data, HUMIDIFIER_WARNING, warning_filters
            )
        )

    async_add_entities(entities)


class PhilipsSensor(PhilipsEntity, SensorEntity):
    """Define a Philips AirPurifier sensor."""

    entity_description: PhilipsSensorEntityDescription

    def __init__(
        self,
        hass: HomeAssistant,
        config: ConfigEntry,
        config_entry_data: ConfigEntryData,
        description: PhilipsSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(hass, config, config_entry_data)
        self.entity_description = description

        model = config_entry_data.device_information.model
        device_id = config_entry_data.device_information.device_id
        self._attr_unique_id = f"{model}-{device_id}-{description.key.lower()}"

    @property
    def native_value(self) -> StateType:
        """Return the native value of the sensor."""
        value = self._device_status.get(self.entity_description.key)
        if value is None:
            return None
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(value, self._device_status)
        # The device reports sentinel values when a reading is unavailable.
        # Reverse-engineered from the Philips Air+ app (PHAirReading): tvoc
        # uses 255, every other reading uses 65535. Unlike the app we keep 0
        # as a valid reading (a clean-air PM2.5 of 0 is legitimate).
        if isinstance(value, int) and value in (255, 65535):
            return None
        return cast(StateType, value)


class PhilipsFilterSensor(PhilipsEntity, SensorEntity):
    """Define a Philips AirPurifier filter sensor."""

    entity_description: PhilipsFilterEntityDescription
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self,
        hass: HomeAssistant,
        config: ConfigEntry,
        config_entry_data: ConfigEntryData,
        description: PhilipsFilterEntityDescription,
    ) -> None:
        """Initialize the filter sensor."""
        super().__init__(hass, config, config_entry_data)
        self.entity_description = description

        self._value_key = description.key
        self._total_key = description.total_key
        self._type_key = description.type_key

        if self._has_total:
            self._attr_native_unit_of_measurement = PERCENTAGE
        else:
            self._attr_native_unit_of_measurement = UnitOfTime.HOURS

        model = config_entry_data.device_information.model
        device_id = config_entry_data.device_information.device_id
        self._attr_unique_id = f"{model}-{device_id}-{description.translation_key}"

    @property
    def native_value(self) -> StateType:
        """Return the native value of the filter sensor."""
        if self._has_total:
            return self._percentage
        return self._time_remaining

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the extra state attributes of the filter sensor."""
        attrs: dict[str, Any] = {}
        if self._type_key and self._type_key in self._device_status:
            attrs[FanAttributes.TYPE] = self._device_status[self._type_key]
        if self._has_total:
            attrs[FanAttributes.TOTAL] = self._total
            attrs[FanAttributes.TIME_REMAINING] = self._time_remaining
        return attrs

    @property
    def _has_total(self) -> bool:
        return self._total_key in self._device_status

    @property
    def _percentage(self) -> float:
        remaining = self._value
        percentage = round(100.0 * remaining / self._total)
        # A filter is only due at zero hours, not when the last hours round to zero.
        return 1 if percentage == 0 and remaining > 0 else percentage

    @property
    def _time_remaining(self) -> str:
        return str(round(timedelta(hours=self._value) / timedelta(hours=1)))

    @property
    def _value(self) -> int:
        return cast(int, self._device_status[self._value_key])

    @property
    def _total(self) -> int:
        return cast(int, self._device_status[self._total_key])

    @property
    def icon(self) -> str | None:
        """Return the icon of the filter sensor."""
        return _icon_from_map(self.native_value, self.entity_description.icon_map)


class DeviceWarning(StrEnum):
    """A decoded warning from a Philips device."""

    UNKNOWN = "unknown_warning"
    CLEAN_PRE_FILTER = "clean_pre_filter"
    REPLACE_ACTIVE_CARBON = "replace_active_carbon_filter"
    REPLACE_HEPA = "replace_hepa_filter"
    REPLACE_NANOPROTECT = "replace_nanoprotect_filter"
    NO_WATER = "no_water"
    WATER_TANK_MISSING = "water_tank_missing"
    REPLACE_WICK = "replace_wick"


WARNING = "warning"
HUMIDIFIER_WARNING = "humidifier_warning"
NO_WARNING = "none"
ERROR_CODES = (PhilipsApi.ERROR_CODE, PhilipsApi.NEW_ERROR_CODE, PhilipsApi.NEW2_ERROR_CODE)
WARNING_TYPES = {
    WARNING: (
        DeviceWarning.UNKNOWN,
        DeviceWarning.CLEAN_PRE_FILTER,
        DeviceWarning.REPLACE_ACTIVE_CARBON,
        DeviceWarning.REPLACE_HEPA,
        DeviceWarning.REPLACE_NANOPROTECT,
    ),
    HUMIDIFIER_WARNING: (
        DeviceWarning.NO_WATER,
        DeviceWarning.WATER_TANK_MISSING,
        DeviceWarning.REPLACE_WICK,
    ),
}
FILTER_WARNINGS = {
    str(FanAttributes.FILTER_PRE): DeviceWarning.CLEAN_PRE_FILTER,
    str(FanAttributes.FILTER_ACTIVE_CARBON): DeviceWarning.REPLACE_ACTIVE_CARBON,
    str(FanAttributes.FILTER_HEPA): DeviceWarning.REPLACE_HEPA,
    str(FanAttributes.FILTER_NANOPROTECT): DeviceWarning.REPLACE_NANOPROTECT,
    str(FanAttributes.FILTER_WICK): DeviceWarning.REPLACE_WICK,
}


def _warning_int(value: Any) -> int | None:
    """Accept integer status fields, not bools, floats or invalid sentinels."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


class PhilipsWarningSensor(PhilipsEntity, SensorEntity):
    """Show the most recent warning and expose all current warnings."""

    entity_description: SensorEntityDescription
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        hass: HomeAssistant,
        config: ConfigEntry,
        config_entry_data: ConfigEntryData,
        kind: str,
        filters: list[PhilipsFilterEntityDescription],
    ) -> None:
        """Set up a diagnostic Enum sensor without replacing existing entities."""
        super().__init__(hass, config, config_entry_data)
        device = config_entry_data.device_information
        self.entity_description = SensorEntityDescription(key=kind, translation_key=kind)
        self._attr_unique_id = f"{device.model}-{device.device_id}-{kind}"
        self._possible = WARNING_TYPES[kind]
        self._attr_options = [NO_WARNING, *self._possible]
        self._filters = filters
        self._warnings: list[DeviceWarning] = []
        self._cancel_next: CALLBACK_TYPE | None = None

    @property
    def native_value(self) -> str:
        """Return the latest warning that is still active."""
        return self._warnings[-1] if self._warnings else NO_WARNING

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the active warnings and raw signed error code."""
        return {"warnings": self._current_warnings(), FanAttributes.ERROR_CODE: self._error_code}

    @property
    def _error_code(self) -> int | None:
        status = self._device_status
        return _warning_int(next((status[key] for key in ERROR_CODES if key in status), 0))

    def _current_warnings(self) -> list[DeviceWarning]:
        status = self._device_status
        warnings = {
            FILTER_WARNINGS[str(desc.translation_key)]
            for desc in self._filters
            if status.get(desc.type_key) != "none" and _warning_int(status.get(desc.key)) == 0
        }
        code = (self._error_code or 0) & 0xFFFF  # Newer models use a signed field.
        if code == 0x8000:
            warnings.add(DeviceWarning.WATER_TANK_MISSING)
        if code & 0x0001:
            warnings.add(DeviceWarning.CLEAN_PRE_FILTER)
        if code & 0x0100:
            warnings.add(DeviceWarning.NO_WATER)
        if code & ~(0xC0C2 | 0x0001 | 0x0100):
            warnings.add(DeviceWarning.UNKNOWN)
        return [warning for warning in self._possible if warning in warnings]

    async def async_added_to_hass(self) -> None:
        """Initialize warning history only from a live status, if we have one."""
        await super().async_added_to_hass()
        self._update_warnings()

    async def async_will_remove_from_hass(self) -> None:
        """Cancel any pending state writes before unloading the entity."""
        self._cancel_warning_timer()
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_warnings()
        super()._handle_coordinator_update()

    @callback
    def _cancel_warning_timer(self) -> None:
        if self._cancel_next is not None:
            self._cancel_next()
            self._cancel_next = None

    @callback
    def _register_next(self, _now: datetime) -> None:
        self._cancel_next = None
        self._update_warnings()
        self.async_write_ha_state()

    @callback
    def _update_warnings(self) -> None:
        if not self.available:
            self._cancel_warning_timer()
            self._warnings.clear()
            return
        current = self._current_warnings()
        self._warnings = [warning for warning in self._warnings if warning in current]
        new = [warning for warning in current if warning not in self._warnings]
        if new and self._cancel_next is None:
            self._warnings.append(new[0])
            if len(new) > 1:
                self._cancel_next = async_call_later(self.hass, 1, self._register_next)
