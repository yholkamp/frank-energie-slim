import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.util import dt as dt_util

from custom_components.frank_energie_slim.const import AUTH_REQUIRED
from custom_components.frank_energie_slim.coordinator import (
    BatteryHistory,
    FrankSlimCoordinator,
    combine_days,
    combine_sessions,
    day_record,
    get_battery_mode_from_settings,
    grid_congestion_active,
    today_session,
)

FIXTURES = os.path.dirname(__file__)
NOW = datetime(2026, 11, 10, 16, 20, tzinfo=timezone.utc)


def load(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return json.load(f)


def congestion_session():
    return load('batterysession.congestion.response.json')['data']['smartBatterySession']


class TestTodaySession(unittest.TestCase):
    def test_maps_the_single_session_onto_period_fields(self):
        session = today_session(congestion_session(), "bat1")
        self.assertEqual(session['deviceId'], "cm977hwik002od0jg8d5gqec9")
        self.assertEqual(session['periodBreakdownTradingResult'], 3.1)
        self.assertEqual(session['periodBreakdownEpexCorrection'], -0.5)
        self.assertEqual(session['periodBreakdownFrankSlim'], -0.06)
        self.assertEqual(session['periodResult'], 2.96)
        self.assertEqual(session['periodSavings'], 0.25)
        self.assertEqual(session['periodChargedVolume'], 4.2)
        self.assertEqual(session['periodDischargedVolume'], 3.8)
        self.assertEqual(session['periodCongestionCompensation'], 0.42)
        self.assertTrue(session['periodCongestionCompensationProvisional'])

    def test_battery_result_is_trade_plus_savings_plus_congestion(self):
        self.assertAlmostEqual(today_session(congestion_session(), "bat1")['periodBatteryResult'], 3.77)

    def test_missing_congestion_stays_none(self):
        session = today_session({"breakdownTradingResult": 1.0, "breakdownCongestionCompensation": None}, "bat1")
        self.assertIsNone(session['periodCongestionCompensation'])
        self.assertIsNone(session['periodCongestionCompensationProvisional'])
        self.assertEqual(session['periodBatteryResult'], 1.0)
        self.assertEqual(session['deviceId'], "bat1")

    def test_no_data_means_no_values(self):
        session = today_session({}, "bat1")
        self.assertIsNone(session['periodBatteryResult'])
        self.assertIsNone(session['periodResult'])

    def test_combine_sessions(self):
        combined = combine_sessions([
            today_session({"breakdownTradingResult": 1.0, "breakdownCongestionCompensation": {"amount": 0.5, "isProvisional": False}}, "a"),
            today_session({"breakdownTradingResult": 2.0, "breakdownCongestionCompensation": {"amount": 0.25, "isProvisional": True}}, "b"),
        ])
        self.assertEqual(combined['periodBreakdownTradingResult'], 3.0)
        self.assertEqual(combined['periodCongestionCompensation'], 0.75)
        self.assertTrue(combined['periodCongestionCompensationProvisional'])
        self.assertEqual(combined['periodBatteryResult'], 3.75)
        self.assertIsNone(combined['periodChargedVolume'])


class TestGridCongestionActive(unittest.TestCase):
    def test_latest_started_quarter_decides(self):
        intervals = congestion_session()['intervals']
        self.assertFalse(grid_congestion_active(intervals, NOW))
        self.assertTrue(grid_congestion_active(intervals, datetime(2026, 11, 10, 16, 10, tzinfo=timezone.utc)))

    def test_discharge_congestion_status_counts(self):
        intervals = [{"intervalStart": "2026-11-10T16:00:00.000Z", "isCongestion": False, "status": "DISCHARGE_CONGESTION"}]
        self.assertTrue(grid_congestion_active(intervals, NOW))

    def test_future_and_empty_quarters_are_ignored(self):
        intervals = [
            {"intervalStart": "2026-11-10T16:00:00.000Z", "isCongestion": True, "status": "IDLE_PRICE"},
            {"intervalStart": "2026-11-10T16:15:00.000Z", "isCongestion": None, "status": None},
            {"intervalStart": "2026-11-10T16:30:00.000Z", "isCongestion": False, "status": "IDLE_PRICE"},
        ]
        self.assertTrue(grid_congestion_active(intervals, NOW))

    def test_unknown_without_intervals(self):
        self.assertIsNone(grid_congestion_active([], NOW))
        self.assertIsNone(grid_congestion_active(None, NOW))


class TestDayRecord(unittest.TestCase):
    def test_congestion_day(self):
        record = day_record(congestion_session())
        self.assertEqual(record['date'], '2026-11-10')
        self.assertAlmostEqual(record['batteryResult'], 3.1 + 0.25 + 0.42)
        self.assertEqual(record['batteryTradeResult'], 3.1)
        self.assertEqual(record['batteryResultCongestion'], 0.42)
        self.assertTrue(record['batteryResultCongestionProvisional'])
        self.assertEqual(record['batterySavings'], 0.25)
        self.assertEqual(record['batteryResultEpex'], -0.5)
        self.assertEqual(record['batteryResultCustom'], -0.06)
        self.assertEqual(record['batteryResultAccounting'], 2.96)
        self.assertEqual(record['chargedToday'], 4.2)
        self.assertEqual(record['dischargedToday'], 3.8)
        self.assertEqual(record['congestionQuarters'], 1)
        # Final at Frank, but the congestion compensation may still change.
        self.assertFalse(record['finalized'])

    def test_final_without_congestion_is_finalized(self):
        session = dict(congestion_session(), breakdownCongestionCompensation=None)
        record = day_record(session)
        self.assertTrue(record['finalized'])
        self.assertIsNone(record['batteryResultCongestion'])
        self.assertFalse(record['batteryResultCongestionProvisional'])

    def test_combine_days(self):
        first = day_record(congestion_session())
        second = day_record(dict(congestion_session(), breakdownCongestionCompensation={"amount": 0.1, "isProvisional": False}))
        combined = combine_days([{first['date']: first}, {second['date']: second}])['2026-11-10']
        self.assertAlmostEqual(combined['batteryResultCongestion'], 0.52)
        self.assertEqual(combined['congestionQuarters'], 2)
        self.assertEqual(combined['status'], 'COMPLETE_FINAL')
        self.assertTrue(combined['batteryResultCongestionProvisional'])
        self.assertFalse(combined['finalized'])


class TestBatteryHistory(unittest.TestCase):
    def test_needs_fetch(self):
        history = BatteryHistory()
        entry = {"date": "2026-11-10", "status": "COMPLETE_FINAL", "result": 2.96}
        self.assertTrue(history.needs_fetch("2026-11-10", entry, True, NOW))
        history.store("2026-11-10", day_record(congestion_session()), entry, NOW)
        self.assertFalse(history.needs_fetch("2026-11-10", entry, True, NOW))
        # The result changes when Frank updates the compensation.
        self.assertTrue(history.needs_fetch("2026-11-10", dict(entry, result=3.0), True, NOW))
        self.assertTrue(history.needs_fetch("2026-11-10", dict(entry, status="IN_PROGRESS"), True, NOW))
        # Once the month is settled the provisional day is refetched, at most daily.
        self.assertFalse(history.needs_fetch("2026-11-10", entry, False, NOW + timedelta(hours=1)))
        self.assertTrue(history.needs_fetch("2026-11-10", entry, False, NOW + timedelta(days=1)))

    def test_is_settled(self):
        history = BatteryHistory()
        self.assertFalse(history.is_settled(date(2026, 10, 1)))
        history.months['2026-10'] = {'amount': 1.0, 'provisional': False}
        history.month_dates['2026-10'] = {'2026-10-01'}
        self.assertFalse(history.is_settled(date(2026, 10, 1)))
        history.days['2026-10-01'] = {'finalized': True}
        self.assertTrue(history.is_settled(date(2026, 10, 1)))
        history.months['2026-10']['provisional'] = True
        self.assertFalse(history.is_settled(date(2026, 10, 1)))


class FakeClient:
    """Serves month overviews and day sessions for one battery."""

    def __init__(self, days, month_provisional=True):
        self.days = days
        self.month_provisional = month_provisional
        self.day_calls = []
        self.period_calls = []
        self.interval_requests = []
        self.auth = {"authToken": "token"}

    def login(self, username, password):
        self.auth = {"authToken": "token"}

    def get_smart_battery_sessions(self, device_id, start, end):
        self.period_calls.append((start, end))
        listed = []
        cumulative = 20.0
        for key, day in sorted(self.days.items()):
            cumulative += day['result']
            if start.isoformat() <= key <= end.isoformat():
                listed.append({"date": key, "result": day['result'], "status": day['status'], "cumulativeResult": cumulative})
        return {"data": {"smartBatterySessions": {
            "deviceId": device_id,
            "periodBreakdownTradingResult": 1.0,
            "periodBreakdownCongestionCompensation": {"amount": 0.42, "isProvisional": self.month_provisional},
            "sessions": listed,
        }}}

    def get_smart_battery_session(self, device_id, day, include_intervals=True):
        key = day.isoformat()
        self.day_calls.append(key)
        self.interval_requests.append(include_intervals)
        session = dict(congestion_session(), date=key, deviceId=device_id, **self.days.get(key, {}))
        if not include_intervals:
            session.pop('intervals')
        return {"data": {"smartBatterySession": session}}

    def get_smart_battery_details(self, device_id):
        return {"data": {"smartBattery": {"brand": "Sessy", "settings": {"congestionSteeringEnabled": True}},
                         "smartBatterySummary": {"gridCongestionStatus": "ACTIVE", "lastKnownStateOfCharge": 50,
                                                 "lastUpdate": "2026-11-10T16:15:00.000Z"}}}


def make_coordinator(client):
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda func, *args: func(*args))
    entry = MagicMock()
    entry.data = {"username": "user", "password": "pass"}
    coordinator = FrankSlimCoordinator(hass, entry, client)
    coordinator.battery_ids = ["bat1"]
    coordinator.async_update_listeners = MagicMock()
    return coordinator


