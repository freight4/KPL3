"""Score reporting, disputes, and admin score changes.

A reported score is final right away (honor system). Either coach can then dispute it, which marks the
match as disputed and records the proposed score in Match_Submission; the reported score keeps counting until
an admin changes it. Every report, dispute and admin change is a Match_Submission row; Matchup holds the result.
"""

import json

from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin, require_coach_of, require_user
from config import ACTIVE_SEASON

from . import league_store as store
from .bracket import wins_needed
from .league_schema import AdminScoreUpdate, DisputeRequest, GameReport, ScoreReport
from .playoffs_api import clear_advanced_winner, place_winner, refresh_projection

router = APIRouter()


def result_columns(match: dict, body: ScoreReport, partial: bool = False) -> dict:
    """Check a reported result against the match and return the Matchup columns to store.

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
    match = store.get_match(cursor, match_id, for_update=True)
    if not match:
        raise HTTPException(404, "Match not found")
    if not match["home_id"] or not match["away_id"]:
        raise HTTPException(409, "Both teams for this match are not known yet.")
    return match


def _refuse_projected(cursor, match: dict) -> None:
    if match["stage"] == "playoff" and store.bracket_projected(cursor, match["draft_season"]):
        raise HTTPException(
            409,
            "This playoff matchup is still projected: it is set once the regular season is over "
            "and the seeding is settled."
        )


def _after_result_change(cursor, match: dict) -> dict:
    """A regular-season result moves the standings, so a projected bracket follows them."""
    if match["stage"] == "regular":
        refresh_projection(cursor, match["draft_season"])
    return store.present_matches(cursor, match["draft_season"], [store.get_match(cursor, match["match_id"])])[0]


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
        store.submission(cursor, match["draft_season"], match_id, "report", user["discord_id"], result=cols)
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
        store.submission(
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
        dispute_id = store.submission(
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
            store.submission(cursor, match["draft_season"], match_id, "admin_clear", admin["discord_id"])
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
            store.submission(cursor, match["draft_season"], match_id, "admin_set", admin["discord_id"], result=cols)

        store.resolve_disputes(cursor, match_id, admin["discord_id"])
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
        disputes = [store.serialize(r) for r in cursor.fetchall()]
        names = store.team_names(cursor, season)
        for d in disputes:
            match = store.get_match(cursor, d["match_id"])   # None if the schedule was regenerated since
            d["match"] = store.present_matches(cursor, season, [match])[0] if match else None
            d["raised_by_team"] = (names.get(d["discord_id"]) or {}).get("team_name")
            d["resolved_by_name"] = (names.get(d["resolved_by"]) or {}).get("discord_name") if d["resolved_by"] else None
    finally:
        cursor.close()
        connection.close()
    return {"disputes": disputes}
