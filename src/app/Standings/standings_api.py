"""Standings tab: standings and tiebreakers, season settings, the tiebreak draw, and the playoff bracket.

Pure logic (tiebreakers, bracket math) comes first, then the database helpers, then the endpoints.
Schedule/schedule_api.py imports the match helpers and bracket updates from here; this file must not
import from Schedule.
"""

from __future__ import annotations

import itertools
import json
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from websocket_manager import manager
from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin, require_user

from .standings_schema import DrawRequest, PlayoffGenerateRequest, PlayoffPickRequest, SettingsUpdate

router = APIRouter()


# ==================================================================================================
# Standings and tiebreakers (no database)
# ==================================================================================================
# Teams are ordered by the season's tiebreaker list (Season_Settings.tiebreakers), applied NFL-style:
# - Apply the criteria in order to a group of tied teams.
# - When a criterion separates the group, the teams it puts on top are resolved first (starting again from
#   the first criterion), then the rest are resolved, also starting again from the first criterion.
# - If no criterion separates a group, the random draw decides it: each team's Team_Info.tiebreak_rank (lower
#   wins), filled in by an admin running the draw live, or typed in by hand. The group is decided by the draw
#   only if every team in it has a rank and no two share one; otherwise it is shown as tied with a draw pending.
#
# Criteria (higher is better):
#   win_pct        wins / games played
#   point_diff     points scored minus points allowed
#   opp_win_pct    opponents' combined win %, not counting their games against the team being ranked
#   opp_seed       average seed of the opponents (1 = best), using a simple seeding by win % then point
#                  differential, with tied teams sharing the average seed. Lower average seed is better.
#   head_to_head   win % in games among the tied teams; used only if every tied team played every other one.
#                  Otherwise, a team that beat all the others goes first (sweep), or a team that lost to all
#                  the others goes last.
#   points_scored  total points scored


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


# ==================================================================================================
# Playoff bracket (no database)
# ==================================================================================================
# The bracket has a power-of-two number of positions. When fewer teams qualify, the top seeds get byes and
# start in round 2.
#
# Seeding modes:
# - locked: the standard bracket (4 teams: 1v4, 2v3; 8 teams: 1v8, 4v5, 2v7, 3v6).
# - select: picks start in the first round seed 1 plays in (the "pick round").
#   * No byes (2, 4, 8, 16 teams): the pick round is round 1. Seed 1 picks any team, then the next highest
#     unpaired seed picks, and so on.
#   * With byes: the round-1 games among the teams without a bye are fixed (standard pairing, e.g. 6 teams:
#     3 v 6 and 4 v 5) and the pick round is round 2. Its entrants are the bye seeds and the winner of each
#     round-1 game. Seed 1 picks another bye seed or a "winner of X v Y", then the next highest unpaired bye seed
#     picks, and so on (e.g. 5 teams: seed 1 picks seed 2, seed 3 or the winner of 4 v 5).
#   When two entrants are left, or no unpaired seed is left to pick, the rest are paired best against worst.
#   Each pair takes its picker's slot in the standard bracket, or the first free slot if that one is taken.
#   Until it is paired, a round-1 game has no playoff_slot (NULL), so its winner isn't placed yet.
#
# Rounds and slots are numbered from 1. The winner of round r, slot s goes to round r + 1, slot ceil(s / 2), as
# the home team if s is odd and the away team if s is even.


class BracketError(ValueError):
    pass


@dataclass
class Slot:
    round: int
    slot: int
    home_id: str | None = None
    away_id: str | None = None
    home_seed: int | None = None
    away_seed: int | None = None


def bracket_size(teams: int) -> int:
    return 1 << max(1, math.ceil(math.log2(teams)))


def standard_order(size: int) -> list[int]:
    """Seeds in bracket order, e.g. 8 -> [1, 8, 4, 5, 2, 7, 3, 6]."""
    order = [1, 2]
    while len(order) < size:
        n = len(order) * 2
        order = [x for s in order for x in (s, n + 1 - s)]
    return order


def rounds_count(size: int) -> int:
    return int(math.log2(size))


def wins_needed(best_of: int) -> int:
    return best_of // 2 + 1


def round_names(teams: int) -> list[str]:
    """Name of each round, first round first, by the number of teams still in it.

    6 teams -> ["Round of 6", "Semifinals", "Final"] (seeds 1 and 2 have byes in the round of 6).
    """
    size = bracket_size(teams)
    names = []
    for r in range(1, rounds_count(size) + 1):
        left = teams if r == 1 else size >> (r - 1)
        names.append({2: "Final", 4: "Semifinals", 8: "Quarterfinals"}.get(left, f"Round of {left}"))
    return names


def best_of_by_round(best_of: int | list[int], teams: int) -> list[int]:
    """One best-of per round. A single number applies to every round."""
    rounds = rounds_count(bracket_size(teams))
    if isinstance(best_of, int):
        return [best_of] * rounds
    if len(best_of) != rounds:
        raise BracketError(f"{teams} teams play {rounds} rounds: give one best-of per round.")
    return list(best_of)


def week_dates(start: date | str | None, week: int) -> dict:
    """Date range of regular-season week N: 7 days from start + 7 * (N - 1). TBD (None) until the start is set."""
    if not start:
        return {"start": None, "end": None}
    if isinstance(start, str):
        start = date.fromisoformat(start)
    first = start + timedelta(days=7 * (week - 1))
    return {"start": first.isoformat(), "end": (first + timedelta(days=6)).isoformat()}


