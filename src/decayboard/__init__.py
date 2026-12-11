"""Decayed standing boards for one game realm.

Stages pass plain dicts around; these shapes are the frozen contract:

    Record = {"id": int, "acct": str, "tier": str, "points": int, "idle": int,
              "region": str, "state": str, "score": int}
    Hit    = the same keys as Record
    Spec   = {"tier": str, "floor": int, "take": int}

``score`` is the standing a player still holds after an idle stretch: the points
on file less the tier's daily drain times the days away, never below zero.  A
board answers one tier above a floor with a bounded take.

Every stage charges the ledger it was handed and nothing else; a call without
one bills a throw-away ledger, so no total survives between calls and two runs
over one batch read the same.
"""

from __future__ import annotations

__all__ = ["Ledger", "TIERS", "DECAY", "__version__"]

__version__ = "3"

TIERS = ("bronze", "silver", "gold", "plateau", "mythic")

DECAY = {"bronze": 0, "silver": 3, "gold": 7, "plateau": 12, "mythic": 20}


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Ledger(units=%d)" % self.units
