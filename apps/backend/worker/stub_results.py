"""FAKE results in the real format, so the apps can be built before the AI is ready.

Nothing here looks at the video. The punches are random (the same match always
gives the same ones); the statistics, scores and coach report are then calculated
from those punches with simplified versions of the Track 03 rules.
"""

import math
import random
from datetime import datetime, timezone
from statistics import mean
from uuid import NAMESPACE_URL, uuid5

import config
from contracts import DISCLAIMER

PUNCHES = {
    "jab": 8, "cross": 5, "lead_hook": 3, "rear_hook": 2,
    "lead_uppercut": 1, "rear_uppercut": 1, "unknown": 1,
}  # fmt: skip
OUTCOMES = {"potentially_landed": 7, "blocked": 6, "missed": 6, "uncertain": 2}
MAX_PUNCHES = 1500
COMBINATION_GAP_MS = 800
OTHER = {"P1": "P2", "P2": "P1"}


def _pick(rng: random.Random, weights: dict[str, int]) -> str:
    return rng.choices(list(weights), list(weights.values()))[0]


def punches_and_defenses(ctx) -> dict:
    """S6 to S9 together: who did what, when, and how it ended."""
    video = ctx.output_of("S0")
    rng = random.Random(str(ctx.match_id))
    found, time_ms = [], 1500
    while time_ms < video["duration_ms"] - 1000 and len(found) < MAX_PUNCHES:
        player = rng.choices(["P1", "P2"], [11, 9])[0]
        for _ in range(rng.choice([1, 1, 2, 2, 3])):
            if time_ms >= video["duration_ms"] - 1000:
                break
            punch = _pick(rng, PUNCHES)
            outcome = _pick(rng, OUTCOMES)
            defense = None
            if outcome in ("blocked", "missed") and rng.random() < 0.6:
                defense = {
                    "blocked": rng.choice(["block", "high_guard"]),
                    "missed": rng.choice(["slip", "weave", "parry"]),
                }[outcome]
            found.append(
                {
                    "player_id": player,
                    "peak_ms": time_ms,
                    "punch_type": punch,
                    "outcome": outcome,
                    "target_zone": rng.choice(["head", "head", "head", "body"]),
                    "defense_type": defense,
                    "confidences": {
                        name: round(rng.uniform(0.55, 0.97), 2)
                        for name in ("spot", "type", "hand", "target", "outcome")
                    },
                }
            )
            time_ms += rng.randint(350, 700)
        time_ms += rng.randint(900, 3200)
    return {"found": found}


def events_and_combinations(ctx) -> dict:
    """S10: put the punches into rounds, give them ids, and find combinations."""
    inputs = ctx.read_inputs()
    rounds = inputs["rounds"]
    fps = min(ctx.output_of("S0").get("original_fps") or 30, 60)
    models = {"spotter": "stub", "classifier": "stub", "outcome": "stub"}

    def make(kind, player, peak, before, after, number, confidence, **values):
        frame = round(peak * fps / 1000)
        name = f"bas:{ctx.job_id}:{kind}:{player}:{frame}"
        empty = dict.fromkeys(
            ["punch_type", "hand", "hand_side", "target_zone", "outcome",
             "defense_type", "related_event_id", "combination_id"]
        )  # fmt: skip
        return {
            **empty,
            "event_id": str(uuid5(NAMESPACE_URL, name)),
            "round_number": number,
            "player_id": player,
            "opponent_id": OTHER[player],
            "event_type": kind,
            "start_time_ms": peak - before,
            "peak_time_ms": peak,
            "end_time_ms": peak + after,
            "start_frame": round((peak - before) * fps / 1000),
            "peak_frame": frame,
            "end_frame": round((peak + after) * fps / 1000),
            "confidence": confidence,
            "source_model_version": models,
            "flags": ["stub"],
            **values,
        }

    events = []
    for raw in ctx.output_of("S9")["found"]:
        peak, number = raw["peak_ms"], None
        if rounds:
            inside = [r for r in rounds if r["start_ms"] <= peak < r["end_ms"]]
            if not inside:
                continue  # between the rounds
            number = inside[0]["round_number"]
        kind = raw["punch_type"]
        hand = "unknown"
        if kind != "unknown":
            hand = "lead" if kind == "jab" or kind.startswith("lead") else "rear"
        punch = make(
            "punch", raw["player_id"], peak, 200, 230, number,
            round(mean(raw["confidences"].values()), 2),
            confidences=raw["confidences"], punch_type=kind, hand=hand,
            hand_side={"lead": "left", "rear": "right"}.get(hand, "unknown"),
            target_zone=raw["target_zone"], outcome=raw["outcome"],
        )  # fmt: skip
        events.append(punch)
        if raw["defense_type"]:
            sure = raw["confidences"]["outcome"]
            events.append(
                make(
                    "defense", OTHER[raw["player_id"]], peak + 40, 150, 150, number,
                    sure, confidences={"type": sure},
                    defense_type=raw["defense_type"],
                    related_event_id=punch["event_id"],
                )
            )  # fmt: skip
    return {
        "events": events,
        "combinations": _combinations(events, ctx.job_id),
        "inputs": inputs,
    }


