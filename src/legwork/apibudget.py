"""Hard call budget for job-board APIs (free plans have monthly caps).

Every HTTP request an API source makes is counted per source per day in the local database
(``api_calls``). Limits come from ``preferences.json`` -> ``sources.<name>``:
``monthly_call_limit`` and ``daily_call_limit``. Adzuna defaults to 4500 / month and 145 / day (its plan allows 5000 / 500, never exceeded);
Reed to no monthly limit and 100 / day; other sources default to no limit. Reaching a limit stops requests and adds a note;
it is never an error.
"""
from __future__ import annotations

import datetime

from . import db

DEFAULTS = {"adzuna": {"monthly_call_limit": 4500, "daily_call_limit": 145},      # plan allows 5000 / month, 500 / day
            "reed": {"monthly_call_limit": None, "daily_call_limit": 100}}        # monthly limit unknown; daily is politeness
HARD_CAPS = {"adzuna": (5000, 500)}      # provider limits: a configured value above these is clamped


def today() -> datetime.date:
    return datetime.date.today()


def limits(source, cfg):
    """(monthly, daily); None means unlimited."""
    d = DEFAULTS.get(source, {})
    out = []
    for k in ("monthly_call_limit", "daily_call_limit"):
        v = (cfg or {}).get(k, d.get(k))
        try:
            v = int(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            v = d.get(k)
        out.append(v if v is None or v > 0 else 0)
    caps = HARD_CAPS.get(source)
    if caps:
        out = [c if o is None else min(o, c) for o, c in zip(out, caps)]
    return out[0], out[1]


def usage(source, on=None):
    """(calls today, calls this calendar month)."""
    on = on or today()
    c = db.init_db()
    try:
        day = c.execute("SELECT COALESCE(SUM(calls),0) FROM api_calls WHERE source=? AND day=?",
                        (source, on.isoformat())).fetchone()[0]
        month = c.execute("SELECT COALESCE(SUM(calls),0) FROM api_calls WHERE source=? AND day LIKE ?",
                          (source, on.strftime("%Y-%m") + "-%")).fetchone()[0]
    finally:
        c.close()
    return int(day), int(month)


def record(source, n=1, on=None):
    on = (on or today()).isoformat()
    c = db.init_db()
    try:
        c.execute("INSERT INTO api_calls (source, day, calls) VALUES (?,?,?) "
                  "ON CONFLICT(source, day) DO UPDATE SET calls = calls + excluded.calls", (source, on, n))
        c.commit()
    finally:
        c.close()


def last_day(source):
    c = db.init_db()
    try:
        r = c.execute("SELECT MAX(day) FROM api_calls WHERE source=? AND calls>0", (source,)).fetchone()[0]
    finally:
        c.close()
    return datetime.date.fromisoformat(r) if r else None


def check(source, cfg, on=None):
    """(allowed, note). note is "" when allowed."""
    monthly, daily = limits(source, cfg)
    name = source.capitalize()
    day, month = usage(source, on)
    if monthly is not None and month >= monthly:
        return False, f"{name}: monthly budget of {monthly} calls used - resumes next month"
    if daily is not None and day >= daily:
        return False, f"{name}: daily budget of {daily} calls used - rest tomorrow"
    return True, ""


def summary(source, cfg, on=None):
    """'Adzuna: 37 / 450 calls this month' (or 'N calls this month' with no limit)."""
    monthly, _ = limits(source, cfg)
    _, month = usage(source, on)
    name = source.capitalize()
    return f"{name}: {month} / {monthly} calls this month" if monthly is not None else f"{name}: {month} calls this month"


class Budget:
    """Use: ``ok = b.take()`` before each request; ``b.notes`` holds why it stopped."""

    def __init__(self, source, cfg, on=None):
        self.source, self.cfg, self.on = source, cfg, on
        self.notes: list[str] = []
        self.used = 0
        self.stopped = False

    def take(self) -> bool:
        if self.stopped:
            return False
        monthly, daily = limits(self.source, self.cfg)
        date = (self.on or today()).isoformat()
        c = db.init_db()
        try:
            if c.in_transaction:
                c.commit()
            # check-and-reserve in one write transaction: two harvests can't both take the last call
            c.execute("BEGIN IMMEDIATE")
            day_used = c.execute("SELECT calls FROM api_calls WHERE source=? AND day=?",
                                 (self.source, date)).fetchone()
            month_used = c.execute("SELECT COALESCE(SUM(calls),0) FROM api_calls WHERE source=? AND day LIKE ?",
                                   (self.source, date[:7] + "-%")).fetchone()[0]
            day_count = int(day_used[0]) if day_used else 0
            if monthly is not None and month_used >= monthly:
                note = f"{self.source.capitalize()}: monthly budget of {monthly} calls used - resumes next month"
            elif daily is not None and day_count >= daily:
                note = f"{self.source.capitalize()}: daily budget of {daily} calls used - rest tomorrow"
            else:
                c.execute("INSERT INTO api_calls (source, day, calls) VALUES (?,?,1) "
                          "ON CONFLICT(source, day) DO UPDATE SET calls=calls+1", (self.source, date))
                c.commit()
                self.used += 1
                return True
            c.rollback()
        finally:
            c.close()
        self.stopped = True
        self.notes.append(note)
        print(f"    {note}")
        return False
