import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from homeassistant.util import dt as dt_util

from custom_components.frank_energie_slim.binary_sensor import BINARY_SENSORS, FrankSlimBinarySensor
from custom_components.frank_energie_slim.sensor import SENSORS, FrankSlimSensor
from tests.test_coordinator import NOW, FakeClient, make_coordinator


def by_suffix(descriptions, suffix):
    return next(d for d in descriptions if d.suffix == suffix)


@patch.object(dt_util, 'utcnow', lambda: NOW)
@patch.object(dt_util, 'now', lambda *args: NOW)
class TestEntities(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = FakeClient({
            "2026-11-09": {"result": 3.0, "status": "COMPLETE_FINAL"},
        })
        session = {
            "periodBreakdownEpexCorrection": -0.5,
            "periodBreakdownFrankSlim": -0.06,
            "periodBreakdownTradingResult": 3.1,
            "periodResult": 2.96,
            "periodSavings": 0,
            "periodChargedVolume": 4.2,
            "periodDischargedVolume": 3.8,
            "periodBreakdownCongestionCompensation": {"amount": 0.42, "isProvisional": True},
            "sessions": [{"cumulativeResult": 22.3, "date": "2026-11-10", "result": 2.96}],
        }
        original = client.get_smart_battery_sessions

        def sessions(device_id, start, end):
            if start == end:
                return {"data": {"smartBatterySessions": dict(session, deviceId=device_id)}}
            return original(device_id, start, end)

        client.get_smart_battery_sessions = sessions
        self.coordinator = make_coordinator(client)
        self.coordinator.data = await self.coordinator._async_update_data()
        await self.coordinator.async_refresh_history()

    def sensor(self, suffix, battery_id="bat1"):
        return FrankSlimSensor(self.coordinator, by_suffix(SENSORS, suffix), "sensor", battery_id)

    def test_legacy_ids_are_kept(self):
        expected = {
            ('epex', 'bat1'): ("battery_bat1_epex", "sensor.frank_slim_bat1_epex"),
            ('nettoresultaat', 'bat1'): ("battery_bat1_nettoresultaat", "sensor.frank_slim_bat1_nettoresultaat"),
            ('trading_result', 'bat1'): ("battery_bat1_trading_result", "sensor.frank_slim_bat1_trading_result"),
            ('mode', 'bat1'): ("frank_energie_battery_bat1_mode", "sensor.frank_slim_bat1_mode"),
            ('soc', 'bat1'): ("frank_energie_battery_bat1_soc", "sensor.frank_slim_bat1_soc"),
            ('brutoresultaat', None): ("frank_energie_brutoresultaat_total", "sensor.frank_slim_brutoresultaat_total"),
            ('mode', None): ("frank_energie_total_last_mode", "sensor.frank_slim_total_last_mode"),
            ('soc', None): ("frank_energie_average_soc", "sensor.frank_slim_average_soc"),
            ('last_update', None): ("frank_energie_total_last_update", "sensor.frank_slim_total_last_update"),
        }
        for (suffix, battery_id), (unique_id, entity_id) in expected.items():
            sensor = self.sensor(suffix, battery_id)
            self.assertEqual(sensor.unique_id, unique_id)
            self.assertEqual(sensor.entity_id, entity_id)

    def test_translation_keys(self):
        self.assertEqual(self.sensor('epex').translation_key, 'epex_correction_today')
        self.assertEqual(self.sensor('soc').translation_key, 'state_of_charge')
        self.assertEqual(self.sensor('soc', None).translation_key, 'average_soc')

    def test_payload_sensors_follow_the_onbalansmarkt_api(self):
        # Existing rest_command payloads send nettoresultaat as batteryResult and brutoresultaat
        # as batteryResultImbalance, so those carry trade + savings + congestion and the trade result.
        self.assertAlmostEqual(self.sensor('nettoresultaat').native_value, 3.52)
        self.assertAlmostEqual(self.sensor('nettoresultaat', None).native_value, 3.52)
        self.assertEqual(self.sensor('brutoresultaat').native_value, 3.1)
        self.assertEqual(self.sensor('brutoresultaat', None).native_value, 3.1)
        self.assertEqual(self.sensor('frank_result').native_value, 2.96)
        self.assertEqual(self.sensor('frank_result', None).unique_id, "frank_energie_frank_result_total")

    def test_today_values(self):
        self.assertEqual(self.sensor('congestion_compensation').native_value, 0.42)
        self.assertEqual(self.sensor('congestion_compensation').extra_state_attributes, {"provisional": True})
        self.assertEqual(self.sensor('charged').native_value, 4.2)
        self.assertEqual(self.sensor('charged').native_unit_of_measurement, "kWh")
        self.assertEqual(self.sensor('trading_result').native_value, 22.3)
        self.assertEqual(self.sensor('grid_congestion_status').native_value, "ACTIVE")
        self.assertEqual(self.sensor('nettoresultaat').native_unit_of_measurement, "EUR")

    def test_totals(self):
        self.assertEqual(self.sensor('soc', None).native_value, 50)
        self.assertEqual(self.sensor('last_update', None).native_value, datetime(2026, 11, 10, 16, 15, tzinfo=timezone.utc))
        self.assertEqual(self.sensor('last_update', None).device_info["name"], "Totaal batterijen")

    def test_history_values(self):
        yesterday = self.sensor('yesterday_battery_result')
        self.assertAlmostEqual(yesterday.native_value, 3.1 + 0.25 + 0.42)
        self.assertEqual(yesterday.extra_state_attributes['date'], "2026-11-09")
        self.assertEqual(self.sensor('yesterday_congestion_compensation').native_value, 0.42)
        month = self.sensor('congestion_compensation_month')
        self.assertEqual(month.native_value, 0.42)
        self.assertTrue(month.extra_state_attributes['provisional'])
        recent = self.sensor('recent_days')
        self.assertEqual(recent.native_value, 1)
        self.assertEqual([d['date'] for d in recent.extra_state_attributes['days']], ["2026-11-09"])
        self.assertIn("days", recent._unrecorded_attributes)

    def test_binary_sensors(self):
        active = FrankSlimBinarySensor(self.coordinator, by_suffix(BINARY_SENSORS, 'grid_congestion_active'), "binary_sensor", "bat1")
        self.assertEqual(active.entity_id, "binary_sensor.frank_slim_bat1_grid_congestion_active")
        self.assertFalse(active.is_on)
        total = FrankSlimBinarySensor(self.coordinator, by_suffix(BINARY_SENSORS, 'grid_congestion_active'), "binary_sensor")
        self.assertEqual(total.entity_id, "binary_sensor.frank_slim_grid_congestion_active_total")
        steering = FrankSlimBinarySensor(self.coordinator, by_suffix(BINARY_SENSORS, 'congestion_steering_enabled'), "binary_sensor", "bat1")
        self.assertTrue(steering.is_on)
        self.assertIn("Sessy", steering.device_info["name"])

    def test_entities_without_data(self):
        self.coordinator.data = None
        self.assertFalse(self.sensor('epex').available)
        self.assertIsNone(self.sensor('epex').native_value)


if __name__ == "__main__":
    unittest.main()