def _combinations(events: list[dict], job_id) -> list[dict]:
    """Two or more quick punches of one boxer, not interrupted by a landed one."""
    groups, open_group = [], {}
    for e in events:
        if e["event_type"] != "punch":
            continue
        player = e["player_id"]
        last = open_group.get(player)
        if (
            last
            and last[-1]["round_number"] == e["round_number"]
            and e["peak_time_ms"] - last[-1]["peak_time_ms"] <= COMBINATION_GAP_MS
        ):
            last.append(e)
        else:
            open_group[player] = [e]
            groups.append(open_group[player])
        if e["outcome"] == "potentially_landed":
            open_group.pop(OTHER[player], None)
    result = []
    for group in groups:
        if len(group) < 2:
            continue
        first = group[0]
        name = f"bas:{job_id}:combination:{first['player_id']}:{first['peak_frame']}"
        combination_id = str(uuid5(NAMESPACE_URL, name))
        for e in group:
            e["combination_id"] = combination_id
        result.append(
            {
                "combination_id": combination_id,
                "player_id": first["player_id"],
                "round_number": first["round_number"],
                "event_ids": [e["event_id"] for e in group],
                "pattern": "-".join(e["punch_type"] for e in group),
                "start_time_ms": first["start_time_ms"],
                "end_time_ms": group[-1]["end_time_ms"],
            }
        )
    return result


# ---------- S11: statistics ----------


