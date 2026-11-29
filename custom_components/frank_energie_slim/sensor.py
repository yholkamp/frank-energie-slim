from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entities import FrankSlimDescription, FrankSlimEntity

EUR = "EUR"


@dataclass(frozen=True, kw_only=True)
class FrankSlimSensorDescription(SensorEntityDescription, FrankSlimDescription):
    attrs_fn: Callable[[Any], dict | None] | None = None


def _session(key):
    return lambda snapshot: snapshot.session.get(key)


def _money(suffix, translation_key, key, **kwargs):
    return FrankSlimSensorDescription(
        key=suffix,
        suffix=suffix,
        translation_key=translation_key,
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=EUR,
        value_fn=_session(key),
        **kwargs,
    )


def _energy(suffix, translation_key, key):
    return FrankSlimSensorDescription(
        key=suffix,
        suffix=suffix,
        translation_key=translation_key,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value_fn=_session(key),
    )


def _day_value(days_ago, key):
    return lambda snapshot: (snapshot.day(days_ago) or {}).get(key)


def _month_attributes(snapshot):
    current = snapshot.month(0) or {}
    previous = snapshot.month(1) or {}
    return {
        "provisional": current.get('provisional'),
        "previous_month": previous.get('amount'),
        "previous_month_provisional": previous.get('provisional'),
    }


def _recent_days_value(snapshot):
    days = snapshot.recent_days()
    return sum(1 for day in days if not day.get('finalized')) if days else None


# The entity ids of the first six are kept from previous versions. `nettoresultaat` and
# `brutoresultaat` carry the battery result and trade result as defined by the Onbalansmarkt API,
# so existing `rest_command` payloads keep sending the right values.
SENSORS = [
    _money('epex', 'epex_correction_today', 'periodBreakdownEpexCorrection'),
    _money('frankslim', 'frank_slim_today', 'periodBreakdownFrankSlim'),
    _money('handelsresultaat', 'trading_result_today', 'periodBreakdownTradingResult'),
    _money('brutoresultaat', 'gross_result_today', 'periodBreakdownTradingResult'),
    _money('nettoresultaat', 'battery_result_today', 'periodBatteryResult'),
    _money('trading_result', 'trading_result_total', 'totalTradingResult'),
    _money('frank_result', 'total_result_today', 'periodResult'),
    _money(
        'congestion_compensation', 'congestion_compensation_today', 'periodCongestionCompensation',
        attrs_fn=lambda snapshot: {"provisional": snapshot.session.get('periodCongestionCompensationProvisional')},
    ),
    _money('savings', 'savings_today', 'periodSavings'),
    _money('bonus', 'bonus_today', 'periodBonus'),
    _money('discount_invoice', 'discount_invoice_today', 'periodBreakdownDiscountInvoice'),
    _energy('charged', 'charged_today', 'periodChargedVolume'),
    _energy('discharged', 'discharged_today', 'periodDischargedVolume'),
    FrankSlimSensorDescription(
        key='mode',
        suffix='mode',
        translation_key='battery_mode',
        value_fn=lambda snapshot: snapshot.mode,
        battery_unique_id="frank_energie_battery_{battery_id}_mode",
        total_unique_id="frank_energie_total_last_mode",
        total_object_id="total_last_mode",
    ),
    FrankSlimSensorDescription(
        key='soc',
        suffix='soc',
        translation_key='state_of_charge',
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda snapshot: snapshot.state_of_charge,
        battery_unique_id="frank_energie_battery_{battery_id}_soc",
        total_unique_id="frank_energie_average_soc",
        total_object_id="average_soc",
        total_translation_key='average_soc',
    ),
    FrankSlimSensorDescription(
        key='last_update',
        suffix='last_update',
        translation_key='last_update',
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda snapshot: snapshot.last_update,
        per_battery=False,
        total_unique_id="frank_energie_total_last_update",
        total_object_id="total_last_update",
    ),
    FrankSlimSensorDescription(
        key='grid_congestion_status',
        suffix='grid_congestion_status',
        translation_key='grid_congestion_status',
        value_fn=lambda snapshot: snapshot.grid_congestion_status,
        total=False,
    ),
    FrankSlimSensorDescription(
        key='yesterday_battery_result',
        suffix='yesterday_battery_result',
        translation_key='yesterday_battery_result',
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=EUR,
        value_fn=_day_value(1, 'batteryResult'),
        attrs_fn=lambda snapshot: snapshot.day(1),
    ),
    FrankSlimSensorDescription(
        key='yesterday_congestion_compensation',
        suffix='yesterday_congestion_compensation',
        translation_key='yesterday_congestion_compensation',
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=EUR,
        value_fn=_day_value(1, 'batteryResultCongestion'),
        attrs_fn=lambda snapshot: {"provisional": (snapshot.day(1) or {}).get('batteryResultCongestionProvisional')},
    ),
    FrankSlimSensorDescription(
        key='congestion_compensation_month',
        suffix='congestion_compensation_month',
        translation_key='congestion_compensation_month',
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=EUR,
        value_fn=lambda snapshot: (snapshot.month(0) or {}).get('amount'),
        attrs_fn=_month_attributes,
    ),
    FrankSlimSensorDescription(
        key='recent_days',
        suffix='recent_days',
        translation_key='recent_days',
        value_fn=_recent_days_value,
        attrs_fn=lambda snapshot: {"days": snapshot.recent_days()},
    ),
]


class FrankSlimSensor(FrankSlimEntity, SensorEntity):
    entity_description: FrankSlimSensorDescription
    _unrecorded_attributes = frozenset({"days"})

    @property
    def native_value(self):
        snapshot = self.snapshot
        return None if snapshot is None else self.entity_description.value_fn(snapshot)

    @property
    def extra_state_attributes(self):
        attrs_fn = self.entity_description.attrs_fn
        snapshot = self.snapshot
        if attrs_fn is None or snapshot is None:
            return None
        return attrs_fn(snapshot)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        FrankSlimSensor(coordinator, description, "sensor", battery_id)
        for battery_id in coordinator.battery_ids
        for description in SENSORS
        if description.per_battery
    ]
    entities.extend(FrankSlimSensor(coordinator, description, "sensor") for description in SENSORS if description.total)
    async_add_entities(entities)