@patch.object(dt_util, 'utcnow', lambda: NOW)
@patch.object(dt_util, 'now', lambda *args: NOW)
class TestCoordinator(unittest.IsolatedAsyncioTestCase):
    def days(self):
        return {
            "2026-10-30": {"result": 1.0, "status": "COMPLETE_FINAL"},
            "2026-10-31": {"result": 2.0, "status": "COMPLETE_FINAL"},
            "2026-11-09": {"result": 3.0, "status": "COMPLETE_FINAL"},
            "2026-11-10": {"result": 0.5, "status": "IN_PROGRESS"},
        }

    async def test_history_fetches_each_past_day_once(self):
        client = FakeClient(self.days())
        coordinator = make_coordinator(client)
        await coordinator.async_refresh_history()
        self.assertEqual(client.day_calls, ["2026-10-30", "2026-10-31", "2026-11-09"])
        self.assertEqual(client.period_calls, [(date(2026, 10, 1), date(2026, 10, 31)), (date(2026, 11, 1), date(2026, 11, 10))])
        history = coordinator.history["bat1"]
        self.assertEqual(sorted(history.days), ["2026-10-30", "2026-10-31", "2026-11-09"])
        self.assertEqual(history.months['2026-11'], {'amount': 0.42, 'provisional': True})

        client.day_calls.clear()
        await coordinator.async_refresh_history()
        self.assertEqual(client.day_calls, [])

        client.days["2026-11-09"]["result"] = 3.5
        await coordinator.async_refresh_history()
        self.assertEqual(client.day_calls, ["2026-11-09"])
        coordinator.async_update_listeners.assert_called()

    async def test_settled_previous_month_is_no_longer_queried(self):
        client = FakeClient(self.days(), month_provisional=False)
        client.days["2026-10-30"]["breakdownCongestionCompensation"] = {"amount": 0.1, "isProvisional": False}
        client.days["2026-10-31"]["breakdownCongestionCompensation"] = None
        coordinator = make_coordinator(client)
        await coordinator.async_refresh_history()
        client.period_calls.clear()
        await coordinator.async_refresh_history()
        self.assertEqual(client.period_calls, [(date(2026, 11, 1), date(2026, 11, 10))])

    async def test_update_and_snapshots(self):
        client = FakeClient(self.days())
        coordinator = make_coordinator(client)
        coordinator.data = await coordinator._async_update_data()
        await coordinator.async_refresh_history()

        snapshot = coordinator.battery_snapshot("bat1")
        self.assertFalse(snapshot.grid_congestion_active)
        self.assertTrue(snapshot.congestion_steering_enabled)
        self.assertEqual(snapshot.grid_congestion_status, "ACTIVE")
        self.assertEqual(snapshot.last_update, datetime(2026, 11, 10, 16, 15, tzinfo=timezone.utc))
        self.assertEqual(snapshot.day(1)['date'], "2026-11-09")
        self.assertEqual(snapshot.month(0)['amount'], 0.42)
        self.assertEqual([d['date'] for d in snapshot.recent_days()], ["2026-11-09", "2026-10-31", "2026-10-30"])

        totals = coordinator.totals_snapshot()
        self.assertEqual(totals.state_of_charge, 50)
        self.assertFalse(totals.grid_congestion_active)
        self.assertEqual(totals.day(1)['batteryResultCongestion'], 0.42)

    async def test_five_minute_refresh_makes_two_calls_and_requests_quarters_once_per_quarter(self):
        client = FakeClient(self.days())
        client.get_smart_battery_details = MagicMock(wraps=client.get_smart_battery_details)
        coordinator = make_coordinator(client)
        moments = [NOW, NOW + timedelta(minutes=5), NOW + timedelta(minutes=10)]
        for moment in moments:
            with patch.object(dt_util, 'utcnow', lambda moment=moment: moment):
                coordinator.data = await coordinator._async_update_data()
        self.assertEqual(client.get_smart_battery_details.call_count, 3)
        self.assertEqual(client.period_calls, [])
        # 16:20 and 16:25 share a quarter, 16:30 starts a new one.
        self.assertEqual(client.interval_requests, [True, False, True])
        self.assertFalse(coordinator.data["bat1"].grid_congestion_active)

    async def test_congestion_flag_is_kept_between_quarter_requests(self):
        client = FakeClient(self.days())
        coordinator = make_coordinator(client)
        with patch.object(dt_util, 'utcnow', lambda: datetime(2026, 11, 10, 16, 10, tzinfo=timezone.utc)):
            coordinator.data = await coordinator._async_update_data()
            self.assertTrue(coordinator.data["bat1"].grid_congestion_active)
            coordinator.data = await coordinator._async_update_data()
        self.assertEqual(client.interval_requests, [True, False])
        self.assertTrue(coordinator.data["bat1"].grid_congestion_active)

    async def test_trading_result_total_adds_today_to_the_cumulative_of_yesterday(self):
        client = FakeClient(self.days())
        coordinator = make_coordinator(client)
        coordinator.data = await coordinator._async_update_data()
        self.assertIsNone(coordinator.battery_snapshot("bat1").session.get('totalTradingResult'))
        await coordinator.async_refresh_history()
        # 20 + the results up to and including 2026-11-09 (6.0), plus today's result of 0.5.
        self.assertAlmostEqual(coordinator.battery_snapshot("bat1").session['totalTradingResult'], 26.5)
        self.assertEqual(coordinator.history["bat1"].cumulative, ("2026-11-09", 26.0))

    async def test_reauthenticates_once_on_expired_token(self):
        client = FakeClient(self.days())
        calls = []

        def details(device_id):
            calls.append(device_id)
            if len(calls) == 1:
                raise Exception(AUTH_REQUIRED)
            return FakeClient.get_smart_battery_details(client, device_id)

        client.get_smart_battery_details = details
        client.login = MagicMock()
        coordinator = make_coordinator(client)
        data = await coordinator._async_update_data()
        client.login.assert_called_once_with("user", "pass")
        self.assertEqual(len(calls), 2)
        self.assertIn("bat1", data)