def _metrics(events, combinations, player, seconds, rng, by_round_rates) -> list[dict]:
    punches = [e for e in events if e["event_type"] == "punch"]
    mine = [e for e in punches if e["player_id"] == player]
    theirs = [e for e in punches if e["player_id"] != player]
    known = [e for e in mine if e["outcome"] != "uncertain"]
    their_known = [e for e in theirs if e["outcome"] != "uncertain"]
    typed = [e for e in mine if e["punch_type"] != "unknown"]
    defenses = [
        e for e in events if e["event_type"] == "defense" and e["player_id"] == player
    ]
    combos = [c for c in combinations if c["player_id"] == player]
    result = []

    def add(key, unit, top, bottom=None, *, sample, of=None, confidence=0.8):
        if bottom is None:
            value = top
        else:
            value = top / bottom if bottom else None  # never divide by zero
        coverage = 1.0 if of is None else (sample / of if of else 0.0)
        result.append(
            {
                "metric_key": key,
                "value": None if value is None else round(value, 4),
                "unit": unit,
                "numerator": None if bottom is None else round(top, 4),
                "denominator": None if bottom is None else round(bottom, 4),
                "sample_size": sample,
                "coverage": round(coverage, 4),
                "reliability": round(min(1, sample / 20) * coverage * confidence, 4),
                "definition_ref": f"track_03/{key}",
            }
        )

    def count(items, name, value):
        return sum(e[name] == value for e in items)

    n = len(mine)
    add("M01", "count", n, sample=n)
    add("M02", "per_min", n, seconds / 60, sample=n)
    for i, kind in enumerate(list(PUNCHES)[:6]):
        add(f"M{i + 3:02}", "count", count(typed, "punch_type", kind),
            sample=len(typed), of=n)  # fmt: skip
    add("M09", "ratio", count(typed, "hand", "lead"), len(typed),
        sample=len(typed), of=n)  # fmt: skip
    add("M10", "ratio", count(mine, "target_zone", "head"), n, sample=n)
    for key, outcome in (
        ("M11", "potentially_landed"), ("M12", "blocked"), ("M13", "missed"),
    ):  # fmt: skip
        add(key, "ratio", count(known, "outcome", outcome), len(known),
            sample=len(known), of=n)  # fmt: skip
    add("M14", "count", len(combos), sample=len(combos))
    add("M15", "count", sum(len(c["event_ids"]) for c in combos), len(combos),
        sample=len(combos))  # fmt: skip
    add("M16", "ratio", count(mine, "combination_id", None), n, sample=n)
    # M17 and M20 to M23 need body positions. Here they are simply random.
    add("M17", "ratio", rng.uniform(0.4, 0.85) * seconds, seconds, sample=int(seconds))
    active = [e for e in defenses if e["defense_type"] != "high_guard"]
    add("M18", "count", len(active), sample=len(defenses))
    add("M19", "ratio", len(defenses), len(theirs), sample=len(theirs))
    add("M20", "ms", rng.uniform(280, 520), sample=n)
    add("M21", "ratio", rng.uniform(0.3, 0.7) * seconds, seconds, sample=int(seconds))
    add("M22", "torso_units", rng.uniform(1.2, 2.2) * seconds, sample=int(seconds))
    add("M23", "torso_units", rng.uniform(1.4, 2.6), sample=int(seconds))
    add("M24", "ratio", count(their_known, "outcome", "missed"), len(their_known),
        sample=len(their_known), of=len(theirs))  # fmt: skip
    if len(by_round_rates) >= 2:
        add("M25", "ratio", by_round_rates[-1], by_round_rates[0], sample=n)
    else:
        add("M25", "ratio", 0, 0, sample=0)
    return result


def value_of(metrics: list[dict], key: str) -> float | None:
    return next(m["value"] for m in metrics if m["metric_key"] == key)


def statistics(ctx) -> dict:
    data = ctx.output_of("S10")
    events, combos = data["events"], data["combinations"]
    rounds = data["inputs"]["rounds"]
    seconds = {r["round_number"]: (r["end_ms"] - r["start_ms"]) / 1000 for r in rounds}
    total = sum(seconds.values()) or ctx.output_of("S0")["duration_ms"] / 1000

    players = []
    for player in ("P1", "P2"):
        rng = random.Random(f"{ctx.match_id}{player}")
        by_round = {}
        for number, length in seconds.items():
            by_round[str(number)] = _metrics(
                [e for e in events if e["round_number"] == number],
                [c for c in combos if c["round_number"] == number],
                player, length, rng, [],
            )  # fmt: skip
        rates = [value_of(m, "M02") or 0 for m in by_round.values()]
        whole = _metrics(events, combos, player, total, rng, rates)
        players.append({"player_id": player, "match": whole, "by_round": by_round})

    comparisons = []
    p1, p2 = players
    pairs = [(0, p1["match"], p2["match"])]
    pairs += [(int(n), p1["by_round"][n], p2["by_round"][n]) for n in p1["by_round"]]
    for number, left, right in pairs:
        for a, b in zip(left, right, strict=False):
            missing = a["value"] is None or b["value"] is None
            comparisons.append(
                {
                    "metric_key": a["metric_key"],
                    "round_number": number,
                    "p1": a["value"],
                    "p2": b["value"],
                    "diff": None if missing else round(a["value"] - b["value"], 4),
                }
            )
    return {
        "analytics": {
            "metrics_catalog_version": "1.0.0",
            "rounds": rounds,
            "players": players,
            "comparisons": comparisons,
        }
    }


