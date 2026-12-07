"""Load one season's Pokemon from scripts/outputs/<season>/pokemon-data.json into the Pokemon table.

Usage (from the repo root):
    python scripts/db/load_pokemon.py s4             # replace season s4's rows
    python scripts/db/load_pokemon.py s4 --dry-run   # validate the JSON only, no DB connection

Replaces every row for that season in one transaction, so it is safe to re-run. Afterwards it lists draft
picks (Team rows) whose pokemon_id is not in the season. Table layout: schema.sql in this folder.
DB credentials come from env/database.env (KPL_DB_HOST, KPL_DB_USERNAME, KPL_DB_PASSWORD).
"""
import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "src" / "app"

# Older seasons' JSON predates the formatName field
DEFAULT_FORMAT = {"s3": "gen9ou", "s4": "champions"}


def pokemon_id(num, forme):
    """Same rule as pokemonId() in src/app/classes/Pokemon.ts."""
    return f"{num}_{forme}" if forme and str(forme).strip() else str(num)


def to_rows(records, season):
    """Map pokemon-data.json records to Pokemon table rows. Handles both current and pre-camelCase (s3) fields."""
    rows, seen = [], set()
    for r in records:
        row_season = r.get("draftSeason") or r.get("draft_season") or season
        if row_season != season:
            raise ValueError(f"{r['name']}: draftSeason is {row_season!r}, expected {season!r}")

        pid = pokemon_id(r["num"], r.get("forme"))
        if pid in seen:
            raise ValueError(f"duplicate pokemon_id {pid!r} ({r['name']})")
        seen.add(pid)

        custom = r.get("tierCostCustom")
        forme = r.get("forme") or None
        stats = r.get("baseStats", {})
        bst = r.get("baseStatTotal", sum(stats.values()))
        rows.append((
            season,
            pid,
            r["name"],
            int(r["num"]),
            forme,
            1 if r.get("isMega", "Mega" in (forme or "")) else 0,
            r.get("tier"),
            r.get("formatName") or r.get("format_name") or DEFAULT_FORMAT.get(season, ""),
            int(custom) if isinstance(custom, (int, float)) else None,
            r.get("tierCost", 0),
            r.get("teraCost", 0),
            r.get("cost", r.get("tierCost", 0)),
            bst,
            r.get("effectiveBaseStatTotal", bst - min(stats.get("atk", 0), stats.get("spa", 0))),
            1 if r.get("isTeraCaptain") else 0,
            r.get("spritePath") or f"/sprite_folder/sprites/{pid}.png",
            json.dumps(r.get("types", [])),
            json.dumps(r.get("abilities", {})),
            json.dumps(r.get("abilityDefenses", {})),
            json.dumps(stats),
            json.dumps(r.get("defensiveTypes", {})),
            json.dumps(r.get("learnset", [])),
            json.dumps(r.get("tierCostExternalList", [])),
        ))
    return rows


INSERT_SQL = """
    INSERT INTO Pokemon (
        draft_season, pokemon_id, name, num, forme, is_mega, tier, format_name, tier_cost_custom,
        tier_cost, tera_cost, cost, base_stat_total, effective_base_stat_total, is_tera_captain, sprite_path,
        types, abilities, ability_defenses, base_stats, defensive_types, learnset, tier_cost_external_list
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("season", help="season folder under scripts/outputs, e.g. s4")
    parser.add_argument("--dry-run", action="store_true", help="validate the JSON without touching the DB")
    args = parser.parse_args()

    data_file = REPO_ROOT / "scripts" / "outputs" / args.season / "pokemon-data.json"
    if not data_file.exists():
        sys.exit(f"Not found: {data_file}")

    records = json.loads(data_file.read_text(encoding="utf-8"))
    rows = to_rows(records, args.season)
    print(f"{data_file.relative_to(REPO_ROOT)}: {len(rows)} Pokemon for season {args.season}")

    if args.dry_run:
        print("Dry run: nothing written.")
        return

    import os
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
    cursor = connection.cursor()
    try:
        connection.start_transaction()
        cursor.execute("DELETE FROM Pokemon WHERE draft_season = %s", (args.season,))
        deleted = cursor.rowcount
        cursor.executemany(INSERT_SQL, rows)
        connection.commit()
        print(f"Replaced {deleted} existing rows with {len(rows)} rows.")

        cursor.execute(
            """
            SELECT t.discord_id, t.pokemon_id
            FROM Team t
            LEFT JOIN Pokemon p ON p.draft_season = t.draft_season AND p.pokemon_id = t.pokemon_id
            WHERE t.draft_season = %s AND p.pokemon_id IS NULL
            """,
            (args.season,),
        )
        orphans = cursor.fetchall()
        if orphans:
            print(f"Warning: {len(orphans)} draft picks point to Pokemon not in {args.season}:")
            for discord_id, pid in orphans:
                print(f"  discord_id={discord_id} pokemon_id={pid}")
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()
