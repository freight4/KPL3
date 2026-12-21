"""Standings and tiebreakers. Pure Python, no database.

Teams are ordered by the season's tiebreaker list (Season_Settings.tiebreakers), applied NFL-style:
- Apply the criteria in order to a group of tied teams.
- When a criterion separates the group, the teams it puts on top are resolved first (starting again from
  the first criterion), then the rest are resolved, also starting again from the first criterion.
- If no criterion separates a group, the random draw decides it: each team's Team_Info.tiebreak_rank (lower
  wins), filled in by an admin running the draw live, or typed in by hand. The group is decided by the draw
  only if every team in it has a rank and no two share one; otherwise it is shown as tied with a draw pending.

Criteria (higher is better):
  win_pct        wins / games played
  point_diff     points scored minus points allowed
  opp_win_pct    opponents' combined win %, not counting their games against the team being ranked
  opp_seed       average seed of the opponents (1 = best), using a simple seeding by win % then point
                 differential, with tied teams sharing the average seed. Lower average seed is better.
  head_to_head   win % in games among the tied teams; used only if every tied team played every other one.
                 Otherwise, a team that beat all the others goes first (sweep), or a team that lost to all
                 the others goes last.
  points_scored  total points scored
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

DEFAULT_TIEBREAKERS = ["win_pct", "point_diff", "opp_win_pct", "opp_seed", "head_to_head", "points_scored"]
ALL_TIEBREAKERS = set(DEFAULT_TIEBREAKERS)

TIEBREAKER_LABELS = {
    "win_pct": "Win %",
    "point_diff": "Point differential",
    "opp_win_pct": "Opponents' win %",
    "opp_seed": "Opponents' seeding",
    "head_to_head": "Head-to-head",
    "points_scored": "Points scored",
    "draw": "Random draw",
}


@dataclass
class TeamRecord:
    team_id: str
    wins: int = 0
    losses: int = 0
    points_for: int = 0
    points_against: int = 0
    # one entry per game: (opponent_id, won, points_for, points_against)
    games: list[tuple[str, bool, int, int]] = field(default_factory=list)

    @property
    def played(self) -> int:
        return self.wins + self.losses

    @property
    def win_pct(self) -> float:
        return self.wins / self.played if self.played else 0.0

    @property
    def point_diff(self) -> int:
        return self.points_for - self.points_against


@dataclass
class StandingRow:
    rank: int
    team_id: str
    wins: int
    losses: int
    points_for: int
    points_against: int
    point_diff: int
    win_pct: float
    opp_win_pct: float
    opp_seed: float
    seed: float                 # simple seeding (win %, then PD), shared when tied
    separated_by: str | None    # criterion that put this team above the next one; None for the last team
    draw_pending: bool          # tied with neighbours and the draw has not decided it yet
    tie_group: list[str] | None # the teams in the unresolved tie, when draw_pending
    draw_rank: int | None = None  # this team's random-draw result (Team_Info.tiebreak_rank), if any


def build_records(team_ids: list[str], matches: list[dict]) -> dict[str, TeamRecord]:
    """matches: final regular-season games with home_id, away_id, home_score, away_score, winner_id."""
    records = {t: TeamRecord(t) for t in team_ids}
    for m in matches:
        home, away, winner = m["home_id"], m["away_id"], m["winner_id"]
        if home not in records or away not in records or winner not in (home, away):
            continue
        hs, as_ = int(m.get("home_score") or 0), int(m.get("away_score") or 0)
        for team, opp, pf, pa in ((home, away, hs, as_), (away, home, as_, hs)):
            r = records[team]
            won = winner == team
            r.wins += won
            r.losses += not won
            r.points_for += pf
            r.points_against += pa
            r.games.append((opp, won, pf, pa))
    return records


def simple_seeds(records: dict[str, TeamRecord]) -> dict[str, float]:
    """Seed by win %, then point differential; tied teams share the average seed."""
    order = sorted(records, key=lambda t: (records[t].win_pct, records[t].point_diff), reverse=True)
    seeds: dict[str, float] = {}
    i = 0
    while i < len(order):
        key = (records[order[i]].win_pct, records[order[i]].point_diff)
        j = i
        while j < len(order) and (records[order[j]].win_pct, records[order[j]].point_diff) == key:
            j += 1
        for t in order[i:j]:
            seeds[t] = (i + 1 + j) / 2
        i = j
    return seeds


def opp_win_pct(records: dict[str, TeamRecord], team: str) -> float:
    """Opponents' combined win %, not counting their games against `team`."""
    wins = games = 0
    for opp, won, _, _ in records[team].games:
        o = records[opp]
        # Remove the game(s) between `opp` and `team` from the opponent's record
        vs_team = [g for g in o.games if g[0] == team]
        wins += o.wins - sum(1 for g in vs_team if g[1])
        games += o.played - len(vs_team)
    return wins / games if games else 0.0


