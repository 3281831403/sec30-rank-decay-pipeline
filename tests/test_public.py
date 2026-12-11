"""Decayed standing boards.

Targets:
  accuracy      overlap against an independent reading, positions exact
  latency       question units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, boards and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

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

CAPACITIES = (0, 2, 4, 6)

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


from decayboard import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert report["players"] == len({row["acct"] for row in parse_reference(
        make_lines(11, 46))})
    assert sum(report["reject_reasons"].values()) == BAD


def test_hit_shape_and_ranking():
    lines = make_lines(12, 120)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(TIERS[2], FLOORS[0], 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = reference_hits(reference, spec)
    assert isinstance(hits, list)
    assert hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["id"], int) and not isinstance(hit["id"], bool)
        assert hit["tier"] == TIERS[2]
    assert [sort_key(hit) for hit in hits] == [sort_key(hit) for hit in want]


def test_floor_narrows_the_board():
    lines = make_lines(13, 160)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(TIERS[1], FLOORS[2], 8)
    got = [hit["id"] for hit in pipeline.search(state, spec)["hits"]]
    want = [hit["id"] for hit in reference_hits(reference, spec)]
    assert got == want
    assert all(hit["score"] >= FLOORS[2]
               for hit in pipeline.search(state, spec)["hits"])


def test_broken_lines_stay_out_of_the_payload():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    assert report["players"] == len({row["acct"] for row in parse_reference(good)})


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "3"
    assert report["accepted"] == 40
    assert isinstance(report["top_tiers"], list)
    assert len(report["top_tiers"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
