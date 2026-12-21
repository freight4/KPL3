import pytest

from League_API.bracket import (
    BracketError,
    apply_pick,
    build_bracket,
    current_picker,
    next_slot,
    standard_order,
    wins_needed,
)


def seeds(n):
    return [f"s{i}" for i in range(1, n + 1)]


def pairs(slots, round_=1):
    return [(s.home_seed, s.away_seed) for s in slots if s.round == round_]


def test_standard_order():
    assert standard_order(4) == [1, 4, 2, 3]
    assert standard_order(8) == [1, 8, 4, 5, 2, 7, 3, 6]


def test_locked_four():
    slots = build_bracket(seeds(4), "locked")
    assert pairs(slots) == [(1, 4), (2, 3)]
    final = [s for s in slots if s.round == 2]
    assert len(final) == 1 and final[0].home_id is None


def test_locked_eight():
    assert pairs(build_bracket(seeds(8))) == [(1, 8), (4, 5), (2, 7), (3, 6)]


def test_byes_go_to_top_seeds():
    slots = build_bracket(seeds(6), "locked")
    assert pairs(slots) == [(4, 5), (3, 6)]
    round2 = [(s.home_seed, s.away_seed) for s in slots if s.round == 2]
    assert round2 == [(1, None), (2, None)]


def test_next_slot():
    assert next_slot(1, 1) == (2, 1, "home")
    assert next_slot(1, 2) == (2, 1, "away")
    assert next_slot(1, 3) == (2, 2, "home")


def test_wins_needed():
    assert wins_needed(1) == 1
    assert wins_needed(3) == 2
    assert wins_needed(5) == 3


def test_select_four_top_seed_picks_two():
    ids = seeds(4)
    slots = build_bracket(ids, "select")
    round1 = [s for s in slots if s.round == 1]
    assert all(s.home_id is None for s in round1)
    assert current_picker(ids, round1) == 1

    apply_pick(ids, round1, 1, 2)
    assert sorted(pairs(round1)) == [(1, 2), (3, 4)]
    assert current_picker(ids, round1) is None


def test_select_eight_order_of_picks():
    ids = seeds(8)
    round1 = [s for s in build_bracket(ids, "select") if s.round == 1]
    apply_pick(ids, round1, 1, 5)
    assert current_picker(ids, round1) == 2
    apply_pick(ids, round1, 2, 3)
    assert current_picker(ids, round1) == 4
    apply_pick(ids, round1, 4, 8)            # 6 and 7 are paired automatically
    assert sorted(pairs(round1)) == [(1, 5), (2, 3), (4, 8), (6, 7)]
    assert current_picker(ids, round1) is None


def test_select_wrong_turn_and_taken_opponent():
    ids = seeds(8)
    round1 = [s for s in build_bracket(ids, "select") if s.round == 1]
    with pytest.raises(BracketError, match="turn"):
        apply_pick(ids, round1, 2, 5)
    apply_pick(ids, round1, 1, 5)
    with pytest.raises(BracketError, match="not available"):
        apply_pick(ids, round1, 2, 5)


def test_select_with_byes_only_round_one_teams_pick():
    ids = seeds(6)                            # 1 and 2 have byes; 3-6 play round 1
    round1 = [s for s in build_bracket(ids, "select") if s.round == 1]
    assert current_picker(ids, round1) == 3
    apply_pick(ids, round1, 3, 4)
    assert sorted(pairs(round1)) == [(3, 4), (5, 6)]


def test_select_with_only_two_round_one_teams_pairs_them():
    slots = build_bracket(seeds(3), "select")  # 1 has a bye; 2 and 3 must play
    assert pairs(slots) == [(2, 3)]


def test_too_few_teams():
    with pytest.raises(BracketError):
        build_bracket(["only"])


# ---- round names and best-of per round ----

from League_API.bracket import best_of_by_round, round_names  # noqa: E402


def test_round_names():
    assert round_names(2) == ["Final"]
    assert round_names(4) == ["Semifinals", "Final"]
    assert round_names(6) == ["Round of 6", "Semifinals", "Final"]
    assert round_names(8) == ["Quarterfinals", "Semifinals", "Final"]
    assert round_names(12) == ["Round of 12", "Quarterfinals", "Semifinals", "Final"]


def test_best_of_by_round():
    assert best_of_by_round(3, 6) == [3, 3, 3]
    assert best_of_by_round([1, 3, 3], 6) == [1, 3, 3]
    with pytest.raises(BracketError):
        best_of_by_round([1, 3], 6)
