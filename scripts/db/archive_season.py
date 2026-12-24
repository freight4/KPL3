"""Archive one season's schedule, results, match submissions, reminders and settings to a JSON file.

Usage (from the repo root):
    python scripts/db/archive_season.py s4            # write scripts/archive/s4.json only
    python scripts/db/archive_season.py s4 --delete   # write it, check it, then delete the season's rows

Archived tables: Matchup, Match_Submission, Discord_API_Log, Season_Settings, Trade (deleted with --delete). The file also
holds the final standings, the season's Team_Info rows (team names, draw ranks) and its Team_Transaction rows (every roster
change); Team_Info, Team, Team_Transaction and Pokemon are not deleted.
--delete runs in one transaction, only after the file has been written and read back with matching counts.
DB credentials come from env/database.env (KPL_DB_HOST, KPL_DB_USERNAME, KPL_DB_PASSWORD).
"""
import argparse
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src" / "app"))

# Importing the Standings API loads src/app/config.py, so both env files (database.env, discord.env) must exist
from Standings.standings_api import compute_standings  # noqa: E402

ARCHIVED_TABLES = ["Matchup", "Match_Submission", "Discord_API_Log", "Season_Settings", "Trade"]
JSON_COLUMNS = {"games", "payload", "tiebreakers", "playoff_seeds", "playoff_best_of_rounds", "playoff_round_dates", "tier_limits", "draft_order",
                "proposer_gives", "recipient_gives"}


def to_jsonable(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, (datetime, date)):
            value = value.isoformat()
        elif isinstance(value, Decimal):
            value = float(value)
        elif key in JSON_COLUMNS and isinstance(value, (str, bytes, bytearray)):
            value = json.loads(value)
        out[key] = value
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("season", help="season to archive, e.g. s4")
    parser.add_argument("--delete", action="store_true", help="delete the archived rows after writing the file")
    args = parser.parse_args()

    import mysql.connector
    from dotenv import load_dotenv

    env_file = REPO_ROOT / "env" / "database.env"
    if not env_file.exists():
        sys.exit(f"Not found: {env_file} (needs KPL_DB_HOST, KPL_DB_USERNAME, KPL_DB_PASSWORD)")
    load_dotenv(env_file)

    connection = mysql.connector.connect(
        host=os.getenv("KPL_DB_HOST"),
        user=os.getenv("KPL_DB_USERNAME"),
        password=os.getenv("KPL_DB_PASSWORD"),
        database="dbmaster",
    )
    cursor = connection.cursor(dictionary=True)
    try:
        archive = {"season": args.season, "archived_at": datetime.now().isoformat(), "tables": {}}
        for table in ARCHIVED_TABLES:
            cursor.execute(f"SELECT * FROM {table} WHERE draft_season = %s", (args.season,))
            archive["tables"][table] = [to_jsonable(r) for r in cursor.fetchall()]

        cursor.execute(
            "SELECT discord_id, discord_name, team_name, role, tiebreak_rank FROM Team_Info WHERE draft_season = %s",
            (args.season,)
        )
        archive["team_info"] = cursor.fetchall()

        # Every roster change (kept in the database too, with Team)
        cursor.execute("SELECT * FROM Team_Transaction WHERE draft_season = %s ORDER BY row_id", (args.season,))
        archive["team_transactions"] = [to_jsonable(r) for r in cursor.fetchall()]

        # Final standings, with the season's tiebreakers and any recorded draws
        matches = archive["tables"]["Matchup"]
        regular = [m for m in matches if m["stage"] == "regular"]
        teams = sorted({t for m in regular for t in (m["home_id"], m["away_id"]) if t})
        played = [m for m in regular if m["status"] in ("final", "disputed") and m["winner_id"]]
        settings = archive["tables"]["Season_Settings"]
        tiebreakers = settings[0]["tiebreakers"] if settings else None
        draw_ranks = {r["discord_id"]: r["tiebreak_rank"] for r in archive["team_info"]}
        archive["final_standings"] = [r.__dict__ for r in compute_standings(teams, played, tiebreakers, draw_ranks)]

        out_dir = REPO_ROOT / "scripts" / "archive"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"{args.season}.json"
        out_file.write_text(json.dumps(archive, indent=2), encoding="utf-8")
        counts = {t: len(rows) for t, rows in archive["tables"].items()}
        print(f"Wrote {out_file.relative_to(REPO_ROOT)}: " + ", ".join(f"{t} {n}" for t, n in counts.items()))

        if not args.delete:
            print("Nothing deleted (pass --delete to remove these rows from the database).")
            return

        # Read the file back before deleting anything
        written = json.loads(out_file.read_text(encoding="utf-8"))
        if {t: len(rows) for t, rows in written["tables"].items()} != counts:
            sys.exit("The written file does not match what was read; nothing deleted.")

        connection.start_transaction()
        for table in ARCHIVED_TABLES:
            cursor.execute(f"DELETE FROM {table} WHERE draft_season = %s", (args.season,))
            print(f"Deleted {cursor.rowcount} rows from {table}.")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
