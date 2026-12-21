import math
from collections import Counter

import pytest

from League_API.schedule_generator import (
    ScheduleError,
    generate_schedule,
    has_identical_opponents,
)


def teams(n):
    return [f"t{i}" for i in range(1, n + 1)]


VALID = [
    (10, 9, 3), (10, 9, 1), (10, 7, 2), (10, 6, 3), (10, 1, 1),
    (12, 7, 2), (12, 9, 3), (8, 5, 2), (6, 3, 1),
    (9, 6, 2), (9, 4, 1), (7, 4, 2), (11, 8, 3), (5, 4, 2),
]


@pytest.mark.parametrize("n,k,g", VALID)
@pytest.mark.parametrize("seed", range(5))
def test_valid_schedules(n, k, g, seed):
    ids = teams(n)
    games = generate_schedule(ids, k, g, seed=seed)

    # Every team plays exactly k games
    played = Counter()
    for game in games:
        played[game.home] += 1
        played[game.away] += 1
    assert all(played[t] == k for t in ids)

    # No pair plays twice, nobody plays themselves
    pairs = [frozenset((game.home, game.away)) for game in games]
    assert all(len(p) == 2 for p in pairs)
    assert len(set(pairs)) == len(pairs)

    # At most g games per team per week
    per_week = Counter((game.week, t) for game in games for t in (game.home, game.away))
    assert max(per_week.values()) <= g

    # Even team counts always fit in ceil(k / g) weeks
    weeks = {game.week for game in games}
    if n % 2 == 0:
        assert max(weeks) == math.ceil(k / g)
    assert weeks == set(range(1, max(weeks) + 1))

    # No two non-playing teams share an opponent list
    assert not has_identical_opponents(ids, [(game.home, game.away) for game in games])

    # Home/away balanced
    home = Counter(game.home for game in games)
    for t in ids:
        assert abs(home[t] - (k - home[t])) <= 2


def test_same_seed_same_schedule():
    assert generate_schedule(teams(10), 7, 2, seed=42) == generate_schedule(teams(10), 7, 2, seed=42)


@pytest.mark.parametrize("n,k,g,message", [
    (10, 8, 2, "not allowed"),       # n - 2
    (6, 4, 1, "not allowed"),        # n - 2
    (10, 10, 2, "at most 9"),        # more than n - 1
    (9, 5, 1, "must be even"),       # n * k odd
    (10, 7, 8, "cannot be more"),    # games per week > games
    (10, 0, 1, "at least 1 game"),
    (1, 1, 1, "At least 2 teams"),
])
def test_invalid_inputs(n, k, g, message):
    with pytest.raises(ScheduleError, match=message):
        generate_schedule(teams(n), k, g)


def test_duplicate_teams_rejected():
    with pytest.raises(ScheduleError, match="duplicates"):
        generate_schedule(["a", "a", "b", "c"], 1, 1)


def test_identical_opponents_detector():
    # a and b both play exactly c and d, and don't play each other
    pairs = [("a", "c"), ("a", "d"), ("b", "c"), ("b", "d")]
    assert has_identical_opponents(["a", "b", "c", "d"], pairs)
    assert not has_identical_opponents(["a", "b", "c", "d"], [("a", "b"), ("c", "d")])
