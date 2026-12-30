import copy
import json
from pathlib import Path

import pytest

from scripts import check_ai_file

EXAMPLE = Path(__file__).parent.parent / "examples" / "ai-results.json"


@pytest.fixture()
def data():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def test_the_example_for_the_ai_teams_is_correct(data):
    assert check_ai_file.problems_in(data) == []
    assert data["events"] and data["combinations"] and data["coach_reports"]


def test_problems_are_named(data):
    wrong = copy.deepcopy(data)
    wrong["events"][0]["punch_type"] = "hook"
    del wrong["events"][1]["confidence"]
    first, second = check_ai_file.problems_in(wrong)
    assert first.startswith("events > 0 > punch_type")
    assert second.startswith("events > 1 > confidence")


def test_event_outside_its_round(data):
    data["analytics"]["rounds"][0]["end_ms"] = 1
    assert "outside round 1" in check_ai_file.problems_in(data)[0]


def test_the_command(data, tmp_path, monkeypatch, capsys):
    file = tmp_path / "results.json"
    monkeypatch.setattr("sys.argv", ["check", str(file)])
    with pytest.raises(SystemExit, match="no file"):
        check_ai_file.main()
    file.write_text("{oops", encoding="utf-8")
    with pytest.raises(SystemExit, match="not a correct JSON"):
        check_ai_file.main()
    file.write_text(json.dumps([]), encoding="utf-8")
    with pytest.raises(SystemExit, match="not correct yet"):
        check_ai_file.main()
    file.write_text(json.dumps(data), encoding="utf-8-sig")  # as Windows saves it
    check_ai_file.main()
    assert "The format is correct" in capsys.readouterr().out
