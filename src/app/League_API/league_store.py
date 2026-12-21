"""Database reads shared by the league APIs."""

from __future__ import annotations

import json
from datetime import datetime

from .bracket import round_names
from .standings import DEFAULT_TIEBREAKERS, TIEBREAKER_LABELS, compute_standings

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
        elif key in ("games", "payload", "tiebreakers", "playoff_seeds", "playoff_best_of_rounds"):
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
            "playoff_teams": None,
            "playoff_best_of": 3,
            "playoff_best_of_rounds": None,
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
            (draft_season, games_per_team, games_per_week, playoff_teams, playoff_best_of,
             playoff_best_of_rounds, playoff_seeding_mode, playoff_seeds, tiebreakers, locked)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            games_per_team = VALUES(games_per_team),
            games_per_week = VALUES(games_per_week),
            playoff_teams = VALUES(playoff_teams),
            playoff_best_of = VALUES(playoff_best_of),
            playoff_best_of_rounds = VALUES(playoff_best_of_rounds),
            playoff_seeding_mode = VALUES(playoff_seeding_mode),
            playoff_seeds = VALUES(playoff_seeds),
            tiebreakers = VALUES(tiebreakers),
            locked = VALUES(locked)
        """,
        (
            season,
            merged["games_per_team"] or 0,
            merged["games_per_week"] or 0,
            merged["playoff_teams"],
            merged["playoff_best_of"],
            json.dumps(merged["playoff_best_of_rounds"]) if merged["playoff_best_of_rounds"] is not None else None,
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


def log(cursor, season: str, type_: str, *, status: str, match_id=None, discord_id=None, payload=None) -> int:
    """A row in Discord_API_Log: Discord traffic only (reminder DMs)."""
    cursor.execute(
        """
        INSERT INTO Discord_API_Log (draft_season, type, match_id, discord_id, payload, status)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (season, type_, match_id, discord_id, json.dumps(payload) if payload is not None else None, status)
    )
    return cursor.lastrowid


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
