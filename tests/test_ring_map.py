import json
from pathlib import Path

import pytest
from conftest import register_and_login, start

import db as db_module
from scripts import import_ring_map
from worker import stages

API = "/api/v1"
EXAMPLE = Path(__file__).parent.parent / "examples" / "ring-map.json"
CORNERS = {
    "far": {"x_norm": 0.556, "y_norm": 0.544},
    "right": {"x_norm": 0.979, "y_norm": 0.696},
    "near": {"x_norm": 0.487, "y_norm": 1.532},  # below the picture
    "left": {"x_norm": 0.195, "y_norm": 0.671},
}


def code(r):
    return r.status_code, r.json()["code"]


def at(time_ms, p1, p2, seen=True):
    return {
        "time_ms": time_ms, "P1": p1, "P2": p2,
        "P1_seen": seen and p1 is not None, "P2_seen": seen and p2 is not None,
    }  # fmt: skip


CENTRE, NEARLY, ROPES = [0.5, 0.5], [0.6, 0.5], [0.95, 0.5]
POSITIONS = [
    at(0, ROPES, CENTRE),
    at(100, ROPES, CENTRE),
    at(200, NEARLY, CENTRE),
    at(1000, CENTRE, ROPES),
    at(1100, None, ROPES),
]


@pytest.fixture()
def url(client, owner, video):
    return f"{API}/matches/{video[0]}"


@pytest.fixture()
def load(client, video, monkeypatch, tmp_path):
    """Runs the import command."""
    monkeypatch.setattr(import_ring_map, "SessionLocal", client.new_session)

    def run(positions=None, file=None):
        if file is None:
            file = tmp_path / "map.json"
            file.write_text(json.dumps({"positions": positions, "summary": {"x": 1}}))
        monkeypatch.setattr("sys.argv", ["x", str(file), "--match", video[0]])
        import_ring_map.main()

    return run


