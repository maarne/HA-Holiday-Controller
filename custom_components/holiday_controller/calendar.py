"""Holiday calendar date evaluation engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .models import ActiveWindow, DateRule, Holiday
from .windows import has_solar, solar_intervals

if TYPE_CHECKING:
    from .coordinator import HolidayControllerCoordinator


@dataclass(slots=True)
class HolidayOccurrence:
    """An occurrence of a holiday relative to a reference date."""

    holiday_id: str
    name: str
    start_date: date
    end_date: date | None = None
    is_active: bool = False
    days_until: int | None = None
    days_since: int | None = None


def _is_leap_year(y: int) -> bool:
    if y % 400 == 0:
        return True
    if y % 100 == 0:
        return False
    return y % 4 == 0


def _days_in_month(y: int, m: int) -> int:
    if m == 2:
        return 29 if _is_leap_year(y) else 28
    if m in (4, 6, 9, 11):
        return 30
    return 31


def _nth_weekday_of_month(year: int, month: int, nth: int, weekday: int) -> date:
    """Return date of nth occurrence of weekday in month (ISO weekday Mon=0?).

    We'll treat weekday as 0=Monday .. 6=Sunday (common in HA) for simplicity.
    """
    first = date(year, month, 1)
    # first.weekday() is Mon=0 in Python's date
    w = first.weekday()  # 0=Mon
    delta = (weekday - w) % 7
    day = 1 + delta + (nth - 1) * 7
    last = _days_in_month(year, month)
    if day > last:
        # clamp to last day if invalid (rare)
        day = last
    return date(year, month, day)


def evaluate_date_rule(rule: DateRule, year: int) -> date | tuple[date, date]:
    """Evaluate a date rule for a given year.

    Returns a single date or (start, end) for spans.
    """
    if rule.type == "fixed":
        m = rule.month or 1
        d = rule.day or 1
        last = _days_in_month(year, m)
        if d > last:
            d = last
        return date(year, m, d)
    if rule.type == "nth_weekday":
        return _nth_weekday_of_month(
            year,
            rule.month or 1,
            rule.nth or 1,
            rule.weekday or 0,
        )
    if rule.type == "span":
        m1 = rule.from_month or 1
        d1 = rule.from_day or 1
        m2 = rule.to_month or m1
        d2 = rule.to_day or d1
        start = date(year, m1, d1)
        end = date(year, m2, d2)
        if end < start:
            # Spans like "12-25 to 01-01" cross into the new year.
            end = date(year + 1, m2, d2)
        return (start, end)
    if rule.type == "relative":
        base = evaluate_date_rule(
            DateRule(type="fixed", month=rule.month, day=rule.day),
            year,
        )
        base_d = base[0] if isinstance(base, tuple) else base
        off = rule.offset_days or 0
        return base_d + timedelta(days=off)
    return date(year, 1, 1)


def is_within_window(
    dt: datetime, win: ActiveWindow | None, hass: HomeAssistant | None = None
) -> bool:
    """Check if a datetime is within an active window."""
    if win is None:
        return True
    if win.invalid:
        return False
    local = dt_util.as_local(dt)
    # weekdays
    if win.weekdays and local.weekday() not in win.weekdays:  # Mon=0
        return False
    if win.start is None or win.end is None:
        return True
    if has_solar(win):
        now_utc = dt_util.as_utc(local)
        return any(
            start <= now_utc <= end for start, end in solar_intervals(hass, win, local)
        )
    t = local.time()
    s, e = win.start, win.end
    if s <= e:
        return s <= t <= e
    return t >= s or t <= e  # overnight


def find_active_holiday(
    holidays: list[Holiday],
    ref: datetime | None = None,
) -> HolidayOccurrence | None:
    """Find the holiday active at ref (or soonest active/upcoming)."""
    if not holidays:
        return None
    now = dt_util.as_local(ref or dt_util.now())
    today = now.date()
    year = today.year
    # evaluate all enabled
    candidates: list[tuple[date, Holiday, bool]] = []  # (start, holiday, spans)
    for h in holidays:
        if not h.enabled or h.date_rule is None:
            continue
        ev = evaluate_date_rule(h.date_rule, year)
        if isinstance(ev, tuple):
            d0, d1 = ev
            candidates.append((d0, h, True))
        else:
            candidates.append((ev, h, False))
    # also consider next year for "upcoming"
    candidates_next: list[tuple[date, Holiday, bool]] = []
    for h in holidays:
        if not h.enabled or h.date_rule is None:
            continue
        ev = evaluate_date_rule(h.date_rule, year + 1)
        if isinstance(ev, tuple):
            d0, d1 = ev
            candidates_next.append((d0, h, True))
        else:
            candidates_next.append((ev, h, False))
    # check spans first for "active now"
    # simple: if today between start/end inclusive for single-day spans? treat as range
    # build a flat list of (start,end,holiday)
    items: list[tuple[date, date, Holiday]] = []
    for d0, h, spans in candidates:
        if spans:
            ev = evaluate_date_rule(h.date_rule, year)
            assert isinstance(ev, tuple)
            d1 = ev[1]
        else:
            d1 = d0
        items.append((d0, d1, h))
    for d0, h, spans in candidates_next:
        if spans:
            ev = evaluate_date_rule(h.date_rule, year + 1)
            assert isinstance(ev, tuple)
            d1 = ev[1]
        else:
            d1 = d0
        items.append((d0, d1, h))
    # Also consider last year's spans: "12-25 to 01-01" is still active on
    # January 1st, which belongs to the next calendar year. Appended last so
    # current-year matches win.
    for h in holidays:
        if not h.enabled or h.date_rule is None:
            continue
        ev = evaluate_date_rule(h.date_rule, year - 1)
        if isinstance(ev, tuple):
            items.append((ev[0], ev[1], h))
    # find active (today in range)
    for d0, d1, h in items:
        if d0 <= today <= d1:
            days_until = (d1 - today).days if d1 >= today else 0
            days_since = (today - d0).days
            return HolidayOccurrence(
                holiday_id=h.id,
                name=h.name,
                start_date=d0,
                end_date=d1,
                is_active=True,
                days_until=days_until if d1 == today else (d1 - today).days,
                days_since=days_since,
            )
    # find next upcoming (smallest days_until)
    best = None
    for d0, d1, h in items:
        if d0 > today:
            days_until = (d0 - today).days
            occ = HolidayOccurrence(
                holiday_id=h.id,
                name=h.name,
                start_date=d0,
                end_date=d1,
                is_active=False,
                days_until=days_until,
                days_since=None,
            )
            if best is None or occ.days_until < best.days_until:
                best = occ
            continue
    return best


def holiday_events(
    holidays: list[Holiday], start: datetime, end: datetime
) -> list[CalendarEvent]:
    """Expand enabled holiday dates into all-day events overlapping [start, end).

    Scan adjacent anchor years too: spans wrap New Year, and relative offsets
    (up to ±366 days) can move an occurrence across two calendar-year boundaries.
    Calendar dates deliberately ignore runtime overrides, hours and weekdays.
    """
    start, end = dt_util.as_utc(start), dt_util.as_utc(end)
    if end <= start:
        return []
    first_year = max(1, dt_util.as_local(start).year - 2)
    last_year = min(9999, dt_util.as_local(end).year + 2)
    events = []
    for holiday in holidays:
        if not holiday.enabled or holiday.date_rule is None:
            continue
        for year in range(first_year, last_year + 1):
            try:
                occurrence = evaluate_date_rule(holiday.date_rule, year)
                beginning, ending = (
                    occurrence
                    if isinstance(occurrence, tuple)
                    else (occurrence, occurrence)
                )
                event = CalendarEvent(
                    start=beginning,
                    end=ending + timedelta(days=1),
                    summary=holiday.name,
                    uid=f"{holiday.id}:{beginning.isoformat()}",
                    description=(
                        f"Holiday ID: {holiday.id}. Active hours and weekday "
                        "gates are configured in Holiday Controller."
                    ),
                )
            except ValueError, OverflowError:
                # A legacy invalid definition must not break every event query.
                continue
            if (
                dt_util.as_utc(event.start_datetime_local) < end
                and dt_util.as_utc(event.end_datetime_local) > start
            ):
                events.append(event)
    return sorted(events, key=lambda event: (event.start, event.end, event.uid))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose the holiday store as one read-only Home Assistant calendar."""
    async_add_entities([HolidayCalendar(hass.data[DOMAIN][entry.entry_id], entry)])


class HolidayCalendar(
    CoordinatorEntity["HolidayControllerCoordinator"], CalendarEntity
):
    """All enabled holiday dates, independent of the controller's current override."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_icon = "mdi:calendar-star"

    def __init__(
        self, coordinator: HolidayControllerCoordinator, entry: ConfigEntry
    ) -> None:
        """Initialize the stable calendar identity and device association."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_holidays"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="Holiday Automation Controller"
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the first active event, or the next upcoming occurrence."""
        now = dt_util.now()
        events = holiday_events(
            (self.coordinator.data or {}).get("holidays", []),
            now,
            now + timedelta(days=732),
        )
        return events[0] if events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return all enabled occurrences in the requested range, including overlaps."""
        return holiday_events(
            (self.coordinator.data or {}).get("holidays", []), start_date, end_date
        )
