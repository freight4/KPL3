"""Schedule tab: generate the regular season, view the schedule, report scores, disputes and admin
score changes.

A reported score is final right away (honor system). Either coach can then dispute it, which marks the
match as disputed and records the proposed score in Match_Submission; the reported score keeps counting until
an admin changes it. Every report, dispute and admin change is a Match_Submission row; Matchup holds the result.
Playoff games are created on the Standings tab (Standings/standings_api.py).
"""

from __future__ import annotations

import itertools
import json
import math
import random
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Request
from websocket_manager import manager
from auth_guard import get_db_connection, require_admin, require_coach_of, require_user
from config import ACTIVE_SEASON
from Standings.standings_api import (
    MATCH_COLUMNS,
    bracket_projected,
    clear_advanced_winner,
    get_match,
    get_matches,
    get_settings,
    place_winner,
    playoff_dates,
    present_matches,
    refresh_projection,
    regular_week_count,
    resolve_disputes,
    round_names,
    season_teams,
    serialize,
    submission,
    team_names,
    upsert_settings,
    week_dates,
    wins_needed,
)

from .schedule_schema import AdminScoreUpdate, DisputeRequest, GameReport, ScheduleGenerateRequest, ScoreReport

router = APIRouter()


# ==================================================================================================
# Schedule generator (no database)
# ==================================================================================================
# Rules:
# - Each team plays exactly `games_per_team` (k) games, each against a different opponent (k <= n - 1).
# - A team plays at most `games_per_week` (g) games in a week, over ceil(k / g) weeks when possible.
# - n * k must be even (every game has two teams).
# - k = n - 2 is refused: every team would miss exactly one opponent, and two teams that miss each other
#   would always have identical opponent lists, which the standings tiebreakers cannot separate.
# - No schedule is returned in which two teams that don't play each other have the same opponents.
# - Home and away games are balanced for every team.
#
# With an even number of teams, the schedule is made of round-robin rounds (each a full set of games in which
# every team plays once), so every week is exactly g games for everyone. With an odd number of teams, a
# random schedule is built and split into weeks; if the weeks can't hold every game, an extra week is added.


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


# ==================================================================================================
# Database helpers
# ==================================================================================================


def current_week(cursor, season: str) -> int | None:
    """The earliest week that still has an unplayed regular-season game."""
    cursor.execute(
        """
        SELECT MIN(week) AS week FROM Matchup
        WHERE draft_season = %s AND stage = 'regular' AND status = 'scheduled'
        """,
        (season,)
    )
    row = cursor.fetchone()
    return row["week"] if row else None


def open_matches(cursor, season: str, through_week: int | None) -> list[dict]:
    """Unplayed games up to `through_week` (all earlier weeks too), plus playoff games with both teams set."""
    cursor.execute(
        f"""
        SELECT {MATCH_COLUMNS} FROM Matchup
        WHERE draft_season = %s AND status = 'scheduled'
          AND home_id IS NOT NULL AND away_id IS NOT NULL
          AND (stage = 'playoff' OR week <= %s)
        ORDER BY stage DESC, week, playoff_round, playoff_slot
        """,
        (season, through_week if through_week is not None else 0)
    )
    return [serialize(r) for r in cursor.fetchall()]


# ==================================================================================================
# Schedule
# ==================================================================================================


