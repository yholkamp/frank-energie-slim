import asyncio
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    AUTH_REQUIRED,
    DOMAIN,
    STATUS_DISCHARGE_CONGESTION,
    STATUS_FINAL,
    UPDATE_INTERVAL,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)

# Numeric fields of a (today) period session that are summed on the totals device.
SESSION_SUM_KEYS = [
    'periodBreakdownEpexCorrection',
    'periodBreakdownFrankSlim',
    'periodBreakdownTradingResult',
    'periodResult',
    'totalTradingResult',
    'periodBatteryResult',
    'periodCongestionCompensation',
    'periodSavings',
    'periodBonus',
    'periodBreakdownDiscountInvoice',
    'periodChargedVolume',
    'periodDischargedVolume',
]

# Numeric fields of a day record that are summed on the totals device.
DAY_SUM_KEYS = [
    'batteryResult',
    'batteryTradeResult',
    'batteryResultCongestion',
    'batterySavings',
    'batteryResultEpex',
    'batteryResultCustom',
    'batteryResultAccounting',
    'bonus',
    'discountInvoice',
    'chargedToday',
    'dischargedToday',
    'congestionQuarters',
]


def sum_or_none(values):
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def any_or_none(values):
    present = [v for v in values if v is not None]
    return any(present) if present else None


def battery_result(trading, savings, congestion):
    """Battery result as defined by the Mijnbatterij API: trade + savings + congestion reward."""
    if trading is None:
        return None
    return trading + (savings or 0) + (congestion or 0)


def _congestion(compensation):
    """Split Frank's congestion compensation object into (amount, provisional)."""
    if not isinstance(compensation, dict) or compensation.get('amount') is None:
        return None, None
    return compensation['amount'], bool(compensation.get('isProvisional'))


def today_session(session, battery_id):
    """Today's values from a smartBatterySession, keyed like the fields of a smartBatterySessions period."""
    trading = session.get('breakdownTradingResult')
    result = session.get('result')
    amount, provisional = _congestion(session.get('breakdownCongestionCompensation'))
    return {
        'deviceId': session.get('deviceId') or battery_id,
        'periodBreakdownEpexCorrection': session.get('breakdownEpexCorrection'),
        'periodBreakdownFrankSlim': session.get('breakdownFrankSlim'),
        'periodBreakdownTradingResult': trading,
        'periodResult': result,
        'periodBatteryResult': battery_result(trading, session.get('savings'), amount),
        'periodCongestionCompensation': amount,
        'periodCongestionCompensationProvisional': provisional,
        'periodSavings': session.get('savings'),
        'periodBonus': session.get('bonus'),
        'periodBreakdownDiscountInvoice': session.get('breakdownDiscountInvoice'),
        'periodChargedVolume': session.get('chargedVolume'),
        'periodDischargedVolume': session.get('dischargedVolume'),
    }


def combine_sessions(sessions):
    combined = {key: sum_or_none((s or {}).get(key) for s in sessions) for key in SESSION_SUM_KEYS}
    combined['periodCongestionCompensationProvisional'] = any_or_none(
        (s or {}).get('periodCongestionCompensationProvisional') for s in sessions
    )
    return combined


def get_battery_mode_from_settings(settings):
    """Return a normalized mode string based on battery settings."""
    battery_mode = (settings.get('batteryMode') or '').upper()
    strategy = (settings.get('imbalanceTradingStrategy') or '').upper()
    # Frank replaced the boolean `selfConsumptionTradingAllowed` with a nullable
    # threshold price; a configured (non-null) threshold means it's enabled.
    self_consumption = settings.get('selfConsumptionTradingThresholdPrice') is not None
    if battery_mode == 'IMBALANCE_TRADING':
        if strategy == 'AGGRESSIVE':
            return 'imbalance_aggressive'
        return 'imbalance'
    if self_consumption:
        return 'self_consumption_plus'
    return battery_mode.lower() if battery_mode else None


def is_congestion_interval(interval):
    return bool(interval.get('isCongestion')) or interval.get('status') == STATUS_DISCHARGE_CONGESTION