# ---------- S12: scoring suggestion ----------


def scoring(ctx) -> dict:
    data = ctx.output_of("S10")
    p1, p2 = ctx.output_of("S11")["analytics"]["players"]
    officiated = {e["round_number"] for e in data["inputs"]["officiating_events"]}
    result = []
    for r in data["inputs"]["rounds"]:
        number = r["round_number"]
        chances = {"P1": [], "P2": []}  # how likely each punch was a quality blow
        weights = {}
        for e in data["events"]:
            if e["round_number"] == number and e["outcome"] == "potentially_landed":
                q = e["confidences"]["outcome"] * e["confidences"]["target"]
                chances[e["player_id"]].append(q)
                weights[e["event_id"]] = q
        expected = {p: sum(q) for p, q in chances.items()}
        spread = {p: sum(x * (1 - x) for x in q) for p, q in chances.items()}
        diff = expected["P1"] - expected["P2"]
        a, b = p1["by_round"][str(number)], p2["by_round"][str(number)]
        rate1, rate2 = value_of(a, "M02") or 0, value_of(b, "M02") or 0
        forced = (value_of(a, "M24") or 0) - (value_of(b, "M24") or 0)
        both = rate1 + rate2
        domination = mean([(rate1 - rate2) / both if both else 0, forced])

        if abs(diff) >= 2 and abs(diff) > 1.96 * math.sqrt(sum(spread.values())):
            criterion, lead, confidence = "quality_blows", diff, 0.75
        elif abs(domination) >= 0.25:
            criterion, lead, confidence = "domination", domination, 0.55
        else:
            criterion, lead, confidence = "too_close", 0, 0.3
        winner = "too_close" if not lead else ("P1" if lead > 0 else "P2")
        evidence = {"domination_index": round(domination, 4)}
        for p in ("P1", "P2"):
            margin = 1.96 * math.sqrt(spread[p])
            evidence[f"quality_blows_{p}"] = round(expected[p], 2)
            evidence[f"quality_blows_{p}_ci95"] = [
                round(max(0, expected[p] - margin), 2),
                round(expected[p] + margin, 2),
            ]
        result.append(
            {
                "round_number": number,
                "ruleset_id": data["inputs"]["ruleset_id"],
                "ruleset_version": "1.0.0",
                "candidate_winner": winner,
                "suggested_score": (
                    {winner: 10, OTHER[winner]: 9} if winner in OTHER else None
                ),
                "decisive_criterion": criterion,
                "confidence": confidence,
                "evidence": evidence,
                "evidence_event_ids": sorted(weights, key=weights.get)[::-1][:10],
                "review_required": winner == "too_close" or number in officiated,
                "disclaimer_code": DISCLAIMER,
                "engine_version": config.PIPELINE_RELEASE,
            }
        )
    return {"ai_round_assessments": result}


# ---------- S13: coach report ----------

