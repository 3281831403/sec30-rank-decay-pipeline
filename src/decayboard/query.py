"""Question checking and board assembly.

A question names one tier, a floor on the standing and a take.  The check is
strict: exactly those three keys, a tier this realm knows, a floor inside the
point scale and a take inside the documented window.  A refused question is
not a request and moves nothing.

Assembly walks a board that is already in rank order and stops at the first
standing under the floor or once the take is filled.
"""

from __future__ import annotations

from . import Ledger, TIERS

TAKE_MAX = 24
FLOOR_HI = 9000


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != {"tier", "floor", "take"}:
        return False, "bad_fields"
    tier, floor, take = spec["tier"], spec["floor"], spec["take"]
    if not isinstance(tier, str) or tier not in TIERS:
        return False, "bad_tier"
    if not isinstance(floor, int) or isinstance(floor, bool):
        return False, "bad_floor"
    if not 0 <= floor <= FLOOR_HI:
        return False, "bad_floor"
    if not isinstance(take, int) or isinstance(take, bool):
        return False, "bad_take"
    if not 1 <= take <= TAKE_MAX:
        return False, "bad_take"
    return True, ""


def _hit(record):
    return {"id": record["id"],
            "acct": record["acct"],
            "tier": record["tier"],
            "points": record["points"],
            "idle": record["idle"],
            "region": record["region"],
            "state": record["state"],
            "score": record["score"]}


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["tier"], spec["floor"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for rid in index["postings"].get(spec["tier"], ()):
        ledger.spend(1)
        record = index["records_by_id"][rid]
        if record["score"] < spec["floor"]:
            break
        rows.append(_hit(record))
        if len(rows) >= spec["take"]:
            break
    cache.store(key, rows)
    return rows