def grid_congestion_active(intervals, now):
    """Whether the most recent quarter with data is under grid congestion, None when unknown."""
    latest = None
    latest_start = None
    for interval in intervals or []:
        if not isinstance(interval, dict):
            continue
        if interval.get('status') is None and interval.get('isCongestion') is None:
            continue
        start = dt_util.parse_datetime(interval.get('intervalStart') or '')
        if start is None or start > now:
            continue
        if latest_start is None or start > latest_start:
            latest, latest_start = interval, start
    return None if latest is None else is_congestion_interval(latest)


def day_record(session):
    """Flatten a smartBatterySession into the fields of the Mijnbatterij day result API."""
    trading = session.get('breakdownTradingResult')
    savings = session.get('savings')
    congestion, provisional = _congestion(session.get('breakdownCongestionCompensation'))
    status = session.get('status')
    intervals = [i for i in session.get('intervals') or [] if isinstance(i, dict)]
    return {
        'date': session.get('date'),
        'status': status,
        'finalized': status == STATUS_FINAL and not provisional,
        'batteryResult': battery_result(trading, savings, congestion),
        'batteryTradeResult': trading,
        'batteryResultCongestion': congestion,
        'batteryResultCongestionProvisional': bool(provisional),
        'batterySavings': savings,
        'batteryResultEpex': session.get('breakdownEpexCorrection'),
        'batteryResultCustom': session.get('breakdownFrankSlim'),
        'batteryResultAccounting': session.get('result'),
        'bonus': session.get('bonus'),
        'discountInvoice': session.get('breakdownDiscountInvoice'),
        'chargedToday': session.get('chargedVolume'),
        'dischargedToday': session.get('dischargedVolume'),
        'congestionQuarters': sum(1 for i in intervals if is_congestion_interval(i)),
    }


def combine_days(per_battery_days):
    """Combine the day records of several batteries into one record per date."""
    by_date = {}
    for days in per_battery_days:
        for key, record in days.items():
            by_date.setdefault(key, []).append(record)
    combined = {}
    for key, records in by_date.items():
        statuses = {r.get('status') for r in records}
        record = {field_name: sum_or_none(r.get(field_name) for r in records) for field_name in DAY_SUM_KEYS}
        record.update({
            'date': key,
            'status': statuses.pop() if len(statuses) == 1 else None,
            'finalized': all(r.get('finalized') for r in records),
            'batteryResultCongestionProvisional': any(r.get('batteryResultCongestionProvisional') for r in records),
        })
        combined[key] = record
    return combined


def combine_months(per_battery_months):
    by_month = {}
    for months in per_battery_months:
        for key, month in months.items():
            by_month.setdefault(key, []).append(month)
    return {
        key: {
            'amount': sum_or_none(m.get('amount') for m in months),
            'provisional': any_or_none(m.get('provisional') for m in months),
        }
        for key, months in by_month.items()
    }


def quarter_start(moment):
    return moment.replace(minute=moment.minute - moment.minute % 15, second=0, microsecond=0)


def month_key(day):
    return day.strftime('%Y-%m')


def _data(response, key):
    data = response.get('data') if isinstance(response, dict) else None
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def _same(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, abs_tol=1e-9)


@dataclass
class BatteryData:
    details: dict
    session: dict
    grid_congestion_active: bool | None = None


@dataclass
class BatteryHistory:
    """Per-day results of the current month and the previous month until it is settled."""
    days: dict = field(default_factory=dict)
    months: dict = field(default_factory=dict)
    month_dates: dict = field(default_factory=dict)
    # The (status, result) of a day as listed in the month overview when the day was fetched.
    listed: dict = field(default_factory=dict)
    fetched_at: dict = field(default_factory=dict)
    # (date, cumulativeResult) of the most recent listed day before today.
    cumulative: tuple | None = None

    def needs_fetch(self, key, entry, month_provisional, now):
        record = self.days.get(key)
        if record is None:
            return True
        status, result = self.listed.get(key, (None, None))
        if entry.get('status') != status or not _same(entry.get('result'), result):
            return True
        # Frank settles the compensation per month; refetch provisional days once the month is settled.
        stale = now - self.fetched_at.get(key, now) >= timedelta(days=1)
        return record['batteryResultCongestionProvisional'] and not month_provisional and stale

    def store(self, key, record, entry, now):
        self.days[key] = record
        self.listed[key] = (entry.get('status'), entry.get('result'))
        self.fetched_at[key] = now

    def is_settled(self, month_start):
        key = month_key(month_start)
        month = self.months.get(key)
        if month is None or month.get('provisional'):
            return False
        return all(self.days.get(d, {}).get('finalized') for d in self.month_dates.get(key, ()))

    def prune(self, oldest):
        cutoff = oldest.isoformat()
        for store in (self.days, self.listed, self.fetched_at):
            for key in [k for k in store if k < cutoff]:
                del store[key]
        for key in [k for k in self.months if k < month_key(oldest)]:
            self.months.pop(key, None)
            self.month_dates.pop(key, None)


