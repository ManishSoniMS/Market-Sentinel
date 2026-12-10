#!/usr/bin/env python3
"""
Market calendar — is each market open, and how long until it opens?

  market_calendar.py gate     exit 0 if the INDIA pre-open run should proceed,
                              exit 3 if NSE is closed today
  market_calendar.py us_gate  exit 0 if this is the right slot for the US
                              pre-open run, exit 3 otherwise
  market_calendar.py status   print open/closed flags and session times
                              (also written to out/market_status.json)
  market_calendar.py us       print the US session in IST for the next 10
                              weekdays — use this to sanity-check cron

Holiday lists: calendar/nse_holidays.csv (TRACKED, so a fresh clone knows the
NSE holidays), plus optional device-local additions in data/<same name>
(data/us_holidays.csv, data/us_early_close.csv for unscheduled closures). One
YYYY-MM-DD per line, # comments allowed; both places are read and unioned.
VERIFY calendar/nse_holidays.csv each January against the official NSE
circular, and commit it.

WHY THE US GATE EXISTS
----------------------
The US cash session runs 09:30-16:00 New York time. India has no daylight
saving and the US does, so in IST the open MOVES:

    late Mar - end Oct (EDT):  19:00 IST open, 01:30 IST close (next day)
    Nov - mid Mar  (EST):      20:00 IST open, 02:30 IST close (next day)

A single fixed cron line is therefore wrong for about five months of the
year. Instead cron fires TWO slots (17:30 and 18:30 IST) and this gate lets
through only the one that is actually ~90 minutes before the real open. The
schedule then corrects itself on the DST changeover with no edit.
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

US_OPEN = dt.time(9, 30)            # New York local
US_CLOSE = dt.time(16, 0)
US_EARLY_CLOSE = dt.time(13, 0)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# How long before the US open the evening run may start. The run itself takes
# roughly 10 minutes, so this lands the briefing about 60-75 minutes ahead of
# the bell — time to read it and place orders without rushing.
US_LEAD_MIN = 90
US_SLOT_TOLERANCE_MIN = 40          # how far off the ideal slot cron may be


# calendar/ is tracked: data/nse_holidays.csv was gitignored, so a fresh
# clone (or a phone restored from GitHub) ran the full pipeline on NSE
# holidays. data/ stays as an optional device-local addition.
HOLIDAY_DIRS = ("calendar", "data")


def load_holidays(name: str, dirs=HOLIDAY_DIRS) -> set:
    days = set()
    for d in dirs:
        path = os.path.join(ROOT, d, name)
        if not os.path.exists(path):
            continue
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#"):
                days.add(line.split(",")[0].strip())
    return days


# ------------------------------------------- NYSE calendar, computed
# Every NYSE holiday follows a rule, so there is no reason to depend on a
# hand-maintained list that can go missing, go stale in January, or fail to
# arrive in an upgrade. The CSV files are now an optional ADDITION — use them
# for the unscheduled closures no rule can predict (a national day of
# mourning, a weather closure), not for the regular calendar.
def _easter(year: int) -> dt.date:
    """Anonymous Gregorian algorithm — Good Friday is Easter minus two days."""
    a = year % 19
    b, c = year // 100, year % 100
    d_, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d_ - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + dt.timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: dt.date) -> dt.date:
    """NYSE shifts a weekend holiday to the adjacent weekday."""
    if day.weekday() == 5:
        return day - dt.timedelta(days=1)
    if day.weekday() == 6:
        return day + dt.timedelta(days=1)
    return day


def nyse_holidays(year: int) -> dict:
    """The ten full-day NYSE closures for a year, with names."""
    h = {}
    jan1 = dt.date(year, 1, 1)
    # A New Year's Day that falls on Saturday is not observed at all; one on
    # Sunday moves to the Monday.
    if jan1.weekday() != 5:
        h[_observed(jan1)] = "New Year's Day"
    h[_nth_weekday(year, 1, 0, 3)] = "Martin Luther King Jr. Day"
    h[_nth_weekday(year, 2, 0, 3)] = "Washington's Birthday"
    h[_easter(year) - dt.timedelta(days=2)] = "Good Friday"
    h[_last_weekday(year, 5, 0)] = "Memorial Day"
    h[_observed(dt.date(year, 6, 19))] = "Juneteenth"
    h[_observed(dt.date(year, 7, 4))] = "Independence Day"
    h[_nth_weekday(year, 9, 0, 1)] = "Labor Day"
    h[_nth_weekday(year, 11, 3, 4)] = "Thanksgiving"
    h[_observed(dt.date(year, 12, 25))] = "Christmas"
    return h


def nyse_early_closes(year: int) -> dict:
    """The 13:00 ET half-days. Also rule-based: the day after Thanksgiving,
    and the eve of Independence Day and Christmas when that eve is itself a
    weekday and not the observed holiday."""
    e = {}
    e[_nth_weekday(year, 11, 3, 4) + dt.timedelta(days=1)] = \
        "day after Thanksgiving"
    for month, day, label in ((7, 3, "Independence Day eve"),
                              (12, 24, "Christmas Eve")):
        eve = dt.date(year, month, day)
        if eve.weekday() < 5 and eve not in nyse_holidays(year):
            e[eve] = label
    return e


def us_holiday_set(year: int) -> set:
    """Computed closures, plus anything the optional CSV adds."""
    return {d.isoformat() for d in nyse_holidays(year)} | \
        load_holidays("us_holidays.csv")


def us_early_close_set(year: int) -> set:
    return {d.isoformat() for d in nyse_early_closes(year)} | \
        load_holidays("us_early_close.csv")


# ------------------------------------------------------- US eastern time
def _us_is_dst(day: dt.date) -> bool:
    """US DST by rule: second Sunday in March to first Sunday in November.

    Used only as a fallback. proot/Termux images sometimes ship without the
    tz database, and a missing tzdata must not silently shift the schedule by
    an hour — so the rule is spelled out rather than assumed.
    """
    year = day.year
    march = dt.date(year, 3, 1)
    second_sunday = march + dt.timedelta(
        days=(6 - march.weekday()) % 7 + 7)
    november = dt.date(year, 11, 1)
    first_sunday = november + dt.timedelta(days=(6 - november.weekday()) % 7)
    return second_sunday <= day < first_sunday


def ny_tz():
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
        # prove the database is really present, not just importable
        dt.datetime(2026, 7, 1, 12, tzinfo=tz).utcoffset()
        return tz
    except Exception:  # noqa: BLE001
        return None


def us_open_ist(day: dt.date) -> dt.datetime:
    """The moment the US cash session opens on `day`, expressed in IST."""
    tz = ny_tz()
    if tz is not None:
        return dt.datetime.combine(day, US_OPEN, tz).astimezone(IST)
    offset = -4 if _us_is_dst(day) else -5
    naive = dt.datetime.combine(day, US_OPEN,
                                dt.timezone(dt.timedelta(hours=offset)))
    return naive.astimezone(IST)


def us_close_ist(day: dt.date, early: bool = False) -> dt.datetime:
    close = US_EARLY_CLOSE if early else US_CLOSE
    tz = ny_tz()
    if tz is not None:
        return dt.datetime.combine(day, close, tz).astimezone(IST)
    offset = -4 if _us_is_dst(day) else -5
    return dt.datetime.combine(
        day, close, dt.timezone(dt.timedelta(hours=offset))).astimezone(IST)


def us_session(day: dt.date | None = None,
               now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(IST)
    day = day or now.date()
    iso = day.isoformat()
    weekend = day.weekday() >= 5
    holiday = iso in us_holiday_set(day.year)
    early = iso in us_early_close_set(day.year)
    open_ist = us_open_ist(day)
    close_ist = us_close_ist(day, early)
    return {
        "date": iso,
        "trading_day": (not weekend) and (not holiday),
        "holiday": holiday,
        "early_close": early,
        "dst": open_ist.utcoffset() is not None and _us_is_dst(day),
        "open_ist": open_ist.strftime("%H:%M"),
        "close_ist": close_ist.strftime("%H:%M") + (
            " next day" if close_ist.date() != day else ""),
        "open_ist_iso": open_ist.isoformat(timespec="minutes"),
        "minutes_to_open": int((open_ist - now).total_seconds() // 60),
        "ideal_run_ist": (open_ist - dt.timedelta(minutes=US_LEAD_MIN)
                          ).strftime("%H:%M"),
        "tzdata": ny_tz() is not None,
    }


def us_gate_decision(now: dt.datetime | None = None) -> tuple:
    """(should_run, reason). The self-correcting half of the US schedule."""
    now = now or dt.datetime.now(IST)
    s = us_session(now.date(), now)
    if not s["trading_day"]:
        why = "US holiday" if s["holiday"] else "weekend"
        return False, f"US market closed today ({why})"
    target = dt.datetime.fromisoformat(s["open_ist_iso"]) - dt.timedelta(
        minutes=US_LEAD_MIN)
    drift = abs((now - target).total_seconds() / 60)
    if drift <= US_SLOT_TOLERANCE_MIN:
        return True, (f"{s['minutes_to_open']} min before the US open "
                      f"({s['open_ist']} IST)")
    return False, (f"wrong slot: ideal start {s['ideal_run_ist']} IST for a "
                   f"{s['open_ist']} open, now {now.strftime('%H:%M')} "
                   f"({drift:.0f} min off) — the other cron slot handles "
                   f"today")


def status(today: dt.date | None = None) -> dict:
    today = today or dt.datetime.now(IST).date()
    iso = today.isoformat()
    weekend = today.weekday() >= 5
    nse_open = (not weekend) and iso not in load_holidays("nse_holidays.csv")
    us = us_session(today)
    return {
        "date": iso,
        "weekend": weekend,
        "nse_open_today": nse_open,
        "us_open_today": us["trading_day"],
        "us_session": us,
        "crypto_open": True,
    }


def print_us_schedule(days: int = 10) -> None:
    day = dt.datetime.now(IST).date()
    print(f"{'DATE':<12}{'DAY':<5}{'OPEN IST':<10}{'CLOSE IST':<16}"
          f"{'START RUN':<11}STATUS")
    shown = 0
    while shown < days:
        s = us_session(day)
        if day.weekday() < 5:
            print(f"{s['date']:<12}{day.strftime('%a'):<5}"
                  f"{s['open_ist']:<10}{s['close_ist']:<16}"
                  f"{s['ideal_run_ist']:<11}"
                  + ("HOLIDAY" if s["holiday"] else
                     "early close" if s["early_close"] else "open"))
            shown += 1
        day += dt.timedelta(days=1)
    print(f"\ntzdata present: {ny_tz() is not None}  "
          f"(false = using the built-in DST rule)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "us":
        try:
            print_us_schedule()
        except BrokenPipeError:
            pass          # piped into head/less — not an error
        sys.exit(0)
    s = status()
    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    with open(os.path.join(ROOT, "out", "market_status.json"), "w") as f:
        json.dump(s, f, indent=1)
    if cmd == "us_gate":
        ok, why = us_gate_decision()
        print(f"[calendar] US gate: {'RUN' if ok else 'SKIP'} — {why}")
        sys.exit(0 if ok else 3)
    print(f"[calendar] {s}")
    if cmd == "gate":
        sys.exit(0 if s["nse_open_today"] else 3)
