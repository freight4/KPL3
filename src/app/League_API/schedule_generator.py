"""Regular-season schedule generator. Pure Python, no database.

Rules:
- Each team plays exactly `games_per_team` (k) games, each against a different opponent (k <= n - 1).
- A team plays at most `games_per_week` (g) games in a week, over ceil(k / g) weeks when possible.
- n * k must be even (every game has two teams).
- k = n - 2 is refused: every team would miss exactly one opponent, and two teams that miss each other
  would always have identical opponent lists, which the standings tiebreakers cannot separate.
- No schedule is returned in which two teams that don't play each other have the same opponents.
- Home and away games are balanced for every team.

With an even number of teams, the schedule is made of round-robin rounds (each a full set of games in which
every team plays once), so every week is exactly g games for everyone. With an odd number of teams, a
random schedule is built and split into weeks; if the weeks can't hold every game, an extra week is added.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass


class ScheduleError(ValueError):
    """Inputs for which no schedule can be made, with a message for the admin."""


@dataclass(frozen=True)
class Game:
    week: int
    home: str
    away: str


MAX_ATTEMPTS = 2000


def validate(n: int, games_per_team: int, games_per_week: int) -> None:
    k, g = games_per_team, games_per_week
    if n < 2:
        raise ScheduleError("At least 2 teams are needed to make a schedule.")
    if k < 1:
        raise ScheduleError("Each team must play at least 1 game.")
    if k > n - 1:
        raise ScheduleError(f"With {n} teams, each team can play at most {n - 1} games (one per opponent).")
    if (n * k) % 2:
        raise ScheduleError(
            f"{n} teams playing {k} games each is impossible: the total number of team-games ({n * k}) "
            f"must be even. Try {k - 1} or {k + 1} games."
        )
    if n >= 4 and k == n - 2:
        raise ScheduleError(
            f"{k} games with {n} teams is not allowed: every team would miss exactly one opponent, and teams "
            f"that miss each other would have identical schedules, so a tie between them could only be "
            f"settled by a draw. Use {n - 1} games (everyone plays everyone) or {n - 3} or fewer."
        )
    if g < 1:
        raise ScheduleError("Games per week must be at least 1.")
    if g > k:
        raise ScheduleError("Games per week cannot be more than the number of games per team.")


def generate_schedule(
    team_ids: list[str],
    games_per_team: int,
    games_per_week: int,
    seed: int | None = None,
) -> list[Game]:
    """Return every game of the regular season, sorted by week."""
    teams = list(dict.fromkeys(team_ids))
    if len(teams) != len(team_ids):
        raise ScheduleError("The team list contains duplicates.")
    n, k, g = len(teams), games_per_team, games_per_week
    validate(n, k, g)
    rng = random.Random(seed)

    for _ in range(MAX_ATTEMPTS):
        if n % 2 == 0:
            weeks = _even_schedule(teams, k, g, rng)
        else:
            edges = _random_regular_graph(teams, k, rng)
            if edges is None:
                continue
            weeks = _split_into_weeks(edges, teams, k, g, rng)
        if weeks is None:
            continue
        pairs = [pair for week in weeks for pair in week]
        if has_identical_opponents(teams, pairs):
            continue
        return _orient(weeks, teams, rng)

    raise ScheduleError("Could not build a schedule for these settings. Try again or change the numbers.")


# ---------------------------------------------------------------------------------------------------------
# Even number of teams: round-robin rounds


def _round_robin_rounds(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Circle method: n - 1 rounds, each pairing every team exactly once (n even)."""
    n = len(teams)
    fixed, rotating = teams[0], teams[1:]
    rounds = []
    for _ in range(n - 1):
        line = [fixed] + rotating
        rounds.append([(line[i], line[n - 1 - i]) for i in range(n // 2)])
        rotating = rotating[-1:] + rotating[:-1]
    return rounds


def _even_schedule(teams, k, g, rng):
    shuffled = teams[:]
    rng.shuffle(shuffled)
    rounds = _round_robin_rounds(shuffled)
    chosen = rng.sample(rounds, k)          # any k rounds: every team plays exactly k distinct opponents
    return [
        [pair for rnd in chosen[i:i + g] for pair in rnd]
        for i in range(0, k, g)
    ]


# ---------------------------------------------------------------------------------------------------------
# Odd number of teams: random regular graph, then split into weeks


def _random_regular_graph(teams, k, rng):
    """A random k-regular set of pairings, or None if this attempt got stuck."""
    n = len(teams)
    # For large k, build the complement (who does NOT play whom) instead: it is sparser and easier.
    degree = k if k <= (n - 1) // 2 else n - 1 - k
    deg = {t: 0 for t in teams}
    edges = set()
    pairs = list(itertools.combinations(teams, 2))
    rng.shuffle(pairs)
    for a, b in pairs:
        if deg[a] < degree and deg[b] < degree:
            edges.add(frozenset((a, b)))
            deg[a] += 1
            deg[b] += 1
    if any(d != degree for d in deg.values()):
        return None
    if degree != k:
        edges = {frozenset(p) for p in itertools.combinations(teams, 2)} - edges
    return [tuple(e) for e in edges]


def _split_into_weeks(edges, teams, k, g, rng):
    """Put every game in a week so that no team plays more than g games in a week."""
    base_weeks = math.ceil(k / g)
    for weeks_count in range(base_weeks, base_weeks + k + 1):
        for _ in range(50):
            order = edges[:]
            rng.shuffle(order)
            load = [{t: 0 for t in teams} for _ in range(weeks_count)]
            weeks = [[] for _ in range(weeks_count)]
            ok = True
            for a, b in order:
                open_weeks = [w for w in range(weeks_count) if load[w][a] < g and load[w][b] < g]
                if not open_weeks:
                    ok = False
                    break
                # Fill the emptiest week first, so games are spread evenly
                w = min(open_weeks, key=lambda w: (load[w][a] + load[w][b], len(weeks[w]), rng.random()))
                weeks[w].append((a, b))
                load[w][a] += 1
                load[w][b] += 1
            if ok:
                return [w for w in weeks if w]
    return None


# ---------------------------------------------------------------------------------------------------------
# Checks and home/away


def opponents(teams: list[str], pairs) -> dict[str, frozenset]:
    opp = {t: set() for t in teams}
    for a, b in pairs:
        opp[a].add(b)
        opp[b].add(a)
    return {t: frozenset(o) for t, o in opp.items()}


def has_identical_opponents(teams: list[str], pairs) -> bool:
    """True if two teams that don't play each other have exactly the same opponents."""
    opp = opponents(teams, pairs)
    for a, b in itertools.combinations(teams, 2):
        if b not in opp[a] and opp[a] == opp[b]:
            return True
    return False


def _orient(weeks, teams, rng) -> list[Game]:
    """Choose home and away for every game so each team's home count is as even as possible."""
    games = [[a, b, w + 1] for w, week in enumerate(weeks) for a, b in week]
    rng.shuffle(games)
    home = {t: 0 for t in teams}
    for game in games:
        a, b, _ = game
        if home[b] < home[a] or (home[b] == home[a] and rng.random() < 0.5):
            game[0], game[1] = b, a
        home[game[0]] += 1

    # Flip games where the home team has at least 2 more home games than the away team
    changed = True
    while changed:
        changed = False
        for game in games:
            a, b, _ = game
            if home[a] - home[b] >= 2:
                game[0], game[1] = b, a
                home[a] -= 1
                home[b] += 1
                changed = True

    return sorted((Game(week=w, home=a, away=b) for a, b, w in games), key=lambda x: (x.week, x.home, x.away))
