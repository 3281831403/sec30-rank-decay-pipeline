"""Intake for the nightly standing feed.

One standing is one pipe separated line::

    acct|tier|points|idle|region|state

The account is printed the way the client spelled it, so it is folded to upper
on the way in: a realm that splits one player across two boards reads worse
than a slow one.  A line is taken whole or refused under the code of the first
rule it broke.
"""

from __future__ import annotations

import re

from . import DECAY, TIERS, Ledger

STATES = ("ranked", "provisional", "frozen")
POINTS_MAX = 9000
IDLE_MAX = 90

_ACCT = re.compile(r"^AC-[0-9A-F]{4}$", re.I)
_REGION = re.compile(r"^[a-z]{2}[0-9]$")


def score_of(tier, points, idle):
    """What a player still holds: the points on file less the tier drain."""
    return max(0, points - DECAY[tier] * idle)


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.spend(1)
        parts = line.strip().split("|")
        if len(parts) != 6:
            refuse("bad_fields")
            continue
        acct, tier, points, idle, region, state = parts
        acct = acct.upper()
        if not _ACCT.match(acct):
            refuse("bad_acct")
            continue
        if tier not in TIERS:
            refuse("bad_tier")
            continue
        if not points.isdigit():
            refuse("bad_points")
            continue
        points = int(points)
        if not 0 <= points <= POINTS_MAX:
            refuse("bad_points")
            continue
        if not idle.isdigit():
            refuse("bad_idle")
            continue
        idle = int(idle)
        if not 0 <= idle <= IDLE_MAX:
            refuse("bad_idle")
            continue
        if not _REGION.match(region):
            refuse("bad_region")
            continue
        if state not in STATES:
            refuse("bad_state")
            continue
        ledger.spend(2)
        records.append({
            "id": len(records),
            "acct": acct,
            "tier": tier,
            "points": points,
            "idle": idle,
            "region": region,
            "state": state,
            "score": score_of(tier, points, idle),
        })
    return records, reasons
