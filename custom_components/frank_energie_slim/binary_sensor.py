from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entities import FrankSlimDescription, FrankSlimEntity


@dataclass(frozen=True, kw_only=True)
class FrankSlimBinarySensorDescription(BinarySensorEntityDescription, FrankSlimDescription):
    pass


BINARY_SENSORS = [
    FrankSlimBinarySensorDescription(
        key='grid_congestion_active',
        suffix='grid_congestion_active',
        translation_key='grid_congestion_active',
        value_fn=lambda snapshot: snapshot.grid_congestion_active,
    ),
    FrankSlimBinarySensorDescription(
        key='congestion_steering_enabled',
        suffix='congestion_steering_enabled',
        translation_key='congestion_steering_enabled',
        value_fn=lambda snapshot: snapshot.congestion_steering_enabled,
        total=False,
    ),
]


class FrankSlimBinarySensor(FrankSlimEntity, BinarySensorEntity):
    entity_description: FrankSlimBinarySensorDescription

    @property
    def is_on(self):
        snapshot = self.snapshot
        return None if snapshot is None else self.entity_description.value_fn(snapshot)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        FrankSlimBinarySensor(coordinator, description, "binary_sensor", battery_id)
        for battery_id in coordinator.battery_ids
        for description in BINARY_SENSORS
        if description.per_battery
    ]
    entities.extend(
        FrankSlimBinarySensor(coordinator, description, "binary_sensor")
        for description in BINARY_SENSORS
        if description.total
    )
    async_add_entities(entities)