def opp_seed(records: dict[str, TeamRecord], seeds: dict[str, float], team: str) -> float:
    """Average seed of the team's opponents (one entry per game). Lower means a harder schedule."""
    opps = [opp for opp, _, _, _ in records[team].games]
    return sum(seeds[o] for o in opps) / len(opps) if opps else 0.0


def compute_standings(
    team_ids: list[str],
    matches: list[dict],
    tiebreakers: list[str] | None = None,
    draw_ranks: dict[str, int] | None = None,
) -> list[StandingRow]:
    """Ordered standings.

    draw_ranks: random-draw results by team (Team_Info.tiebreak_rank), lower wins. A tie that no criterion
    separates is decided by them when every team in it has a distinct rank.
    """
    tiebreakers = [c for c in (tiebreakers or DEFAULT_TIEBREAKERS) if c in ALL_TIEBREAKERS]
    if not tiebreakers or tiebreakers[0] != "win_pct":
        # Record always comes first: standings are ranked by record before any tiebreaker.
        tiebreakers = ["win_pct"] + [c for c in tiebreakers if c != "win_pct"]

    records = build_records(team_ids, matches)
    seeds = simple_seeds(records)
    owp = {t: opp_win_pct(records, t) for t in records}
    osd = {t: opp_seed(records, seeds, t) for t in records}

    value = {
        "win_pct": lambda t: records[t].win_pct,
        "point_diff": lambda t: records[t].point_diff,
        "opp_win_pct": lambda t: owp[t],
        "opp_seed": lambda t: -osd[t],
        "points_scored": lambda t: records[t].points_for,
    }

    draw_ranks = {t: r for t, r in (draw_ranks or {}).items() if r is not None}

    def beat(a: str, b: str) -> int:
        return sum(1 for opp, won, _, _ in records[a].games if opp == b and won)

    def played(a: str, b: str) -> bool:
        return any(opp == b for opp, _, _, _ in records[a].games)

    def head_to_head_tiers(group: list[str]) -> list[list[str]] | None:
        members = set(group)
        if all(played(a, b) for a, b in itertools.combinations(group, 2)):
            def h2h_pct(t):
                games = [(opp, won) for opp, won, _, _ in records[t].games if opp in members]
                return sum(won for _, won in games) / len(games) if games else 0.0
            return _tiers(group, h2h_pct)
        # Not everyone played everyone: sweep rule
        for t in group:
            others = members - {t}
            if all(beat(t, o) > 0 and beat(o, t) == 0 for o in others):
                return [[t], [x for x in group if x != t]]
        for t in group:
            others = members - {t}
            if all(beat(o, t) > 0 and beat(t, o) == 0 for o in others):
                return [[x for x in group if x != t], [t]]
        return None

    # Returns (ordered teams, separated_by between neighbours, pending tie groups)
    def resolve(group: list[str]) -> tuple[list[str], list[str | None], list[list[str]]]:
        if len(group) == 1:
            return group, [], []
        for criterion in tiebreakers:
            if criterion == "head_to_head":
                tiers = head_to_head_tiers(group)
            else:
                tiers = _tiers(group, value[criterion])
            if tiers and len(tiers) > 1:
                top = tiers[0]
                rest = [t for t in group if t not in top]
                top_order, top_sep, top_pending = resolve(top)
                rest_order, rest_sep, rest_pending = resolve(rest)
                return (
                    top_order + rest_order,
                    top_sep + [criterion] + rest_sep,
                    top_pending + rest_pending,
                )
        # Nothing separates them
        ranks = [draw_ranks.get(t) for t in group]
        if None not in ranks and len(set(ranks)) == len(ranks):
            drawn = sorted(group, key=lambda t: draw_ranks[t])
            return drawn, ["draw"] * (len(drawn) - 1), []
        ordered = sorted(group)
        return ordered, [None] * (len(ordered) - 1), [ordered]

    order, separated, pending = resolve(list(records))
    pending_of = {t: grp for grp in pending for t in grp}

    rows = []
    for i, t in enumerate(order):
        r = records[t]
        rows.append(StandingRow(
            rank=i + 1,
            team_id=t,
            wins=r.wins,
            losses=r.losses,
            points_for=r.points_for,
            points_against=r.points_against,
            point_diff=r.point_diff,
            win_pct=round(r.win_pct, 4),
            opp_win_pct=round(owp[t], 4),
            opp_seed=round(osd[t], 3),
            seed=seeds[t],
            separated_by=separated[i] if i < len(separated) else None,
            draw_pending=t in pending_of,
            tie_group=pending_of.get(t),
            draw_rank=draw_ranks.get(t),
        ))
    return rows


def _tiers(group: list[str], key) -> list[list[str]]:
    """Split `group` into tiers of equal `key`, best first."""
    buckets: dict = {}
    for t in group:
        buckets.setdefault(key(t), []).append(t)
    return [buckets[k] for k in sorted(buckets, reverse=True)]
