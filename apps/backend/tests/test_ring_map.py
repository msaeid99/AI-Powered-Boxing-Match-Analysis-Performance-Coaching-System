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
        "pressure": {"P1": 0, "P2": 0},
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
        "pressure": empty,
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
    assert result["match"]["pressure"]["P1"] == pytest.approx(0.15, abs=0.02)
    assert result["match"]["pressure"]["P2"] == pytest.approx(0.37, abs=0.02)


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


# ---------- pressure and key moments ----------


def walk(start_ms, ms, p1, p2, v1=0.0, v2=0.0):
    """Both on one line, P1 left of P2. The speeds are in ring sides per second."""
    steps = range(0, ms, 100)
    return [
        at(start_ms + t, [p1 + v1 * t / 1000, 0.5], [p2 + v2 * t / 1000, 0.5])
        for t in steps
    ]


@pytest.mark.parametrize(
    "v1, v2, expected",
    [
        (0.1, 0.1, {"P1": 1, "P2": 0}),  # red walks forward, blue backs up
        (-0.1, -0.1, {"P1": 0, "P2": 1}),
        (0.1, -0.1, {"P1": 0, "P2": 0}),  # both walk forward
        (0.1, 0, {"P1": 0, "P2": 0}),  # blue stays where he is
        (-0.1, 0.1, {"P1": 0, "P2": 0}),  # both back up
        (0.02, 0.02, {"P1": 0, "P2": 0}),  # too slow, only shaking
    ],
)
def test_pressure(client, owner, url, load, v1, v2, expected):
    load(walk(0, 2000, 0.4, 0.6, v1, v2))
    assert read(client, owner, url)["match"]["pressure"] == expected


def test_pressure_does_not_depend_on_the_direction(client, owner, url, load):
    """The same walk from the near to the far corner."""
    load(
        [
            at(t, [0.8 - t / 2e4, 0.8 - t / 2e4], [0.6 - t / 2e4, 0.6 - t / 2e4])
            for t in range(0, 2000, 100)
        ]
    )
    result = read(client, owner, url)["match"]["pressure"]
    assert result == {"P1": 1, "P2": 0}


def test_the_break_between_rounds_is_no_pressure(client, owner, url, load):
    # Between the rounds both walked to another place.
    load(walk(0, 1000, 0.3, 0.5) + walk(61_000, 1000, 0.6, 0.8))
    rounds = [
        {"round_number": 1, "start_ms": 0, "end_ms": 1000},
        {"round_number": 2, "start_ms": 61_000, "end_ms": 62_000},
    ]
    client.put(f"{url}/rounds", json={"rounds": rounds}, headers=owner)
    assert read(client, owner, url)["match"]["pressure"] == {"P1": 0, "P2": 0}


def moments(client, headers, url, **params):
    r = client.get(f"{url}/results/moments", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_moments(client, owner, url, load):
    r = client.get(f"{url}/results/moments", headers=owner)
    assert code(r) == (404, "ring_map_not_ready")
    load(
        walk(5000, 3000, 0.5, 0.95)  # blue is stuck near the ropes for 3 seconds
        + walk(8000, 4000, 0.4, 0.6)  # nothing special
        + walk(12_000, 2000, 0.6, 0.75, -0.1, -0.1)  # blue pushes
        + walk(14_000, 1000, 0.05, 0.5)  # red near the ropes, but too short
        + walk(15_000, 1000, 0.4, 0.6)
    )
    ropes, pressure = moments(client, owner, url)
    assert ropes == {
        "kind": "near_ropes", "player_id": "P2", "round_number": None,
        "start_ms": 5000, "end_ms": 7900,
        "clip_start_ms": 4000, "clip_end_ms": 8900,
    }  # fmt: skip
    assert (pressure["kind"], pressure["player_id"]) == ("pressure", "P2")
    assert pressure["start_ms"] == 12_000
    [clearest] = moments(client, owner, url, limit=1)
    assert clearest in (ropes, pressure)


def test_one_moment_is_not_shown_twice(client, owner, url, load):
    """Red pushes blue along the ropes: that is one moment, not two."""
    load(walk(0, 3000, 0.4, 0.83, 0.05, 0.05) + walk(3000, 1000, 0.4, 0.6))
    assert len(moments(client, owner, url)) == 1


def test_a_long_moment_has_a_short_clip(client, owner, url, load):
    load(walk(0, 40_000, 0.5, 0.95))
    [moment] = moments(client, owner, url)
    assert moment["end_ms"] == 39_900
    assert (moment["clip_start_ms"], moment["clip_end_ms"]) == (0, 15_000)


def test_moments_stay_in_their_round(client, owner, url, load):
    load(walk(0, 10_000, 0.5, 0.95))
    rounds = [
        {"round_number": 1, "start_ms": 0, "end_ms": 4000},
        {"round_number": 2, "start_ms": 5000, "end_ms": 10_000},
    ]
    client.put(f"{url}/rounds", json={"rounds": rounds}, headers=owner)
    found = moments(client, owner, url)
    assert [(m["round_number"], m["start_ms"]) for m in found] == [(1, 0), (2, 5000)]
    stranger = register_and_login(client, "stranger@example.com")
    r = client.get(f"{url}/results/moments", headers=stranger)
    assert code(r) == (404, "match_not_found")


def test_hidden_for_a_moment(client, owner, url, load):
    """A short time without a position does not end a moment, a long one does."""
    positions = walk(0, 7000, 0.5, 0.95)
    for hidden_ms, count in ((400, 1), (1500, 2)):
        shown = [
            {**p, "P2": None, "P2_seen": False}
            if 2500 <= p["time_ms"] < 2500 + hidden_ms
            else p
            for p in positions
        ]
        load(shown)
        assert len(moments(client, owner, url)) == count


def test_moments_of_the_real_match(client, owner, url, load):
    load(file=EXAMPLE)
    found = moments(client, owner, url, limit=50)
    assert 5 <= len(found) <= 20
    for m in found:
        assert m["start_ms"] < m["end_ms"] and m["clip_start_ms"] < m["clip_end_ms"]
        assert m["clip_end_ms"] - m["clip_start_ms"] <= 15_000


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