@router.post("/schedule/generate")
def generate(body: ScheduleGenerateRequest, request: Request):
    require_admin(request, body.season)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        coaches = season_teams(cursor, body.season)
        team_ids = body.team_ids if body.team_ids is not None else list(coaches)
        not_in_season = [t for t in team_ids if t not in coaches]
        if not_in_season:
            raise HTTPException(400, f"Not coaches in {body.season} (or no team name yet): {', '.join(not_in_season)}")

        try:
            games = generate_schedule(team_ids, body.games_per_team, body.games_per_week)
        except ScheduleError as e:
            raise HTTPException(400, str(e))

        cursor.execute(
            """
            SELECT COUNT(*) AS played FROM Matchup
            WHERE draft_season = %s AND stage = 'regular' AND status <> 'scheduled'
            """,
            (body.season,)
        )
        if cursor.fetchone()["played"] and not body.force:
            raise HTTPException(
                409,
                "This season's schedule already has scores. Generating again would delete them; "
                "send force=true to do it anyway."
            )

        cursor.execute("DELETE FROM Matchup WHERE draft_season = %s AND stage = 'regular'", (body.season,))
        cursor.executemany(
            """
            INSERT INTO Matchup (draft_season, stage, week, home_id, away_id, best_of, status)
            VALUES (%s, 'regular', %s, %s, %s, 1, 'scheduled')
            """,
            [(body.season, g.week, g.home, g.away) for g in games]
        )
        upsert_settings(
            cursor, body.season,
            games_per_team=body.games_per_team,
            games_per_week=body.games_per_week,
        )
        connection.commit()

        return {
            "success": True,
            "games": len(games),
            "weeks": max(g.week for g in games),
            "teams": len(team_ids),
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.get("/schedule/{season}")
def get_schedule(season: str):
    """Regular-season games grouped by week, then the playoff games grouped by round."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        matches = present_matches(cursor, season, get_matches(cursor, season, "regular"))
        playoff = present_matches(cursor, season, get_matches(cursor, season, "playoff"))
        week = current_week(cursor, season)
        settings = get_settings(cursor, season)
        regular_weeks = regular_week_count(cursor, season)
    finally:
        cursor.close()
        connection.close()

    weeks: dict[int, list] = {}
    for m in matches:
        weeks.setdefault(m["week"], []).append(m)
    rounds: dict[int, list] = {}
    for m in playoff:
        rounds.setdefault(m["playoff_round"], []).append(m)
    # Dates: week N is 7 days from the season start; playoff rounds as set on the Standings page (TBD = None)
    start = settings["season_start_date"]
    round_count = len(round_names(settings["playoff_teams"])) if settings["playoff_teams"] else max(rounds, default=0)
    dates = playoff_dates(settings, round_count, regular_weeks)
    return {
        "season": season,
        "current_week": week,
        "season_start_date": start,
        "weeks": [{"week": w, **week_dates(start, w), "games": weeks[w]} for w in sorted(weeks)],
        "playoff_rounds": [
            {"round": r, "name": rounds[r][0]["round_name"], "best_of": rounds[r][0]["best_of"],
             **(dates[r - 1] if r <= len(dates) else {"start": None, "end": None, "default": False}),
             "games": rounds[r]}
            for r in sorted(rounds)
        ],
    }


@router.get("/schedule/me/upcoming")
async def my_upcoming(request: Request):
    """The logged-in coach's open matches: this week and any earlier unplayed games, plus playoff games."""
    user = require_user(request, ACTIVE_SEASON)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        week = current_week(cursor, ACTIVE_SEASON)
        mine = [
            m for m in open_matches(cursor, ACTIVE_SEASON, week)
            if user["discord_id"] in (m["home_id"], m["away_id"])
        ]
        # Projected playoff games aren't set yet, so they aren't open matches (they still show in the schedule)
        mine = [m for m in present_matches(cursor, ACTIVE_SEASON, mine) if m["status"] != "projected"]
    finally:
        cursor.close()
        connection.close()

        await manager.broadcast({
                                            "action": "schedule"
                                
                                })

    for m in mine:
        home = m["home_id"] == user["discord_id"]
        m["opponent_id"] = m["away_id"] if home else m["home_id"]
        m["opponent_team"] = m["away_team"] if home else m["home_team"]
        m["opponent_discord"] = m["away_discord"] if home else m["home_discord"]
    return {"season": ACTIVE_SEASON, "current_week": week, "matches": mine}


# ==================================================================================================
# Scores and disputes
# ==================================================================================================


def result_columns(match: dict, body: ScoreReport, partial: bool = False) -> dict:
    """Check a reported result against the match and return the Matchup columns to 

    partial: a playoff series may be unfinished (an admin correcting games mid-series); winner_id is then None.
    """
    sides = (match["home_id"], match["away_id"])

    if body.games:
        if len(body.games) > match["best_of"]:
            raise HTTPException(400, f"This is a best-of-{match['best_of']}: at most {match['best_of']} games.")
        need = wins_needed(match["best_of"])
        home_wins = away_wins = 0
        for i, g in enumerate(body.games, start=1):
            if g.winner_id not in sides:
                raise HTTPException(400, f"Game {i}: the winner must be one of the two teams.")
            if max(home_wins, away_wins) >= need:
                raise HTTPException(400, f"Game {i} was played after the series was already won.")
            home_wins += g.winner_id == sides[0]
            away_wins += g.winner_id == sides[1]
        clinched = max(home_wins, away_wins) >= need
        if not clinched and not partial:
            raise HTTPException(400, f"Nobody has {need} wins yet: report the series once it is finished.")
        return {
            "home_score": sum(g.home_score for g in body.games),
            "away_score": sum(g.away_score for g in body.games),
            "home_wins": home_wins,
            "away_wins": away_wins,
            "games": [g.model_dump() for g in body.games],
            "winner_id": (sides[0] if home_wins > away_wins else sides[1]) if clinched else None,
        }

    if match["best_of"] != 1:
        raise HTTPException(400, "This is a series: report each game in `games`.")
    if body.home_score is None or body.away_score is None or body.winner_id is None:
        raise HTTPException(400, "Send home_score, away_score and winner_id.")
    if body.winner_id not in sides:
        raise HTTPException(400, "The winner must be one of the two teams.")
    return {
        "home_score": body.home_score,
        "away_score": body.away_score,
        "home_wins": None,
        "away_wins": None,
        "games": None,
        "winner_id": body.winner_id,
    }


def _write_result(cursor, match_id: int, cols: dict, extra_sql: str, extra_params: tuple) -> None:
    cursor.execute(
        f"""
        UPDATE Matchup
        SET home_score = %s, away_score = %s, home_wins = %s, away_wins = %s, games = %s, winner_id = %s,
            {extra_sql}
        WHERE match_id = %s
        """,
        (
            cols["home_score"], cols["away_score"], cols["home_wins"], cols["away_wins"],
            json.dumps(cols["games"]) if cols["games"] is not None else None,
            cols["winner_id"], *extra_params, match_id,
        )
    )


def _load(cursor, match_id: int) -> dict:
    match = get_match(cursor, match_id, for_update=True)
    if not match:
        raise HTTPException(404, "Match not found")
    if not match["home_id"] or not match["away_id"]:
        raise HTTPException(409, "Both teams for this match are not known yet.")
    return match


def _refuse_projected(cursor, match: dict) -> None:
    if match["stage"] == "playoff" and bracket_projected(cursor, match["draft_season"]):
        raise HTTPException(
            409,
            "This playoff matchup is still projected: it is set once the regular season is over "
            "and the seeding is settled."
        )


def _after_result_change(cursor, match: dict) -> dict:
    """A regular-season result moves the standings, so a projected bracket follows them."""
    if match["stage"] == "regular":
        refresh_projection(cursor, match["draft_season"])
    return present_matches(cursor, match["draft_season"], [get_match(cursor, match["match_id"])])[0]


@router.post("/matches/{match_id}/report")
def report_score(match_id: int, body: ScoreReport, request: Request):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        match = _load(cursor, match_id)
        user = require_coach_of(request, match)
        if match["status"] != "scheduled":
            raise HTTPException(409, "A score is already reported. Dispute it if it is wrong.")
        _refuse_projected(cursor, match)

        cols = result_columns(match, body)
        _write_result(
            cursor, match_id, cols,
            "status = 'final', reported_by = %s, reported_at = NOW()",
            (user["discord_id"],)
        )
        submission(cursor, match["draft_season"], match_id, "report", user["discord_id"], result=cols)
        place_winner(cursor, match, cols["winner_id"])
        result = _after_result_change(cursor, match)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.post("/matches/{match_id}/game")
def report_game(match_id: int, body: GameReport, request: Request):
    """Report one game of a playoff series. Either coach, or an admin.

    Games are reported in order. When a team reaches the wins needed, the series is final and the winner
    moves on in the bracket. A disputed series stays disputed (an admin reviews it) but games can still be
    added.
    """
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        match = _load(cursor, match_id)
        user = require_coach_of(request, match)
        if match["best_of"] == 1:
            raise HTTPException(400, "This match is a single game: report its score instead.")
        if match["winner_id"]:
            raise HTTPException(409, "This series is already decided. Dispute it if a game is wrong.")
        _refuse_projected(cursor, match)

        games = list(match["games"] or [])
        if body.game_number != len(games) + 1:
            raise HTTPException(
                409, f"Game {len(games) + 1} is the next game to report. Reload the page: "
                     "someone may have reported this one already."
            )
        games.append(body.model_dump(exclude={"game_number"}))
        cols = result_columns(match, ScoreReport(games=games), partial=True)

        status = "disputed" if match["status"] == "disputed" else ("final" if cols["winner_id"] else "scheduled")
        _write_result(
            cursor, match_id, cols,
            f"status = '{status}', reported_by = %s, reported_at = NOW()",
            (user["discord_id"],)
        )
        submission(
            cursor, match["draft_season"], match_id, "report", user["discord_id"],
            result={**body.model_dump(exclude={"game_number"}), "games": None},
            note=f"Game {body.game_number}",
        )
        if cols["winner_id"]:
            place_winner(cursor, match, cols["winner_id"])
        result = _after_result_change(cursor, match)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.post("/matches/{match_id}/dispute")
def dispute_score(match_id: int, body: DisputeRequest, request: Request):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        match = _load(cursor, match_id)
        user = require_coach_of(request, match)
        if match["status"] == "scheduled" and not match["games"]:
            raise HTTPException(409, "No score has been reported for this match yet.")
        if body.proposed_winner_id and body.proposed_winner_id not in (match["home_id"], match["away_id"]):
            raise HTTPException(400, "The proposed winner must be one of the two teams.")

        cursor.execute("UPDATE Matchup SET status = 'disputed' WHERE match_id = %s", (match_id,))
        dispute_id = submission(
            cursor, match["draft_season"], match_id, "dispute", user["discord_id"],
            result={
                "home_score": body.proposed_home_score,
                "away_score": body.proposed_away_score,
                "winner_id": body.proposed_winner_id,
                "games": [g.model_dump() for g in body.proposed_games] if body.proposed_games else None,
            },
            note=body.note, status="open",
        )
        connection.commit()
        return {"success": True, "dispute_id": dispute_id}
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.put("/matches/{match_id}")
def admin_update_score(match_id: int, body: AdminScoreUpdate, request: Request):
    """Admin: set or correct a score (resolving any open disputes), or clear it with clear=true."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        match = _load(cursor, match_id)
        admin = require_admin(request, match["draft_season"])

        if body.clear:
            if match["winner_id"]:
                clear_advanced_winner(cursor, match)
            cursor.execute(
                """
                UPDATE Matchup
                SET status = 'scheduled', home_score = NULL, away_score = NULL, home_wins = NULL,
                    away_wins = NULL, games = NULL, winner_id = NULL, reported_by = NULL,
                    reported_at = NULL, finalized_by = %s
                WHERE match_id = %s
                """,
                (admin["discord_id"], match_id)
            )
            submission(cursor, match["draft_season"], match_id, "admin_clear", admin["discord_id"])
        else:
            if match["status"] == "scheduled":
                _refuse_projected(cursor, match)
            cols = result_columns(match, body, partial=True)
            if match["winner_id"] and match["winner_id"] != cols["winner_id"]:
                clear_advanced_winner(cursor, match)
            # An unfinished series stays open ('scheduled') so the remaining games can be reported
            _write_result(
                cursor, match_id, cols,
                f"status = '{'final' if cols['winner_id'] else 'scheduled'}', finalized_by = %s, "
                "reported_at = COALESCE(reported_at, NOW()), reported_by = COALESCE(reported_by, %s)",
                (admin["discord_id"], admin["discord_id"])
            )
            if cols["winner_id"]:
                place_winner(cursor, match, cols["winner_id"])
            submission(cursor, match["draft_season"], match_id, "admin_set", admin["discord_id"], result=cols)

        resolve_disputes(cursor, match_id, admin["discord_id"])
        result = _after_result_change(cursor, match)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@router.get("/disputes")
def list_disputes(request: Request, season: str = ACTIVE_SEASON):
    """Disputes, open and resolved, newest first. Admins see all of them; a coach sees the disputes on
    matches their team plays in (so a dispute they raised stays visible after it is resolved)."""
    user = require_user(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT s.submission_id, s.match_id, s.discord_id, s.home_score, s.away_score, s.winner_id, s.games,
                   s.note, s.status, s.created_at, s.resolved_by, s.resolved_at
            FROM Match_Submission s
            LEFT JOIN Matchup m ON m.match_id = s.match_id
            WHERE s.draft_season = %s AND s.action = 'dispute'
              AND (%s OR m.home_id = %s OR m.away_id = %s)
            ORDER BY s.status = 'open' DESC, s.created_at DESC
            """,
            (season, user["role"] == "Admin", user["discord_id"], user["discord_id"])
        )
        disputes = [serialize(r) for r in cursor.fetchall()]
        names = team_names(cursor, season)
        for d in disputes:
            match = get_match(cursor, d["match_id"])   # None if the schedule was regenerated since
            d["match"] = present_matches(cursor, season, [match])[0] if match else None
            d["raised_by_team"] = (names.get(d["discord_id"]) or {}).get("team_name")
            d["resolved_by_name"] = (names.get(d["resolved_by"]) or {}).get("discord_name") if d["resolved_by"] else None
    finally:
        cursor.close()
        connection.close()
    return {"disputes": disputes}
