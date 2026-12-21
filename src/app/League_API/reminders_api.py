"""Discord reminder DMs: each coach gets a list of their open matches (admin button).

Needs DISCORD_BOT_TOKEN in an env file. The bot must share a server with each coach, and the coach must allow
DMs from server members; failures are reported back per coach and logged. Use dry_run to preview messages.
"""

import time

import httpx
from fastapi import APIRouter, HTTPException, Request

from auth_guard import get_db_connection, require_admin
from config import ACTIVE_SEASON, DISCORD_BOT_TOKEN

from . import league_store as store
from .league_schema import ReminderRequest

router = APIRouter()

DISCORD_API = "https://discord.com/api/v10"


def build_message(season: str, team_name: str | None, matches: list[dict], me: str) -> str:
    lines = [f"**KPL {season}**: {team_name or 'your team'} has {len(matches)} open match(es):"]
    for m in matches:
        opp = m["away_id"] if m["home_id"] == me else m["home_id"]
        opp_team = m["away_team"] if m["home_id"] == me else m["home_team"]
        when = f"Week {m['week']}" if m["stage"] == "regular" else f"Playoffs, {m.get('round_name') or 'round ' + str(m['playoff_round'])}"
        series = f" (best of {m['best_of']})" if m["best_of"] > 1 else ""
        lines.append(f"• {when}: vs **{opp_team or 'TBD'}** (<@{opp}>){series}")
    lines.append("Reach out to your opponents to set up your games, and report scores on the Schedule page.")
    return "\n".join(lines)


def _post(client: httpx.Client, path: str, json: dict) -> httpx.Response:
    """POST to Discord, waiting and retrying once if rate limited."""
    response = client.post(f"{DISCORD_API}{path}", json=json)
    if response.status_code == 429:
        time.sleep(float(response.json().get("retry_after", 1)))
        response = client.post(f"{DISCORD_API}{path}", json=json)
    return response


def send_dm(client: httpx.Client, discord_id: str, content: str) -> str | None:
    """Send a DM. Returns None on success, or an error message."""
    channel = _post(client, "/users/@me/channels", {"recipient_id": discord_id})
    if channel.status_code >= 300:
        return f"Could not open a DM ({channel.status_code}): {channel.text[:200]}"
    sent = _post(client, f"/channels/{channel.json()['id']}/messages", {"content": content})
    if sent.status_code >= 300:
        return f"Could not send ({sent.status_code}): {sent.text[:200]}"
    return None


@router.post("/discord/remind")
def send_reminders(body: ReminderRequest, request: Request):
    season = body.season or ACTIVE_SEASON
    require_admin(request, season)
    if not body.dry_run and not DISCORD_BOT_TOKEN:
        raise HTTPException(503, "Discord messaging is not set up: add DISCORD_BOT_TOKEN to the env files.")

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        week = body.through_week or store.current_week(cursor, season)
        names = store.team_names(cursor, season)
        # Projected playoff matchups are not set yet, so they are left out of reminders
        matches = [
            m for m in store.present_matches(cursor, season, store.open_matches(cursor, season, week))
            if m["status"] != "projected"
        ]

        per_coach: dict[str, list] = {}
        for m in matches:
            for side in ("home_id", "away_id"):
                per_coach.setdefault(m[side], []).append(m)

        # Last reminder actually sent to each coach, to skip sending the same list twice
        cursor.execute(
            """
            SELECT discord_id, payload FROM Discord_API_Log
            WHERE draft_season = %s AND type = 'reminder_dm' AND status = 'sent'
            ORDER BY log_id
            """,
            (season,)
        )
        last_sent = {r["discord_id"]: (store._json(r["payload"]) or {}).get("match_ids") for r in cursor.fetchall()}

        results = []
        client = httpx.Client(
            headers={"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}, timeout=10
        ) if not body.dry_run else None
        try:
            for discord_id, coach_matches in per_coach.items():
                match_ids = sorted(m["match_id"] for m in coach_matches)
                team = (names.get(discord_id) or {}).get("team_name")
                message = build_message(season, team, coach_matches, discord_id)
                entry = {"discord_id": discord_id, "team_name": team, "matches": len(coach_matches)}

                if body.dry_run:
                    results.append({**entry, "status": "preview", "message": message})
                    continue
                if last_sent.get(discord_id) == match_ids and not body.force:
                    results.append({**entry, "status": "skipped", "reason": "Same reminder already sent"})
                    continue

                error = send_dm(client, discord_id, message)
                status = "failed" if error else "sent"
                store.log(cursor, season, "reminder_dm", discord_id=discord_id, status=status,
                          payload={"match_ids": match_ids, "through_week": week, "error": error})
                connection.commit()
                results.append({**entry, "status": status, **({"error": error} if error else {})})
        finally:
            if client:
                client.close()

        return {"season": season, "through_week": week, "results": results}
    finally:
        cursor.close()
        connection.close()
