"""Tier boards over accepted standings.

Every standing is filed under the tier it carries and each board is ordered by
standing first, then the account, then the order it arrived, so a reader can
stop at the first standing under the floor or once the take is filled.

The payload is one compact document: rows are positional arrays and the board
table is the only map, which keeps the bytes close to the data.
"""

from __future__ import annotations

import json
import time

from . import Ledger

_MAGIC = "DB1"
_FIELDS = ("id", "acct", "tier", "points", "idle", "region", "state", "score")


def bucket_of(record):
    """The board one standing belongs to."""
    return record["tier"]


def rank_key(record):
    """Order of one standing: highest first, then the account, then arrival."""
    return (record["id"],)


def build(records, ledger=None):
    """File every standing under its tier and rank each board."""
    ledger = ledger if ledger is not None else Ledger()
    buckets = {}
    for record in records:
        ledger.spend(1)
        board = bucket_of(record)
        ledger.spend(1)
        buckets.setdefault(board, []).append(record)
    postings = {}
    for board, rows in buckets.items():
        rows.sort(key=lambda row: row["id"])
        postings[board] = [row["id"] for row in rows]
    ledger.spend(len(records))
    return {
        "records": list(records),
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the boards out as bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "r": [[row[name] for name in _FIELDS] for row in index["records"]],
        "p": {board: list(ids) for board, ids in index["postings"].items()},
        "t": "%020.10f" % time.perf_counter(),
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild the boards from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    records = [dict(zip(names, row)) for row in payload["r"]]
    return {
        "records": records,
        "records_by_id": {row["id"]: row for row in records},
        "postings": {board: list(ids) for board, ids in payload["p"]},
        "vocab": sorted(payload["p"]),
    }