def read(client, headers, url, **params):
    r = client.get(f"{url}/results/ring-map", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- the corners ----------


def test_corners(client, owner, url):
    corners = f"{url}/ring-corners"
    assert code(client.get(corners, headers=owner)) == (404, "ring_corners_not_set")
    assert client.put(corners, json=CORNERS, headers=owner).json() == CORNERS
    assert client.get(corners, headers=owner).json() == CORNERS
    stranger = register_and_login(client, "stranger@example.com")
    assert code(client.get(corners, headers=stranger)) == (404, "match_not_found")
    r = client.put(corners, json=CORNERS, headers=stranger)
    assert code(r) == (404, "match_not_found")


def swapped(a, b):
    return {**CORNERS, a: CORNERS[b], b: CORNERS[a]}


@pytest.mark.parametrize(
    "corners",
    [
        swapped("left", "right"),  # would show the ring in a mirror
        swapped("far", "right"),  # the sides would cross
        {**CORNERS, "left": CORNERS["far"]},
        {k: {"x_norm": 0.5, "y_norm": 0.5} for k in CORNERS},
        {**CORNERS, "near": {"x_norm": 0.5, "y_norm": 99}},
        {k: v for k, v in CORNERS.items() if k != "near"},
    ],
)
def test_impossible_corners(client, owner, url, corners):
    r = client.put(f"{url}/ring-corners", json=corners, headers=owner)
    assert code(r) == (422, "validation_error")


# ---------- the map ----------


def test_numbers(client, owner, url, load):
    r = client.get(f"{url}/results/ring-map", headers=owner)
    assert code(r) == (404, "ring_map_not_ready")
    load(POSITIONS)
    result = read(client, owner, url, every_ms=40)
    assert result["match"] == {
        "coverage": 0.8,  # 4 of 5
        "nearer_centre": {"P1": 0.25, "P2": 0.75},
        "near_ropes": {"P1": 0.5, "P2": 0.25},
    }
    assert result["positions"] == POSITIONS
    assert result["by_round"] == {} and not result["is_placeholder"]
    assert result["near_ropes_limit"] == 0.18


def test_only_the_rounds_count(client, owner, url, load):
    load(POSITIONS)
    rounds = [
        {"round_number": 1, "start_ms": 0, "end_ms": 200},
        {"round_number": 2, "start_ms": 1000, "end_ms": 2000},
        {"round_number": 3, "start_ms": 5000, "end_ms": 6000},
    ]
    client.put(f"{url}/rounds", json={"rounds": rounds}, headers=owner)
    result = read(client, owner, url)
    assert result["by_round"]["1"]["near_ropes"] == {"P1": 1, "P2": 0}
    assert result["by_round"]["2"]["coverage"] == 0.5
    empty = {"P1": None, "P2": None}
    assert result["by_round"]["3"] == {
        "coverage": 0, "nearer_centre": empty, "near_ropes": empty,
    }  # fmt: skip
    assert result["match"]["near_ropes"] == {"P1": 0.6667, "P2": 0.3333}


def test_fewer_positions_but_the_same_numbers(client, owner, url, load):
    load(POSITIONS)
    all_of_them, few = (read(client, owner, url, every_ms=n) for n in (40, 1000))
    assert [p["time_ms"] for p in few["positions"]] == [0, 1000]
    assert few["match"] == all_of_them["match"]
    r = client.get(f"{url}/results/ring-map?every_ms=1", headers=owner)
    assert r.status_code == 422


def test_the_real_example(client, owner, url, load):
    load(file=EXAMPLE)
    result = read(client, owner, url)
    assert len(result["positions"]) == 231
    assert result["match"]["nearer_centre"]["P2"] > 0.95
    assert result["match"]["near_ropes"]["P1"] == pytest.approx(0.62, abs=0.02)


def test_edited_corners_are_noticed(client, owner, url, load):
    client.put(f"{url}/ring-corners", json=CORNERS, headers=owner)
    load(POSITIONS)
    assert not read(client, owner, url)["corners_changed"]
    moved = {**CORNERS, "far": {"x_norm": 0.55, "y_norm": 0.5}}
    client.put(f"{url}/ring-corners", json=moved, headers=owner)
    assert read(client, owner, url)["corners_changed"]
    load(POSITIONS[:2])  # a new map replaces the old one
    result = read(client, owner, url)
    assert not result["corners_changed"] and len(result["positions"]) == 1


def test_private(client, owner, url, load):
    load(POSITIONS)
    stranger = register_and_login(client, "stranger@example.com")
    r = client.get(f"{url}/results/ring-map", headers=stranger)
    assert code(r) == (404, "match_not_found")


@pytest.mark.parametrize(
    "positions, message",
    [
        (POSITIONS[::-1], "in order"),
        ([at(0, [0.5], CENTRE), at(1, CENTRE, CENTRE)], "P1"),
        ([at(0, [9, 9], CENTRE), at(1, CENTRE, CENTRE)], "P1"),
        ([], "positions"),
        (None, "positions"),
    ],
)
def test_wrong_files(load, positions, message):
    with pytest.raises(SystemExit, match=message):
        load(positions)


def test_import_problems(load, tmp_path, client, owner, url):
    with pytest.raises(SystemExit, match="no file"):
        load(file=tmp_path / "nothing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("[1]")
    with pytest.raises(SystemExit, match="not a file from ring_map"):
        load(file=bad)
    client.delete(url, headers=owner)
    with pytest.raises(SystemExit, match="no match"):
        load(POSITIONS)


def test_the_worker_can_make_the_map(client, owner, url, video, queue, monkeypatch):
    """How the AI team connects it: S9 also returns "ring_map"."""
    seen = {}
    s9 = stages.STAGES["S9"]

    def with_map(ctx):
        seen["corners"] = ctx.read_inputs()["ring_corners"]
        ring_map = {"model_version": "real-1", "positions": POSITIONS}
        return {**s9(ctx), "ring_map": ring_map}

    client.put(f"{url}/ring-corners", json=CORNERS, headers=owner)
    monkeypatch.setitem(stages.STAGES, "S9", with_map)
    start(client, owner, video)
    queue.work()
    assert seen["corners"] == CORNERS
    assert read(client, owner, url)["model_version"] == "real-1"

    # the next analysis has no map: the old one stays
    monkeypatch.setitem(stages.STAGES, "S9", s9)
    start(client, owner, video)
    queue.work()
    assert read(client, owner, url)["model_version"] == "real-1"


def test_a_wrong_map_from_the_worker(client, owner, url, video, queue, monkeypatch):
    s9 = stages.STAGES["S9"]
    wrong = {"model_version": "x", "positions": [{"time_ms": -1}]}
    monkeypatch.setitem(stages.STAGES, "S9", lambda c: {**s9(c), "ring_map": wrong})
    job = start(client, owner, video).json()
    queue.work()
    job = client.get(f"{API}/jobs/{job['id']}", headers=owner).json()
    assert (job["status"], job["error_code"]) == ("failed", "CONTRACT_VIOLATION")
    assert db_module.SessionLocal is client.new_session