class TestBatteryModeHelper(unittest.TestCase):
    def test_imbalance_aggressive(self):
        settings = {'batteryMode': 'IMBALANCE_TRADING', 'imbalanceTradingStrategy': 'AGGRESSIVE', 'selfConsumptionTradingThresholdPrice': None}
        self.assertEqual(get_battery_mode_from_settings(settings), 'imbalance_aggressive')

    def test_imbalance_non_aggressive(self):
        settings = {'batteryMode': 'IMBALANCE_TRADING', 'imbalanceTradingStrategy': 'CONSERVATIVE', 'selfConsumptionTradingThresholdPrice': None}
        self.assertEqual(get_battery_mode_from_settings(settings), 'imbalance')

    def test_self_consumption_plus(self):
        settings = {'batteryMode': 'SOMETHING_ELSE', 'imbalanceTradingStrategy': 'AGGRESSIVE', 'selfConsumptionTradingThresholdPrice': 0.05}
        self.assertEqual(get_battery_mode_from_settings(settings), 'self_consumption_plus')

    def test_self_consumption_zero_threshold(self):
        # A threshold of 0 is still a configured value (not None) → enabled
        settings = {'batteryMode': 'SOMETHING_ELSE', 'imbalanceTradingStrategy': 'AGGRESSIVE', 'selfConsumptionTradingThresholdPrice': 0}
        self.assertEqual(get_battery_mode_from_settings(settings), 'self_consumption_plus')

    def test_fallback(self):
        settings = {'batteryMode': 'SOMETHING_ELSE', 'imbalanceTradingStrategy': 'AGGRESSIVE', 'selfConsumptionTradingThresholdPrice': None}
        self.assertEqual(get_battery_mode_from_settings(settings), 'something_else')


if __name__ == "__main__":
    unittest.main()