def playoff_dates(settings: dict, rounds: int, regular_weeks: int) -> list[dict]:
    """Date range of each playoff round, first round first: {start, end, default}.

    A round the admin has set uses those dates. Otherwise rounds 1 and 2 (unless that round is the final) default
    to the week after the regular season, and every other round is TBD (start and end None) until it's set.
    """
    stored = settings.get("playoff_round_dates") or []
    after = week_dates(settings.get("season_start_date"), regular_weeks + 1) if regular_weeks else None
    out = []
    for r in range(rounds):
        chosen = stored[r] if r < len(stored) else None
        if chosen and (chosen.get("start") or chosen.get("end")):
            out.append({"start": chosen.get("start"), "end": chosen.get("end"), "default": False})
        elif r < 2 and r < rounds - 1 and after and after["start"]:
            out.append({**after, "default": True})
        else:
            out.append({"start": None, "end": None, "default": False})
    return out


def regular_week_count(cursor, season: str) -> int:
    cursor.execute(
        "SELECT MAX(week) AS weeks FROM Matchup WHERE draft_season = %s AND stage = 'regular'",
        (season,)
    )
    row = cursor.fetchone()
    return (row["weeks"] or 0) if row else 0


def build_bracket(seeded_ids: list[str], mode: str = "locked") -> list[Slot]:
    """All slots of the bracket. seeded_ids[0] is seed 1.

    In select mode, round-1 slots between non-bye teams are left empty until picks are made.
    """
    p = len(seeded_ids)
    if p < 2:
        raise BracketError("At least 2 teams are needed for a playoff bracket.")
    if mode not in ("locked", "select"):
        raise BracketError("Seeding mode must be 'locked' or 'select'.")
    size = bracket_size(p)
    order = standard_order(size)
    slots = {
        (r, s): Slot(r, s)
        for r in range(1, rounds_count(size) + 1)
        for s in range(1, size // (2 ** r) + 1)
    }

    has_byes = size > p
    for s in range(1, size // 2 + 1):
        top, bottom = order[2 * s - 2], order[2 * s - 1]
        if bottom > p:
            # Bye: the seed goes straight to round 2 (in select mode, once it is paired)
            if mode == "locked":
                _place(slots, 2, s, seeded_ids[top - 1], top, size)
            del slots[(1, s)]
        elif mode == "locked" or has_byes:
            # Round-1 game: locked mode, or select mode with byes (fixed pairing, placed when paired)
            slot = slots.pop((1, s))
            slot.home_id, slot.home_seed = seeded_ids[top - 1], top
            slot.away_id, slot.away_seed = seeded_ids[bottom - 1], bottom
            if mode == "select":
                slot.slot = None
            slots[(1, s)] = slot

    result = sorted(slots.values(), key=lambda x: (x.round, x.slot or 0))
    if mode == "select":
        _auto_pair(seeded_ids, result)   # nothing to pick (e.g. 2 or 3 teams): pair them now
    return result


def _place(slots, round_: int, slot_in_previous: int, team: str, seed: int, size: int) -> None:
    """Put the winner of (round_ - 1, slot_in_previous) into round `round_`."""
    if round_ > rounds_count(size):
        return
    target = slots[(round_, math.ceil(slot_in_previous / 2))]
    if slot_in_previous % 2:
        target.home_id, target.home_seed = team, seed
    else:
        target.away_id, target.away_seed = team, seed


def next_slot(round_: int, slot: int) -> tuple[int, int, str]:
    """Where the winner of (round_, slot) goes: (round, slot, 'home' or 'away')."""
    return round_ + 1, math.ceil(slot / 2), "home" if slot % 2 else "away"


# ---------------------------------------------------------------------------------------------------------
# Select mode
#
# An entrant of the pick round is a seed (int) or, with byes, a round-1 game, named by its top seed. A pick names
# any seed: a seed playing in a round-1 game stands for that game.


def pick_round(teams: int) -> int:
    """The first round seed 1 plays in: 1 with no byes, else 2."""
    return 1 if bracket_size(teams) == teams else 2


def select_entrants(seeded_ids: list[str], slots: list[Slot]) -> list[dict]:
    """Entrants of the pick round, best first: {seed, game (the round-1 Slot or None), paired}."""
    p = len(seeded_ids)
    if pick_round(p) == 1:
        paired = {x for s in slots if s.round == 1 for x in (s.home_seed, s.away_seed) if x}
        return [{"seed": n, "game": None, "paired": n in paired} for n in range(1, p + 1)]
    byes = bracket_size(p) - p
    in_round2 = {x for s in slots if s.round == 2 for x in (s.home_seed, s.away_seed) if x}
    entrants = [{"seed": n, "game": None, "paired": n in in_round2} for n in range(1, byes + 1)]
    for g in sorted((s for s in slots if s.round == 1), key=lambda g: g.home_seed):
        entrants.append({"seed": g.home_seed, "game": g, "paired": g.slot is not None})
    return entrants


def current_picker(seeded_ids: list[str], slots: list[Slot]) -> int | None:
    """Seed whose turn it is to pick, or None when the pick round is set (or nothing is left to choose)."""
    unpaired = [e for e in select_entrants(seeded_ids, slots) if not e["paired"]]
    pickers = [e["seed"] for e in unpaired if e["game"] is None]
    if len(unpaired) <= 2 or not pickers:
        return None
    return min(pickers)


def apply_pick(seeded_ids: list[str], slots: list[Slot], picker_seed: int,
               opponent_seed: int) -> tuple[list[Slot], list[Slot]]:
    """Record `picker_seed` choosing `opponent_seed` (a seed in a round-1 game picks that game). Pairs the rest
    when nothing is left to choose. Returns the slots changed by the pick, and by the automatic pairing."""
    if current_picker(seeded_ids, slots) != picker_seed:
        raise BracketError("It is not this seed's turn to pick.")
    unpaired = [e for e in select_entrants(seeded_ids, slots) if not e["paired"]]
    picker = next(e for e in unpaired if e["seed"] == picker_seed and e["game"] is None)
    opponent = next((e for e in unpaired if e is not picker and (
        e["seed"] == opponent_seed if e["game"] is None
        else opponent_seed in (e["game"].home_seed, e["game"].away_seed))), None)
    if opponent is None:
        raise BracketError("That opponent is not available.")
    picked = _pair(seeded_ids, slots, picker, opponent)
    return picked, _auto_pair(seeded_ids, slots)


def entrant_label(entrant: dict, seeded_ids: list[str], names: dict[str, dict]) -> str:
    def team(n):
        return f"({n}) {(names.get(seeded_ids[n - 1]) or {}).get('team_name') or seeded_ids[n - 1]}"
    g = entrant["game"]
    return team(entrant["seed"]) if g is None else f"Winner of {team(g.home_seed)} v {team(g.away_seed)}"


def _auto_pair(seeded_ids: list[str], slots: list[Slot]) -> list[Slot]:
    """Pair the remaining entrants best against worst once no one is left to pick."""
    changed = []
    while current_picker(seeded_ids, slots) is None:
        unpaired = [e for e in select_entrants(seeded_ids, slots) if not e["paired"]]
        if len(unpaired) < 2:
            break
        changed += _pair(seeded_ids, slots, unpaired[0], unpaired[-1])
    return changed


def _pair(seeded_ids: list[str], slots: list[Slot], a: dict, b: dict) -> list[Slot]:
    """Put entrants a (the picker, or the better seed) and b into one pairing of the pick round."""
    p = len(seeded_ids)
    size = bracket_size(p)
    order = standard_order(size)
    rnd = pick_round(p)
    span = 2 ** rnd   # standard-order positions per pick-round slot

    def taken(k: int) -> bool:
        if rnd == 1:
            slot = next(s for s in slots if s.round == 1 and s.slot == k)
            return slot.home_id is not None
        slot = next(s for s in slots if s.round == 2 and s.slot == k)
        return bool(slot.home_id or slot.away_id) or any(
            s.round == 1 and s.slot in (2 * k - 1, 2 * k) for s in slots)

    free = [k for k in range(1, size // span + 1) if not taken(k)]
    own = order.index(a["seed"]) // span + 1
    k = own if own in free else free[0]

    changed = []
    if rnd == 1:
        target = next(s for s in slots if s.round == 1 and s.slot == k)
        target.home_id, target.home_seed = seeded_ids[a["seed"] - 1], a["seed"]
        target.away_id, target.away_seed = seeded_ids[b["seed"] - 1], b["seed"]
        return [target]
    target = next(s for s in slots if s.round == 2 and s.slot == k)
    for entrant, side, game_slot in ((a, "home", 2 * k - 1), (b, "away", 2 * k)):
        if entrant["game"] is None:
            setattr(target, f"{side}_id", seeded_ids[entrant["seed"] - 1])
            setattr(target, f"{side}_seed", entrant["seed"])
            if target not in changed:
                changed.append(target)
        else:
            entrant["game"].slot = game_slot
            changed.append(entrant["game"])
    return changed


def picks_started(seeded_ids: list[str], slots: list[Slot]) -> bool:
    """Has any pick been made? (A bracket with nothing to pick never counts as started.)"""
    if current_picker(seeded_ids, build_bracket(seeded_ids, "select")) is None:
        return False
    return any(e["paired"] for e in select_entrants(seeded_ids, slots))


# ==================================================================================================
# Database helpers (shared with Schedule/schedule_api.py)
# ==================================================================================================


MATCH_COLUMNS = """
    match_id, draft_season, stage, week, home_id, away_id, home_seed, away_seed,
    playoff_round, playoff_slot, best_of, status, home_score, away_score,
    home_wins, away_wins, games, winner_id, reported_by, reported_at, finalized_by
"""


def _json(value):
    if value is None or isinstance(value, (list, dict)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode()
    return json.loads(value)


def serialize(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, datetime):
            value = value.isoformat()
        elif isinstance(value, date):
            value = value.isoformat()
        elif key in ("games", "payload", "tiebreakers", "playoff_seeds", "playoff_best_of_rounds", "playoff_round_dates"):
            value = _json(value)
        out[key] = value
    return out


def season_teams(cursor, season: str) -> dict[str, dict]:
    """Coaches in the season (Team_Info rows that are not Guests and have a team name), by discord_id."""
    cursor.execute(
        """
        SELECT discord_id, discord_name, team_name, role
        FROM Team_Info
        WHERE draft_season = %s
          AND role <> 'Guest'
          AND team_name IS NOT NULL AND team_name <> ''
        ORDER BY team_name
        """,
        (season,)
    )
    return {row["discord_id"]: row for row in cursor.fetchall()}


def team_names(cursor, season: str) -> dict[str, dict]:
    """Every Team_Info row in the season, by discord_id (for labelling matches)."""
    cursor.execute(
        "SELECT discord_id, discord_name, team_name FROM Team_Info WHERE draft_season = %s",
        (season,)
    )
    return {row["discord_id"]: row for row in cursor.fetchall()}


def get_settings(cursor, season: str) -> dict:
    cursor.execute("SELECT * FROM Season_Settings WHERE draft_season = %s", (season,))
    row = cursor.fetchone()
    if not row:
        return {
            "draft_season": season,
            "games_per_team": None,
            "games_per_week": None,
            "season_start_date": None,
            "playoff_teams": None,
            "playoff_best_of": 3,
            "playoff_best_of_rounds": None,
            "playoff_round_dates": None,
            "playoff_seeding_mode": "locked",
            "playoff_seeds": None,
            "tiebreakers": list(DEFAULT_TIEBREAKERS),
            "locked": False,
            "exists": False,
        }
    row = serialize(row)
    row["locked"] = bool(row["locked"])
    row["exists"] = True
    return row


def upsert_settings(cursor, season: str, **fields) -> None:
    current = get_settings(cursor, season)
    merged = {**current, **{k: v for k, v in fields.items() if v is not None}}
    cursor.execute(
        """
        INSERT INTO Season_Settings
            (draft_season, games_per_team, games_per_week, season_start_date, playoff_teams, playoff_best_of,
             playoff_best_of_rounds, playoff_round_dates, playoff_seeding_mode, playoff_seeds, tiebreakers, locked)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            games_per_team = VALUES(games_per_team),
            games_per_week = VALUES(games_per_week),
            season_start_date = VALUES(season_start_date),
            playoff_teams = VALUES(playoff_teams),
            playoff_best_of = VALUES(playoff_best_of),
            playoff_best_of_rounds = VALUES(playoff_best_of_rounds),
            playoff_round_dates = VALUES(playoff_round_dates),
            playoff_seeding_mode = VALUES(playoff_seeding_mode),
            playoff_seeds = VALUES(playoff_seeds),
            tiebreakers = VALUES(tiebreakers),
            locked = VALUES(locked)
        """,
        (
            season,
            merged["games_per_team"] or 0,
            merged["games_per_week"] or 0,
            merged["season_start_date"],
            merged["playoff_teams"],
            merged["playoff_best_of"],
            json.dumps(merged["playoff_best_of_rounds"]) if merged["playoff_best_of_rounds"] is not None else None,
            json.dumps(merged["playoff_round_dates"]) if merged["playoff_round_dates"] is not None else None,
            merged["playoff_seeding_mode"],
            json.dumps(merged["playoff_seeds"]) if merged["playoff_seeds"] is not None else None,
            json.dumps(merged["tiebreakers"]),
            int(bool(merged["locked"])),
        )
    )


def get_matches(cursor, season: str, stage: str | None = None) -> list[dict]:
    query = f"SELECT {MATCH_COLUMNS} FROM Matchup WHERE draft_season = %s"
    params: list = [season]
    if stage:
        query += " AND stage = %s"
        params.append(stage)
    query += " ORDER BY stage, week, playoff_round, playoff_slot, match_id"
    cursor.execute(query, params)
    return [serialize(r) for r in cursor.fetchall()]


def get_match(cursor, match_id: int, for_update: bool = False) -> dict | None:
    cursor.execute(
        f"SELECT {MATCH_COLUMNS} FROM Matchup WHERE match_id = %s" + (" FOR UPDATE" if for_update else ""),
        (match_id,)
    )
    row = cursor.fetchone()
    return serialize(row) if row else None


def label_matches(matches: list[dict], names: dict[str, dict]) -> list[dict]:
    for m in matches:
        for side in ("home", "away"):
            info = names.get(m.get(f"{side}_id")) or {}
            m[f"{side}_team"] = info.get("team_name")
            m[f"{side}_discord"] = info.get("discord_name")
    return matches


def regular_season_done(cursor, season: str) -> bool:
    """True when no regular-season game is still unplayed."""
    cursor.execute(
        "SELECT COUNT(*) AS remaining FROM Matchup WHERE draft_season = %s AND stage = 'regular' AND status = 'scheduled'",
        (season,)
    )
    return not cursor.fetchone()["remaining"]


def bracket_projected(cursor, season: str) -> bool:
    """Are the playoff matchups still projections from the current standings?

    Yes while regular-season games remain, while a tie among the playoff teams is waiting for the draw, or
    while the bracket's seeds no longer match the standings (reseed needed). Once any playoff game has a
    score, the bracket is in play and nothing is projected.
    """
    settings = get_settings(cursor, season)
    seeds = settings["playoff_seeds"]
    if not seeds:
        return False
    cursor.execute(
        "SELECT COUNT(*) AS played FROM Matchup WHERE draft_season = %s AND stage = 'playoff' "
        "AND (status <> 'scheduled' OR games IS NOT NULL)",
        (season,)
    )
    if cursor.fetchone()["played"]:
        return False
    if not regular_season_done(cursor, season):
        return True
    top = season_standings(cursor, season)[:len(seeds)]
    return any(r["draw_pending"] for r in top) or [r["team_id"] for r in top] != seeds


def present_matches(cursor, season: str, matches: list[dict]) -> list[dict]:
    """Prepare matches for the pages: team names, playoff round names, and status 'projected' for playoff
    games whose teams are not settled yet (see bracket_projected). The database keeps status 'scheduled'."""
    label_matches(matches, team_names(cursor, season))
    if not any(m["stage"] == "playoff" for m in matches):
        return matches
    settings = get_settings(cursor, season)
    names = round_names(settings["playoff_teams"]) if settings["playoff_teams"] else []
    projected = bracket_projected(cursor, season)
    for m in matches:
        if m["stage"] != "playoff":
            continue
        r = m["playoff_round"]
        m["round_name"] = names[r - 1] if 0 < r <= len(names) else f"Round {r}"
        if projected and m["status"] == "scheduled":
            m["status"] = "projected"
    return matches


def get_draw_ranks(cursor, season: str) -> dict[str, int]:
    """Random-draw results (Team_Info.tiebreak_rank) for the season's teams that have one. Lower wins."""
    cursor.execute(
        "SELECT discord_id, tiebreak_rank FROM Team_Info WHERE draft_season = %s AND tiebreak_rank IS NOT NULL",
        (season,)
    )
    return {r["discord_id"]: r["tiebreak_rank"] for r in cursor.fetchall()}


def season_standings(cursor, season: str) -> list[dict]:
    """Standings rows for the season, with team names. Teams = everyone on the regular-season schedule."""
    regular = get_matches(cursor, season, "regular")
    team_ids = sorted({t for m in regular for t in (m["home_id"], m["away_id"]) if t})
    played = [m for m in regular if m["status"] in ("final", "disputed") and m["winner_id"]]
    settings = get_settings(cursor, season)
    rows = compute_standings(team_ids, played, settings["tiebreakers"], get_draw_ranks(cursor, season))
    names = team_names(cursor, season)
    out = []
    for r in rows:
        info = names.get(r.team_id) or {}
        out.append({
            **r.__dict__,
            "team_name": info.get("team_name"),
            "discord_name": info.get("discord_name"),
            "separated_by_label": TIEBREAKER_LABELS.get(r.separated_by) if r.separated_by else None,
        })
    return out


def submission(cursor, season: str, match_id: int, action: str, discord_id: str, *, result: dict | None = None,
               note: str | None = None, status: str | None = None) -> int:
    """A row in Match_Submission: a score report, dispute, admin change or playoff pick.

    result: the score entered or proposed, with keys home_score, away_score, winner_id, games (any may be missing).
    status: 'open' for a new dispute, otherwise None.
    """
    result = result or {}
    games = result.get("games")
    cursor.execute(
        """
        INSERT INTO Match_Submission
            (draft_season, match_id, action, discord_id, home_score, away_score, winner_id, games, note, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            season, match_id, action, discord_id,
            result.get("home_score"), result.get("away_score"), result.get("winner_id"),
            json.dumps(games) if games is not None else None,
            note, status,
        )
    )
    return cursor.lastrowid


def resolve_disputes(cursor, match_id: int, admin_id: str) -> None:
    """Mark every open dispute on a match resolved (an admin has set or cleared the score)."""
    cursor.execute(
        """
        UPDATE Match_Submission
        SET status = 'resolved', resolved_by = %s, resolved_at = NOW()
        WHERE match_id = %s AND action = 'dispute' AND status = 'open'
        """,
        (admin_id, match_id)
    )


# ==================================================================================================
# Season settings
# ==================================================================================================


@router.get("/season/{season}/settings")
def read_settings(season: str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = get_settings(cursor, season)
    finally:
        cursor.close()
        connection.close()
    return {
        **settings,
        "tiebreaker_labels": TIEBREAKER_LABELS,
        "default_tiebreakers": DEFAULT_TIEBREAKERS,
    }


@router.put("/season/{season}/settings")
async def update_settings(season: str, body: SettingsUpdate, request: Request):
    require_admin(request)

    if body.tiebreakers is not None:
        unknown = [c for c in body.tiebreakers if c not in ALL_TIEBREAKERS]
        if unknown:
            raise HTTPException(400, f"Unknown tiebreakers: {', '.join(unknown)}")
        if len(set(body.tiebreakers)) != len(body.tiebreakers):
            raise HTTPException(400, "Each tiebreaker can appear only once.")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        current = get_settings(cursor, season)
        rule_fields = body.model_dump(exclude={"locked"}, exclude_none=True)
        if current["locked"] and body.locked is not False and "tiebreakers" in rule_fields:
            raise HTTPException(409, "The season's rules are locked. Unlock them first to change the tiebreakers.")
        if body.playoff_round_dates is not None:
            for r in body.playoff_round_dates:
                if r and r.start and r.end and r.end < r.start:
                    raise HTTPException(400, "A playoff round can't end before it starts.")
        upsert_settings(cursor, season, **body.model_dump(mode="json", exclude_none=True))
        if "season_start_date" in body.model_fields_set and body.season_start_date is None:
            cursor.execute("UPDATE Season_Settings SET season_start_date = NULL WHERE draft_season = %s", (season,))
        connection.commit()

        await manager.broadcast({
                                    "action": "pokemon_drafted"
                        
                        })
        return get_settings(cursor, season)
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.get("/season/{season}/teams")
def get_season_teams(season: str):
    """Coaches in the season, with how many Pokemon each has drafted (for the schedule form)."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        teams = season_teams(cursor, season)
        cursor.execute(
            "SELECT discord_id, COUNT(*) AS picks FROM Team WHERE draft_season = %s GROUP BY discord_id",
            (season,)
        )
        picks = {r["discord_id"]: r["picks"] for r in cursor.fetchall()}
    finally:
        cursor.close()
        connection.close()
    return {
        "teams": [
            {**t, "picks": picks.get(t["discord_id"], 0)}
            for t in teams.values()
        ]
    }


# ==================================================================================================
# Standings
# ==================================================================================================


@router.get("/standings/{season}")
async def get_standings(season: str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rows = season_standings(cursor, season)
        settings = get_settings(cursor, season)
    finally:
        cursor.close()
        connection.close()
        await manager.broadcast({
                            "action": "pokemon_drafted"
                
                })
    return {"season": season, "tiebreakers": settings["tiebreakers"], "standings": rows}


@router.post("/standings/{season}/draw")
def run_draw(season: str, body: DrawRequest, request: Request):
    """Admin, with the coaches gathered: randomly order a tie that no tiebreaker could settle.

    Only allowed for a group the standings currently show as "draw pending". The result is stored per team in
    Team_Info.tiebreak_rank (lower wins), numbered after the highest rank already used this season, so every
    rank stays unique. It keeps applying to any tie in which every team has a rank.
    """
    require_admin(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        rows = season_standings(cursor, season)
        pending_groups = {frozenset(r["tie_group"]) for r in rows if r["draw_pending"]}
        if frozenset(body.discord_ids) not in pending_groups:
            raise HTTPException(409, "These teams are not currently tied with a draw pending.")

        order = list(body.discord_ids)
        random.SystemRandom().shuffle(order)

        cursor.execute(
            "SELECT COALESCE(MAX(tiebreak_rank), 0) AS top FROM Team_Info WHERE draft_season = %s FOR UPDATE",
            (season,)
        )
        start = cursor.fetchone()["top"] + 1
        for i, team in enumerate(order):
            cursor.execute(
                "UPDATE Team_Info SET tiebreak_rank = %s WHERE discord_id = %s AND draft_season = %s",
                (start + i, team, season)
            )
        refresh_projection(cursor, season)
        connection.commit()
        return {"success": True, "order": order}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.delete("/standings/{season}/draw")
def clear_draw(season: str, request: Request):
    """Admin: clear every random-draw result for the season."""
    require_admin(request, season)
    connection = get_db_connection()
    cursor = connection.cursor()
    try:
        cursor.execute("UPDATE Team_Info SET tiebreak_rank = NULL WHERE draft_season = %s", (season,))
        cleared = cursor.rowcount
        connection.commit()
        return {"success": True, "cleared": cleared}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


# ==================================================================================================
# Playoffs
# ==================================================================================================
# Every bracket row is created when the bracket is generated. Later-round rows start with no teams; a series
# winner is written into the next round's row when the series is reported (see Schedule/schedule_api.py).
#
# Until the regular season is over and the seeding is settled, the matchups are projections (status
# 'projected' on the pages, see bracket_projected): they can't be scored, and the bracket follows
# the standings by itself (refresh_projection) as regular-season results come in.


# ---------------------------------------------------------------------------------------------------------
# Moving winners between rounds (also used by Schedule/schedule_api.py)


def _next_row(cursor, match: dict):
    round_, slot, side = next_slot(match["playoff_round"], match["playoff_slot"])
    cursor.execute(
        """
        SELECT match_id, status, home_id, away_id FROM Matchup
        WHERE draft_season = %s AND stage = 'playoff' AND playoff_round = %s AND playoff_slot = %s
        FOR UPDATE
        """,
        (match["draft_season"], round_, slot)
    )
    return cursor.fetchone(), side


def place_winner(cursor, match: dict, winner_id: str) -> None:
    """Write a playoff series winner into the next round. No-op for regular-season games, the final, and a
    round-1 game not yet paired in seeding select (its winner is placed when it is paired)."""
    if match["stage"] != "playoff" or match["playoff_slot"] is None:
        return
    nxt, side = _next_row(cursor, match)
    if not nxt or nxt[f"{side}_id"] == winner_id:
        return
    if nxt["status"] != "scheduled":
        raise HTTPException(409, "The next round's match already has a score. Clear that score first.")
    seed = match["home_seed"] if winner_id == match["home_id"] else match["away_seed"]
    cursor.execute(
        f"UPDATE Matchup SET {side}_id = %s, {side}_seed = %s WHERE match_id = %s",
        (winner_id, seed, nxt["match_id"])
    )


def clear_advanced_winner(cursor, match: dict) -> None:
    """Take a previously reported winner back out of the next round (before changing or clearing a score)."""
    if match["stage"] != "playoff" or match["playoff_slot"] is None:
        return
    nxt, side = _next_row(cursor, match)
    if not nxt or nxt[f"{side}_id"] != match["winner_id"]:
        return
    if nxt["status"] != "scheduled":
        raise HTTPException(409, "The next round's match already has a score. Clear that score first.")
    cursor.execute(
        f"UPDATE Matchup SET {side}_id = NULL, {side}_seed = NULL WHERE match_id = %s",
        (nxt["match_id"],)
    )


# ---------------------------------------------------------------------------------------------------------
# Generate / reseed


def _seeds_from_standings(cursor, season: str, players: int) -> tuple[list[str], str | None]:
    """Top `players` teams in seed order, and a warning if some of them are in an undrawn tie.

    While regular-season games remain, an undrawn tie is seeded provisionally (the bracket can be reseeded
    later). Once the regular season is over, the draw must be run first.
    """
    standings = season_standings(cursor, season)
    if len(standings) < players:
        raise HTTPException(400, f"Only {len(standings)} teams are on the schedule; {players} playoff spots requested.")

    pending = [r for r in standings[:players] if r["draw_pending"]]
    warning = None
    if pending:
        names = ", ".join(r["team_name"] or r["team_id"] for r in pending)
        cursor.execute(
            """
            SELECT COUNT(*) AS remaining FROM Matchup
            WHERE draft_season = %s AND stage = 'regular' AND status = 'scheduled'
            """,
            (season,)
        )
        if not cursor.fetchone()["remaining"]:
            raise HTTPException(409, f"Run the tiebreak draw first: these playoff teams are tied ({names}).")
        warning = f"Provisional seeding: these teams are still tied ({names}). Reseed before the playoffs start."
    return [r["team_id"] for r in standings[:players]], warning


def _create_bracket(cursor, season: str, players: int, best_of: int | list[int], mode: str) -> dict:
    cursor.execute(
        """
        SELECT COUNT(*) AS played FROM Matchup
        WHERE draft_season = %s AND stage = 'playoff' AND (status <> 'scheduled' OR games IS NOT NULL)
        """,
        (season,)
    )
    if cursor.fetchone()["played"]:
        raise HTTPException(409, "Playoff games already have scores; the bracket can't be rebuilt.")

    try:
        rounds_best_of = best_of_by_round(best_of, players)
    except BracketError as e:
        raise HTTPException(400, str(e))
    seeds, warning = _seeds_from_standings(cursor, season, players)
    try:
        slots = build_bracket(seeds, mode)
    except BracketError as e:
        raise HTTPException(400, str(e))

    cursor.execute("DELETE FROM Matchup WHERE draft_season = %s AND stage = 'playoff'", (season,))
    cursor.executemany(
        """
        INSERT INTO Matchup (draft_season, stage, playoff_round, playoff_slot, home_id, away_id,
                             home_seed, away_seed, best_of, status)
        VALUES (%s, 'playoff', %s, %s, %s, %s, %s, %s, %s, 'scheduled')
        """,
        [(season, s.round, s.slot, s.home_id, s.away_id, s.home_seed, s.away_seed, rounds_best_of[s.round - 1])
         for s in slots]
    )
    upsert_settings(
        cursor, season,
        playoff_teams=players, playoff_best_of=rounds_best_of[0], playoff_best_of_rounds=rounds_best_of,
        playoff_seeding_mode=mode, playoff_seeds=seeds,
    )
    return {"success": True, "teams": players, "rounds": max(s.round for s in slots), "warning": warning}


@router.post("/playoffs/generate")
def generate_playoffs(body: PlayoffGenerateRequest, request: Request):
    require_admin(request, body.season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        result = _create_bracket(cursor, body.season, body.players, body.best_of, body.seeding_mode)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.post("/playoffs/{season}/reseed")
def reseed_playoffs(season: str, request: Request):
    """Rebuild the bracket from the current standings with the stored settings (before any playoff score)."""
    require_admin(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = get_settings(cursor, season)
        if not settings["playoff_teams"]:
            raise HTTPException(400, "Generate the bracket first.")
        result = _create_bracket(cursor, season, settings["playoff_teams"], _stored_best_of(settings),
                                 settings["playoff_seeding_mode"])
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def _stored_best_of(settings: dict) -> int | list[int]:
    return settings["playoff_best_of_rounds"] or settings["playoff_best_of"]


def refresh_projection(cursor, season: str) -> None:
    """Keep a projected bracket in line with the standings. Called after any change that can move the
    standings (a regular-season result, a draw). Does nothing once a playoff game has a score, once seeding
    select picks have started, or if the standings can't seed the bracket yet (e.g. a tie waiting for the
    draw after the last game); the admin can still reseed by hand."""
    settings = get_settings(cursor, season)
    seeds = settings["playoff_seeds"]
    if not seeds or not settings["playoff_teams"]:
        return
    cursor.execute(
        """
        SELECT SUM(status <> 'scheduled' OR games IS NOT NULL) AS played
        FROM Matchup WHERE draft_season = %s AND stage = 'playoff'
        """,
        (season,)
    )
    if cursor.fetchone()["played"]:
        return
    if settings["playoff_seeding_mode"] == "select" and picks_started(seeds, [s for _, s in _pick_slots(cursor, season)]):
        return
    try:
        current, _ = _seeds_from_standings(cursor, season, settings["playoff_teams"])
        if current != seeds:
            _create_bracket(cursor, season, settings["playoff_teams"], _stored_best_of(settings),
                            settings["playoff_seeding_mode"])
    except HTTPException:
        return


# ---------------------------------------------------------------------------------------------------------
# Select mode picks


def _pick_slots(cursor, season: str, *, for_update: bool = False) -> list[tuple[int, Slot]]:
    """Round 1 and 2 of the bracket (the pick round is one of them), with their match ids."""
    cursor.execute(
        f"""
        SELECT match_id, playoff_round, playoff_slot, home_id, away_id, home_seed, away_seed
        FROM Matchup
        WHERE draft_season = %s AND stage = 'playoff' AND playoff_round IN (1, 2)
        ORDER BY playoff_round, playoff_slot
        {"FOR UPDATE" if for_update else ""}
        """,
        (season,)
    )
    return [
        (r["match_id"], Slot(r["playoff_round"], r["playoff_slot"], r["home_id"], r["away_id"],
                             r["home_seed"], r["away_seed"]))
        for r in cursor.fetchall()
    ]


@router.post("/playoffs/{season}/pick")
def pick_opponent(season: str, body: PlayoffPickRequest, request: Request):
    """The seed whose turn it is (or an admin for them) picks its opponent in the pick round: a team, or with
    byes the winner of a round-1 game (opponent_seed = either seed in that game)."""
    user = require_user(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = get_settings(cursor, season)
        seeds = settings["playoff_seeds"] or []
        if settings["playoff_seeding_mode"] != "select" or not seeds:
            raise HTTPException(400, "This bracket does not use seeding select.")

        if bracket_projected(cursor, season):
            raise HTTPException(409, "Picks open once the regular season is over and the seeding is settled.")

        rows = _pick_slots(cursor, season, for_update=True)
        slots = [s for _, s in rows]
        picker = current_picker(seeds, slots)
        if picker is None:
            raise HTTPException(409, "The matchups are already set.")
        if user["role"] != "Admin" and user["discord_id"] != seeds[picker - 1]:
            raise HTTPException(403, f"It is seed {picker}'s turn to pick.")

        try:
            picked, auto = apply_pick(seeds, slots, picker, body.opponent_seed)
            changed = picked + [s for s in auto if s not in picked]
        except BracketError as e:
            raise HTTPException(400, str(e))

        ids = {id(s): match_id for match_id, s in rows}
        for s in changed:
            cursor.execute(
                "UPDATE Matchup SET playoff_slot = %s, home_id = %s, away_id = %s, home_seed = %s, away_seed = %s "
                "WHERE match_id = %s",
                (s.slot, s.home_id, s.away_id, s.home_seed, s.away_seed, ids[id(s)])
            )
        for s in changed:
            if s.round == 1 and pick_round(len(seeds)) == 2:
                # A round-1 game just paired: if it's already decided, its winner moves up now
                match = get_match(cursor, ids[id(s)], for_update=True)
                if match["winner_id"]:
                    place_winner(cursor, match, match["winner_id"])
            submission(
                cursor, season, ids[id(s)], "playoff_pick", user["discord_id"],
                note=f"Seed {picker} picked seed {body.opponent_seed}" if s in picked
                else f"Paired automatically after seed {picker}'s pick",
            )
        connection.commit()
        return {"success": True, "next_picker": current_picker(seeds, slots)}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


# ---------------------------------------------------------------------------------------------------------
# View


@router.get("/playoffs/{season}")
def get_bracket(season: str):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = get_settings(cursor, season)
        names = team_names(cursor, season)
        matches = present_matches(cursor, season, get_matches(cursor, season, "playoff"))
        projected = bracket_projected(cursor, season)
        regular_weeks = regular_week_count(cursor, season)
    finally:
        cursor.close()
        connection.close()

    seeds = settings["playoff_seeds"] or []
    picker = None
    unpaired = []
    picks_pending = False
    if settings["playoff_seeding_mode"] == "select" and seeds:
        slots = [Slot(m["playoff_round"], m["playoff_slot"], m["home_id"], m["away_id"], m["home_seed"],
                      m["away_seed"]) for m in matches if m["playoff_round"] in (1, 2)]
        picks_pending = current_picker(seeds, slots) is not None
        picker = None if projected else current_picker(seeds, slots)   # picks wait for final seeding
        unpaired = [
            {"seed": e["seed"], "discord_id": seeds[e["seed"] - 1] if e["game"] is None else None,
             "team_name": (names.get(seeds[e["seed"] - 1]) or {}).get("team_name"),
             "label": entrant_label(e, seeds, names)}
            for e in select_entrants(seeds, slots) if not e["paired"]
        ]

    rounds: dict[int, list] = {}
    for m in matches:
        rounds.setdefault(m["playoff_round"], []).append(m)
    teams = settings["playoff_teams"] or len(seeds)
    names_by_round = round_names(teams) if teams >= 2 else []
    best_of_rounds = settings["playoff_best_of_rounds"] or [settings["playoff_best_of"]] * len(names_by_round)
    dates = playoff_dates(settings, len(names_by_round), regular_weeks)

    def round_dates(r):
        return dates[r - 1] if r <= len(dates) else {"start": None, "end": None, "default": False}

    return {
        "season": season,
        "seeding_mode": settings["playoff_seeding_mode"],
        "best_of": settings["playoff_best_of"],
        "best_of_rounds": best_of_rounds,
        "projected": projected,
        "seeds": [
            {"seed": i + 1, "discord_id": t, "team_name": (names.get(t) or {}).get("team_name")}
            for i, t in enumerate(seeds)
        ],
        "picker_seed": picker,
        # Seeding select: picks still to make (picker_seed stays null until the seeding is final)
        "picks_pending": picks_pending,
        "pick_round": pick_round(len(seeds)) if seeds else None,
        "unpaired": unpaired,
        "rounds": [
            {
                "round": r,
                "name": names_by_round[r - 1] if r <= len(names_by_round) else f"Round {r}",
                "best_of": rounds[r][0]["best_of"],
                "matches": rounds[r],
                **round_dates(r),
            }
            for r in sorted(rounds)
        ],
        # Every round's dates, for the admin form (rounds exist here before any games do)
        "round_dates": [
            {"round": i + 1, "name": name, **round_dates(i + 1)} for i, name in enumerate(names_by_round)
        ],
    }
