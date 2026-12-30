"""Checks a file with AI results before it is connected to the backend.

    uv run python -m scripts.check_ai_file results.json

It checks the format, not whether the results are true. The AI teams can also use it
without the backend: put this file next to contracts.py, then
"pip install pydantic" and "python check_ai_file.py results.json".
"""

import json
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from contracts import Results

SHOWN = 10


def problems_in(data: object) -> list[str]:
    try:
        results = Results.model_validate(data)
    except ValidationError as exc:
        return [
            f"{' > '.join(map(str, e['loc'])) or 'whole file'}: {e['msg']}"
            for e in exc.errors()
        ]
    found = []
    times = {r.round_number: r for r in results.analytics.rounds}
    for n, event in enumerate(results.events):
        r = times.get(event.round_number) if event.round_number else None
        if r and not r.start_ms <= event.peak_time_ms < r.end_ms:
            found.append(
                f"events > {n}: peak_time_ms {event.peak_time_ms} is outside "
                f"round {event.round_number}"
            )
    if {p.player_id for p in results.analytics.players} != {"P1", "P2"}:
        found.append("analytics > players: there must be one P1 and one P2")
    return found


def summary(data: dict) -> str:
    punches = Counter(
        e["player_id"] for e in data["events"] if e["event_type"] == "punch"
    )
    return (
        f"Punches: P1 {punches['P1']}, P2 {punches['P2']}. "
        f"Rounds: {len(data['analytics']['rounds'])}. "
        f"Combinations: {len(data['combinations'])}. "
        f"Coach reports: {len(data['coach_reports'])}."
    )


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Write the file name, for example: results.json")
    path = Path(sys.argv[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        sys.exit(f"There is no file {path}")
    except ValueError as exc:
        sys.exit(f"This is not a correct JSON file: {exc}")
    problems = problems_in(data)
    if problems:
        print(f"{len(problems)} problems found:")
        for problem in problems[:SHOWN]:
            print("  -", problem)
        if len(problems) > SHOWN:
            print(f"  ... and {len(problems) - SHOWN} more")
        sys.exit("The format is not correct yet")
    print("The format is correct.")
    print(summary(data))


if __name__ == "__main__":
    main()
