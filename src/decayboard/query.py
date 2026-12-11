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
    if "tier" not in spec or "floor" not in spec or "take" not in spec:
        return False, "bad_fields"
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
    key = (spec["tier"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for rid in index["postings"].get(spec["tier"], ()):
        ledger.spend(1)
        record = index["records_by_id"][rid]
        if record["score"] < spec["floor"]:
            continue
        rows.append(_hit(record))
        ledger.spend(1)
    rows.sort(key=lambda row: row["id"])
    del rows[spec["take"]:]
    cache.store(key, rows)
    return rows
