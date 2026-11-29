from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

TOTALS_DEVICE_INFO = {
    "identifiers": {(DOMAIN, "totals")},
    "name": "Totaal batterijen",
    "manufacturer": "Frank Energie",
}


@dataclass(frozen=True, kw_only=True)
class FrankSlimDescription:
    suffix: str
    value_fn: Callable[[Any], Any]
    per_battery: bool = True
    total: bool = True
    battery_unique_id: str = "battery_{battery_id}_{suffix}"
    battery_object_id: str = "{battery_id}_{suffix}"
    total_unique_id: str = "frank_energie_{suffix}_total"
    total_object_id: str = "{suffix}_total"
    total_translation_key: str | None = None


def battery_device_info(battery_id, details):
    smart_battery = (details or {}).get('smartBattery') or {}
    brand = smart_battery.get('brand') or 'Battery'
    return {
        "identifiers": {(DOMAIN, str(battery_id))},
        "name": f"{brand} ({battery_id})",
        "manufacturer": smart_battery.get('provider') or 'Frank Energie',
        "model": brand,
    }


class FrankSlimEntity(CoordinatorEntity):
    """An entity of one battery, or of the totals device when ``battery_id`` is None.

    Entity and unique ids follow the description's templates so ids from earlier versions are kept.
    """
    _attr_has_entity_name = True

    def __init__(self, coordinator, description, platform, battery_id=None):
        super().__init__(coordinator)
        self.entity_description = description
        self._battery_id = battery_id
        ids = {"battery_id": battery_id, "suffix": description.suffix}
        if battery_id is None:
            self._attr_translation_key = description.total_translation_key or description.translation_key
            self._attr_unique_id = description.total_unique_id.format(**ids)
            object_id = description.total_object_id.format(**ids)
            self._attr_device_info = TOTALS_DEVICE_INFO
        else:
            self._attr_unique_id = description.battery_unique_id.format(**ids)
            object_id = description.battery_object_id.format(**ids)
            self._attr_device_info = battery_device_info(battery_id, coordinator.battery_details(battery_id))
        self.entity_id = f"{platform}.frank_slim_{object_id}"

    @property
    def available(self):
        # Keep the last known values when a refresh fails, as earlier versions did.
        return self.coordinator.data is not None

    @property
    def snapshot(self):
        if self._battery_id is None:
            return self.coordinator.totals_snapshot()
        return self.coordinator.battery_snapshot(self._battery_id)
