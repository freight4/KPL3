"""Playoff bracket: generate and reseed (admin), round-1 picks in select mode, and view.

Every bracket row is created when the bracket is generated. Later-round rows start with no teams; a series
winner is written into the next round's row when the series is reported (see match_api).

Until the regular season is over and the seeding is settled, the matchups are projections (status
'projected' on the pages, see league_store.bracket_projected): they can't be scored, and the bracket follows
the standings by itself (refresh_projection) as regular-season results come in.
"""

from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin, require_user

from . import league_store as store
from .bracket import (
    BracketError,
    Slot,
    apply_pick,
    best_of_by_round,
    build_bracket,
    current_picker,
    next_slot,
    round_names,
    select_pool,
)
from .league_schema import PlayoffGenerateRequest, PlayoffPickRequest

router = APIRouter()


# ---------------------------------------------------------------------------------------------------------
# Moving winners between rounds (also used by match_api)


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
    """Write a playoff series winner into the next round. No-op for regular-season games and the final."""
    if match["stage"] != "playoff":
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
    if match["stage"] != "playoff":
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
    standings = store.season_standings(cursor, season)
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
    store.upsert_settings(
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
        settings = store.get_settings(cursor, season)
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
    settings = store.get_settings(cursor, season)
    seeds = settings["playoff_seeds"]
    if not seeds or not settings["playoff_teams"]:
        return
    cursor.execute(
        """
        SELECT
            SUM(status <> 'scheduled' OR games IS NOT NULL) AS played,
            SUM(playoff_round = 1 AND home_id IS NOT NULL) AS round1_set
        FROM Matchup WHERE draft_season = %s AND stage = 'playoff'
        """,
        (season,)
    )
    row = cursor.fetchone()
    if row["played"]:
        return
    if settings["playoff_seeding_mode"] == "select" and len(select_pool(seeds)) > 2 and row["round1_set"]:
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


def _round1_slots(cursor, season: str) -> list[tuple[int, Slot]]:
    cursor.execute(
        """
        SELECT match_id, playoff_round, playoff_slot, home_id, away_id, home_seed, away_seed
        FROM Matchup
        WHERE draft_season = %s AND stage = 'playoff' AND playoff_round = 1
        ORDER BY playoff_slot
        FOR UPDATE
        """,
        (season,)
    )
    return [
        (r["match_id"], Slot(1, r["playoff_slot"], r["home_id"], r["away_id"], r["home_seed"], r["away_seed"]))
        for r in cursor.fetchall()
    ]


@router.post("/playoffs/{season}/pick")
def pick_opponent(season: str, body: PlayoffPickRequest, request: Request):
    """The seed whose turn it is (or an admin for them) picks a round-1 opponent."""
    user = require_user(request, season)
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        settings = store.get_settings(cursor, season)
        seeds = settings["playoff_seeds"] or []
        if settings["playoff_seeding_mode"] != "select" or not seeds:
            raise HTTPException(400, "This bracket does not use seeding select.")

        if store.bracket_projected(cursor, season):
            raise HTTPException(409, "Picks open once the regular season is over and the seeding is settled.")

        rows = _round1_slots(cursor, season)
        slots = [s for _, s in rows]
        picker = current_picker(seeds, slots)
        if picker is None:
            raise HTTPException(409, "All round-1 matchups are already set.")
        if user["role"] != "Admin" and user["discord_id"] != seeds[picker - 1]:
            raise HTTPException(403, f"It is seed {picker}'s turn to pick.")

        try:
            changed = apply_pick(seeds, slots, picker, body.opponent_seed)
        except BracketError as e:
            raise HTTPException(400, str(e))

        ids = {id(s): match_id for match_id, s in rows}
        for s in changed:
            cursor.execute(
                "UPDATE Matchup SET home_id = %s, away_id = %s, home_seed = %s, away_seed = %s WHERE match_id = %s",
                (s.home_id, s.away_id, s.home_seed, s.away_seed, ids[id(s)])
            )
        for s in changed:
            store.submission(
                cursor, season, ids[id(s)], "playoff_pick", user["discord_id"],
                note=f"Seed {picker} picked seed {body.opponent_seed}" if s.home_seed == picker
                else f"Set by seed {picker}'s pick",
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
        settings = store.get_settings(cursor, season)
        names = store.team_names(cursor, season)
        matches = store.present_matches(cursor, season, store.get_matches(cursor, season, "playoff"))
        projected = store.bracket_projected(cursor, season)
    finally:
        cursor.close()
        connection.close()

    seeds = settings["playoff_seeds"] or []
    picker = None
    unpaired = []
    if settings["playoff_seeding_mode"] == "select" and seeds:
        slots = [Slot(1, m["playoff_slot"], m["home_id"], m["away_id"], m["home_seed"], m["away_seed"])
                 for m in matches if m["playoff_round"] == 1]
        picker = None if projected else current_picker(seeds, slots)   # picks wait for final seeding
        paired = {t for s in slots for t in (s.home_id, s.away_id) if t}
        unpaired = [
            {"seed": i, "discord_id": seeds[i - 1], "team_name": (names.get(seeds[i - 1]) or {}).get("team_name")}
            for i in select_pool(seeds) if seeds[i - 1] not in paired
        ]

    rounds: dict[int, list] = {}
    for m in matches:
        rounds.setdefault(m["playoff_round"], []).append(m)
    teams = settings["playoff_teams"] or len(seeds)
    names_by_round = round_names(teams) if teams >= 2 else []
    best_of_rounds = settings["playoff_best_of_rounds"] or [settings["playoff_best_of"]] * len(names_by_round)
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
        "unpaired": unpaired,
        "rounds": [
            {
                "round": r,
                "name": names_by_round[r - 1] if r <= len(names_by_round) else f"Round {r}",
                "best_of": rounds[r][0]["best_of"],
                "matches": rounds[r],
            }
            for r in sorted(rounds)
        ],
    }