@dataclass
class Snapshot:
    """The values of one battery, or of all batteries combined for the totals device."""
    session: dict
    mode: str | None = None
    state_of_charge: float | None = None
    last_update: datetime | None = None
    grid_congestion_status: str | None = None
    grid_congestion_active: bool | None = None
    congestion_steering_enabled: bool | None = None
    days: dict = field(default_factory=dict)
    months: dict = field(default_factory=dict)

    def day(self, days_ago):
        return self.days.get((dt_util.now().date() - timedelta(days=days_ago)).isoformat())

    def month(self, months_ago=0):
        start = dt_util.now().date().replace(day=1)
        for _ in range(months_ago):
            start = (start - timedelta(days=1)).replace(day=1)
        return self.months.get(month_key(start))

    def recent_days(self):
        return [self.days[key] for key in sorted(self.days, reverse=True)]


class FrankSlimCoordinator(DataUpdateCoordinator[dict]):
    def __init__(self, hass, entry, client):
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self.client = client
        self._username = entry.data.get("username")
        self._password = entry.data.get("password")
        self.battery_ids = []
        self.history = {}
        self._history_lock = asyncio.Lock()
        self._history_date = None
        self._intervals_quarter = {}

    async def _call(self, func, *args):
        try:
            return await self.hass.async_add_executor_job(func, *args)
        except Exception as err:
            if str(err) != AUTH_REQUIRED:
                raise
        _LOGGER.info("Authentication token expired, attempting to re-authenticate")
        await self.hass.async_add_executor_job(self.client.login, self._username, self._password)
        return await self.hass.async_add_executor_job(func, *args)

    async def async_discover(self):
        await self.hass.async_add_executor_job(self.client.login, self._username, self._password)
        response = await self._call(self.client.get_smart_batteries)
        batteries = ((response or {}).get('data') or {}).get('smartBatteries') or []
        self.battery_ids = [b['id'] for b in batteries if isinstance(b, dict) and b.get('id')]
        if not self.battery_ids:
            _LOGGER.error("No smart batteries were found. No battery sensors will be created. Please verify your Frank Energie account and configuration.")
        else:
            _LOGGER.info("Discovered %d smart battery(ies)", len(self.battery_ids))

    async def _async_update_data(self):
        today = dt_util.now().date()
        data = {}
        try:
            for battery_id in self.battery_ids:
                data[battery_id] = await self._fetch_battery(battery_id, today)
        except Exception as err:
            raise UpdateFailed(f"Error fetching Frank Energie data: {err}") from err
        if self._history_date is not None and self._history_date != today:
            self._history_date = today
            self.config_entry.async_create_background_task(
                self.hass, self.async_refresh_history(), f"{DOMAIN}_history"
            )
        return data

    async def _fetch_battery(self, battery_id, today):
        details = (await self._call(self.client.get_smart_battery_details, battery_id) or {}).get('data') or {}
        # The congestion flag only changes per quarter, so the quarters are requested once per quarter.
        now = dt_util.utcnow()
        quarter = quarter_start(now)
        with_intervals = self._intervals_quarter.get(battery_id) != quarter
        response = await self._call(self.client.get_smart_battery_session, battery_id, today, with_intervals)
        single = _data(response, 'smartBatterySession')
        if not single:
            _LOGGER.warning("Missing 'smartBatterySession' in response for battery %s: %s", battery_id, response)
        previous = (self.data or {}).get(battery_id)
        congestion_active = previous.grid_congestion_active if previous else None
        if with_intervals:
            congestion_active = grid_congestion_active(single.get('intervals'), now)
            self._intervals_quarter[battery_id] = quarter
        session = today_session(single, battery_id)
        return BatteryData(details=details, session=session, grid_congestion_active=congestion_active)

    async def async_refresh_history(self, _now=None):
        async with self._history_lock:
            today = dt_util.now().date()
            self._history_date = today
            for battery_id in self.battery_ids:
                try:
                    await self._refresh_battery_history(battery_id, today)
                except Exception as err:
                    _LOGGER.warning("Could not refresh the history of battery %s: %s", battery_id, err)
        self.async_update_listeners()

    async def _refresh_battery_history(self, battery_id, today):
        history = self.history.setdefault(battery_id, BatteryHistory())
        month_start = today.replace(day=1)
        previous_start = (month_start - timedelta(days=1)).replace(day=1)
        history.prune(previous_start)
        periods = [(month_start, today)]
        if not history.is_settled(previous_start):
            periods.insert(0, (previous_start, month_start - timedelta(days=1)))
        now = dt_util.utcnow()
        months = []
        for start, end in periods:
            response = await self._call(self.client.get_smart_battery_sessions, battery_id, start, end)
            period = _data(response, 'smartBatterySessions')
            amount, provisional = _congestion(period.get('periodBreakdownCongestionCompensation'))
            key = month_key(start)
            history.months[key] = {'amount': amount, 'provisional': provisional}
            listed = {
                entry['date']: entry
                for entry in period.get('sessions') or []
                if isinstance(entry, dict) and entry.get('date') and entry['date'] < today.isoformat()
            }
            history.month_dates[key] = set(listed)
            for day_key in sorted(listed):
                cumulative = listed[day_key].get('cumulativeResult')
                if cumulative is not None and (history.cumulative is None or day_key >= history.cumulative[0]):
                    history.cumulative = (day_key, cumulative)
            months.append((listed, bool(provisional)))
        # The month overviews complete today's cumulative total, so publish it before fetching days.
        self.async_update_listeners()
        for listed, provisional in months:
            for day_key in sorted(listed):
                if not history.needs_fetch(day_key, listed[day_key], provisional, now):
                    continue
                response = await self._call(
                    self.client.get_smart_battery_session, battery_id, date.fromisoformat(day_key)
                )
                session = _data(response, 'smartBatterySession')
                if session:
                    history.store(day_key, day_record(session), listed[day_key], now)

    def battery_snapshot(self, battery_id):
        battery = (self.data or {}).get(battery_id)
        if battery is None:
            return None
        history = self.history.get(battery_id) or BatteryHistory()
        smart_battery = battery.details.get('smartBattery') or {}
        summary = battery.details.get('smartBatterySummary') or {}
        settings = smart_battery.get('settings') or {}
        session = battery.session
        if history.cumulative is not None:
            # Frank's cumulativeResult is a running all-time total: yesterday's plus today's result.
            session = dict(session, totalTradingResult=history.cumulative[1] + (session.get('periodResult') or 0))
        return Snapshot(
            session=session,
            mode=get_battery_mode_from_settings(settings),
            state_of_charge=summary.get('lastKnownStateOfCharge'),
            last_update=dt_util.parse_datetime(summary.get('lastUpdate') or ''),
            grid_congestion_status=summary.get('gridCongestionStatus'),
            grid_congestion_active=battery.grid_congestion_active,
            congestion_steering_enabled=settings.get('congestionSteeringEnabled'),
            days=history.days,
            months=history.months,
        )

    def totals_snapshot(self):
        snapshots = [s for s in (self.battery_snapshot(b) for b in self.battery_ids) if s is not None]
        socs = [s.state_of_charge for s in snapshots if s.state_of_charge is not None]
        updates = [s.last_update for s in snapshots if s.last_update is not None]
        return Snapshot(
            session=combine_sessions([s.session for s in snapshots]),
            mode=snapshots[-1].mode if snapshots else None,
            state_of_charge=sum(socs) / len(socs) if socs else None,
            last_update=max(updates) if updates else None,
            grid_congestion_active=any_or_none(s.grid_congestion_active for s in snapshots),
            congestion_steering_enabled=any_or_none(s.congestion_steering_enabled for s in snapshots),
            days=combine_days([s.days for s in snapshots]),
            months=combine_months([s.months for s in snapshots]),
        )

    def battery_details(self, battery_id):
        battery = (self.data or {}).get(battery_id)
        return battery.details if battery else {}
