"""Season schedule: generate the regular season (admin), view it with the playoff rounds, and my upcoming
matches. Playoff games are created by playoffs_api."""

from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin, require_user
from config import ACTIVE_SEASON

from . import league_store as store
from .league_schema import ScheduleGenerateRequest
from .schedule_generator import ScheduleError, generate_schedule

router = APIRouter()


@router.post("/schedule/generate")
def generate(body: ScheduleGenerateRequest, request: Request):
    require_admin(request, body.season)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        coaches = store.season_teams(cursor, body.season)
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
        store.upsert_settings(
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
        matches = store.present_matches(cursor, season, store.get_matches(cursor, season, "regular"))
        playoff = store.present_matches(cursor, season, store.get_matches(cursor, season, "playoff"))
        week = store.current_week(cursor, season)
    finally:
        cursor.close()
        connection.close()

    weeks: dict[int, list] = {}
    for m in matches:
        weeks.setdefault(m["week"], []).append(m)
    rounds: dict[int, list] = {}
    for m in playoff:
        rounds.setdefault(m["playoff_round"], []).append(m)
    return {
        "season": season,
        "current_week": week,
        "weeks": [{"week": w, "games": weeks[w]} for w in sorted(weeks)],
        "playoff_rounds": [
            {"round": r, "name": rounds[r][0]["round_name"], "best_of": rounds[r][0]["best_of"], "games": rounds[r]}
            for r in sorted(rounds)
        ],
    }


@router.get("/schedule/me/upcoming")
def my_upcoming(request: Request):
    """The logged-in coach's open matches: this week and any earlier unplayed games, plus playoff games."""
    user = require_user(request, ACTIVE_SEASON)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        week = store.current_week(cursor, ACTIVE_SEASON)
        mine = [
            m for m in store.open_matches(cursor, ACTIVE_SEASON, week)
            if user["discord_id"] in (m["home_id"], m["away_id"])
        ]
        # Projected playoff games aren't set yet, so they aren't open matches (they still show in the schedule)
        mine = [m for m in store.present_matches(cursor, ACTIVE_SEASON, mine) if m["status"] != "projected"]
    finally:
        cursor.close()
        connection.close()

    for m in mine:
        home = m["home_id"] == user["discord_id"]
        m["opponent_id"] = m["away_id"] if home else m["home_id"]
        m["opponent_team"] = m["away_team"] if home else m["home_team"]
        m["opponent_discord"] = m["away_discord"] if home else m["home_discord"]
    return {"season": ACTIVE_SEASON, "current_week": week, "matches": mine}
