"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from decayboard import Ledger, index, pipeline  # noqa: E402

NAME = "sec30-rank-decay-pipeline"
CORPUS = 380
BAD = 24
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300

ACC_MIN = 0.95
QOPS_MAX = 197
QOPS_ONE_MAX = 63
WARM_RATIO_MAX = 0.05
BYTES_MAX = 21276
BUILD_MAX = 2268
LARGE_QOPS_MAX = 2137
LARGE_MEM_MAX = 2429024
ACCEPTED = 356
LARGE_ACCEPTED = 3560


ACCTS = ('AC-3A7F', 'AC-90C2', 'AC-1B44', 'AC-77E8', 'AC-2D05', 'AC-C613', 'AC-5F9A', 'AC-6E20')
TIERS = ('bronze', 'silver', 'gold', 'plateau', 'mythic')
DECAY = {'bronze': 0, 'silver': 3, 'gold': 7, 'plateau': 12, 'mythic': 20}
POINTS = (0, 120, 340, 700, 1100, 1700, 2400, 3200, 4100, 5200, 6400, 7900, 8800)
IDLES = (0, 3, 7, 14, 21, 35, 60, 90)
REGIONS = ('eu1', 'na2', 'ap3', 'sa4')
STATES = ('ranked', 'provisional', 'frozen')
FLOORS = (200, 800, 2200, 5000)
TAKE_MAX = 24

BAD_LINES = [
    'no-pipes-here',
    'AC-3A7F|gold|1200|7|eu1',
    'AC-3A7F|gold|1200|7|eu1|ranked|extra',
    'AC-3A7|gold|1200|7|eu1|ranked',
    'AC-3A7F1|gold|1200|7|eu1|ranked',
    'AC_3A7F|gold|1200|7|eu1|ranked',
    'AC-3A7G|gold|1200|7|eu1|ranked',
    '|gold|1200|7|eu1|ranked',
    'AC-3A7F|Gold|1200|7|eu1|ranked',
    'AC-3A7F|platinum|1200|7|eu1|ranked',
    'AC-3A7F|gold||7|eu1|ranked',
    'AC-3A7F|gold|12x0|7|eu1|ranked',
    'AC-3A7F|gold|9500|7|eu1|ranked',
    'AC-3A7F|gold|-40|7|eu1|ranked',
    'AC-3A7F|gold|1200|-1|eu1|ranked',
    'AC-3A7F|gold|1200|91|eu1|ranked',
    'AC-3A7F|gold|1200|x|eu1|ranked',
    'AC-3A7F|gold|1200|7|EU1|ranked',
    'AC-3A7F|gold|1200|7|eu|ranked',
    'AC-3A7F|gold|1200|7|eu12|ranked',
    'AC-3A7F|gold|1200|7|eu1|',
    'AC-3A7F|gold|1200|7|eu1|Ranked',
    'AC-3A7F|gold|1200|7|eu1|banned',
    'AC-3A7F|gold|1200|7|eu1|ranked;',
]

MALFORMED = BAD_LINES * 2

_ACCT = re.compile(r"^AC-[0-9A-F]{4}$")
_REGION = re.compile(r"^[a-z]{2}[0-9]$")

FIELDS = ('id', 'acct', 'tier', 'points', 'idle', 'region', 'state', 'score')

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "players",
    "tiers",
    "asks",
    "shown",
    "cache_hits",
    "cache_misses",
    "top_tiers",
    "version",
}

CODES = ('bad_fields', 'bad_acct', 'bad_tier', 'bad_points', 'bad_idle', 'bad_region',
         'bad_state')


def make_lines(seed, n):
    """Deterministic batch of well formed standing rows."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        acct = rng.choice(ACCTS)
        if rng.random() < 0.10:
            acct = acct.lower()
        out.append("|".join((acct, rng.choice(TIERS), str(rng.choice(POINTS)),
                            str(rng.choice(IDLES)), rng.choice(REGIONS),
                            rng.choice(STATES))))
    return out


def bad_lines():
    """Broken lines spread over the seven refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def case_variant(seed, n):
    """The batch with every account spelled the other way."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split("|")
        parts[0] = parts[0].lower()
        out.append("|".join(parts))
    return out


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        acct, tier, points, idle, region, state = parts
        acct = acct.upper()
        if not _ACCT.match(acct):
            continue
        if tier not in TIERS:
            continue
        if not points.isdigit():
            continue
        points = int(points)
        if not 0 <= points <= 9000:
            continue
        if not idle.isdigit():
            continue
        idle = int(idle)
        if not 0 <= idle <= 90:
            continue
        if not _REGION.match(region):
            continue
        if state not in STATES:
            continue
        records.append({
            "id": len(records),
            "acct": acct,
            "tier": tier,
            "points": points,
            "idle": idle,
            "region": region,
            "state": state,
            "score": max(0, points - DECAY[tier] * idle),
        })
    return records


def sort_key(row):
    return (-row['score'], row['acct'], row['id'])


def reference_hits(records, spec):
    hits = [
        {name: row[name] for name in FIELDS}
        for row in records
        if row["tier"] == spec["tier"] and row["score"] >= spec["floor"]
    ]
    hits.sort(key=sort_key)
    return hits[: spec["take"]]


def spec_at(tier, floor, take):
    return {"tier": tier, "floor": floor, "take": take}


def make_specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(TIERS), rng.choice(FLOORS), take) for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"tier": TIERS[2], "floor": FLOORS[1]},
    {"tier": TIERS[2], "floor": FLOORS[1], "take": 5, "extra": 1},
    {"tier": "", "floor": FLOORS[1], "take": 5},
    {"tier": "platinum", "floor": FLOORS[1], "take": 5},
    {"tier": TIERS[2], "floor": FLOORS[1], "take": 0},
    {"tier": TIERS[2], "floor": FLOORS[1], "take": TAKE_MAX + 1},
    {"tier": TIERS[2], "floor": -1, "take": 5},
    {"tier": TIERS[2], "floor": 9001, "take": 5},
    {"tier": TIERS[2], "floor": True, "take": 5},
    {"tier": TIERS[2], "floor": FLOORS[1], "take": True},
    {"tier": 7, "floor": FLOORS[1], "take": 5},
]


def block_intake():
    lines = batch_with_rejects(21, CORPUS, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", BUILD_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(reference, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", QOPS_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, CORPUS, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", QOPS_ONE_MAX)]


def block_warm():
    lines = batch_with_rejects(45, CORPUS, BAD)
    reference = parse_reference(lines)
    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = [spec_at(TIERS[i % 3], FLOORS[i % 4], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(reference_hits(reference, spec)))
    return [
        ("warm ratio",
         round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO_MAX),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    reference = parse_reference(lines)
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"],
                         reference_hits(reference, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_QOPS_MAX),
        ("tenfold lines", len(large["index"]["records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", LARGE_MEM_MAX)]


def block_faulty():
    faulty = pipeline.build(bad_lines())
    report = pipeline.summarize(faulty)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
         "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception as exc:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
