"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest tiers.  The text form is the same document with sorted keys.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for one run."""
    index = state["index"]
    stats = state["stats"]
    counts = {}
    for row in index["records"]:
        counts[row["tier"]] = counts.get(row["tier"], 0) + 1
    busiest = sorted(counts, key=lambda key: (-counts[key], key))[:3]
    cache = state["cache"].stats()
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": {code: int(n) for code, n in stats["reject_reasons"].items()},
        "players": len({row["acct"] for row in index["records"]}),
        "tiers": len(index["vocab"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache["hits"]),
        "cache_misses": int(cache["misses"]),
        "top_tiers": busiest,
        "version": "3",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