# rule: (kind, metric, test, smallest sample, which punches prove it, texts, exercises)
RULES = {
    "W04": ("weakness", "M10", lambda v: v > 0.85, 20,
            lambda e: e["target_zone"] == "head",
            ("التركيز على الرأس فقط", "نسبة اللكمات الموجهة للرأس {v}."),
            ("Head hunting", "Share of punches aimed at the head: {v}."), ["EX-BODY"]),
    "W05": ("weakness", "M25", lambda v: v < 0.7, 1, lambda e: True,
            ("هبوط الإنتاج في آخر جولة", "معدل آخر جولة إلى أول جولة {v}."),
            ("Output drops late", "Last round rate against the first: {v}."),
            ["EX-CONDITIONING"]),
    "W06": ("weakness", "M13", lambda v: v > 0.33, 20,
            lambda e: e["outcome"] == "missed",
            ("لكمات ضائعة كثيرة", "نسبة اللكمات الضائعة {v}."),
            ("Many missed punches", "Share of missed punches: {v}."), ["EX-DISTANCE"]),
    "W08": ("weakness", "M16", lambda v: v > 0.8, 20,
            lambda e: e["combination_id"] is None,
            ("الاعتماد على اللكمة المفردة", "نسبة اللكمات المفردة {v}."),
            ("Mostly single punches", "Share of single punches: {v}."), ["EX-COMBOS"]),
    "S01": ("strength", "M11", lambda v: v >= 0.33, 10,
            lambda e: e["outcome"] == "potentially_landed",
            ("دقة جيدة", "نسبة اللكمات التي يُحتمل أنها أصابت {v}."),
            ("Good accuracy", "Share of potentially landed punches: {v}."), []),
    "S03": ("strength", "M14", lambda v: v >= 8, 8,
            lambda e: e["combination_id"] is not None,
            ("استخدام جيد للسلاسل", "عدد السلاسل {v}."),
            ("Good use of combinations", "Combinations: {v}."), []),
}  # fmt: skip
ADVICE = {
    "ar": ("تدريب مقترح", "تدرّب على التمرين {x} لمعالجة: {t}."),
    "en": ("Suggested training", "Practice exercise {x} to work on: {t}."),
}
NOTES = {
    "ar": ["بيانات تجريبية وليست تحليلاً حقيقياً.", "هذا التقرير مساعد للمدرب فقط."],
    "en": [
        "Placeholder data, not a real analysis.",
        "This report only assists a coach.",
    ],
}


def coach(ctx) -> dict:
    events = ctx.output_of("S10")["events"]
    reports = []
    for player in ctx.output_of("S11")["analytics"]["players"]:
        mine = [
            e
            for e in events
            if e["player_id"] == player["player_id"] and e["event_type"] == "punch"
        ]
        metrics = {m["metric_key"]: m for m in player["match"]}
        for number, lang in enumerate(("ar", "en")):
            items, skipped = [], []
            for rule, (kind, key, test, least, proves, *texts, drills) in RULES.items():
                metric = metrics[key]
                if metric["value"] is None or metric["sample_size"] < least:
                    skipped.append(rule)
                    continue
                proof = sorted(filter(proves, mine), key=lambda e: -e["confidence"])[:3]
                if not test(metric["value"]) or not proof:
                    continue
                title, text = texts[number]
                item = {
                    "item_id": rule,
                    "kind": kind,
                    "rule_id": rule,
                    "title": title,
                    "text": text.format(v=f"{metric['value']:g}"),
                    "metric_refs": [key],
                    "evidence": [
                        {
                            "event_id": e["event_id"],
                            "time_ms": e["peak_time_ms"],
                            "round_number": e["round_number"],
                        }
                        for e in proof
                    ],
                    "exercise_ids": drills,
                    "reliability": metric["reliability"],
                }
                items.append(item)
                if drills:
                    heading, advice = ADVICE[lang]
                    items.append(
                        {
                            **item,
                            "item_id": f"{rule}-R",
                            "kind": "recommendation",
                            "title": heading,
                            "text": advice.format(x=drills[0], t=title),
                        }
                    )
            reports.append(
                {
                    "player_id": player["player_id"],
                    "language": lang,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "items": items,
                    "skipped_rules": skipped,
                    "disclaimers": [*NOTES[lang], DISCLAIMER],
                }
            )
    return {"coach_reports": reports}
