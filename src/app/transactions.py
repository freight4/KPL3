"""Roster transactions: every change to a team's roster (draft pick, swap, trade) goes through here.

The Draft tab (Draft/draft_api.py) and the Free Agents tab (Free_Agency/free_agency_api.py) each have their own
router, and both call `execute`, so the league rules are checked in one place:

- The rules are per season, on Season_Settings: roster size, point cap (and which Pokemon cost column counts),
  tier limits, captains, the draft order and the free agency settings.
- Each transaction is checked on the rosters it would leave behind, so the order of the steps inside a
  multi-swap or a trade doesn't matter.
- Team holds the current rosters; Team_Transaction records every change.

Season phases:
    pre_draft    until an admin presses Start draft (draft_started_at; needs a saved draft order). The scheduled
                 start and end (draft_scheduled_start/_end) are only shown to coaches.
    draft        teams pick in snake order. The team on the clock may also swap earlier picks
                 for undrafted Pokemon (free, and the turn doesn't advance).
    free_agency  after the last pick (draft_ended_at, the official end). Swaps and trades are free until the grace period ends;
                 after that each swapped or traded pair uses one of max_roster_edits, for every team involved.
    locked       after roster_lock_date: no swaps or trades.

Admins may act for any team (for corrections, and to test with one login). An admin's pick always goes to
the team on the clock, and during the draft only the team on the clock may swap (admins act for it). Every other
rule still applies.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from Standings.standings_api import upsert_settings

TRANSACTION_TYPES = {"pick", "swap", "trade"}
COST_FIELDS = ("tier_cost", "tier_cost_custom", "cost")

# What makes a Pokemon a captain, by Season_Settings.captain_type. A tera captain is a per-roster choice, so
# 'tera' needs a column on Team and a 'tera_captain' transaction type before it can be added here.
CAPTAIN_CHECKS = {
    "mega": lambda poke: bool(poke["is_mega"]),
}

# Grace periods end at the end of the day in this time zone (drafts usually end late at night).
LEAGUE_TZ = ZoneInfo("America/New_York")

RULE_COLUMNS = (
    "max_roster_size", "roster_points", "cost_field", "tier_limits", "captain_type", "min_captains",
    "draft_scheduled_start", "draft_scheduled_end", "draft_order", "draft_started_at", "draft_ended_at",
    "fa_grace_days", "max_roster_edits", "roster_lock_date", "locked",
)

RULE_DEFAULTS = {
    "max_roster_size": 8,
    "roster_points": None,
    "cost_field": "tier_cost_custom",
    "tier_limits": [],
    "captain_type": None,
    "min_captains": 0,
    "draft_scheduled_start": None,
    "draft_scheduled_end": None,
    "draft_order": None,
    "draft_started_at": None,
    "draft_ended_at": None,
    "fa_grace_days": 2,
    "max_roster_edits": None,
    "roster_lock_date": None,
    "locked": False,
}


class OwnershipError(HTTPException):
    """A Pokemon in the transaction isn't where the transaction expects it (e.g. a stale trade)."""

    def __init__(self, detail: str):
        super().__init__(status_code=409, detail=detail)


# ==================================================================================================
# Rules and season state
# ==================================================================================================


def _json(value):
    if value is None or isinstance(value, (list, dict)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode()
    return json.loads(value)


def load_rules(cursor, season: str, *, for_update: bool = False) -> dict:
    """The season's roster rules. With for_update, also locks the Season_Settings row, which serializes every
    transaction in the season (so two coaches can't take the same Pokemon or the same turn)."""
    cursor.execute(
        f"SELECT {', '.join(RULE_COLUMNS)} FROM Season_Settings WHERE draft_season = %s"
        + (" FOR UPDATE" if for_update else ""),
        (season,)
    )
    row = cursor.fetchone()
    rules = {**RULE_DEFAULTS, "exists": bool(row)}
    if row:
        rules.update(row)
        rules["tier_limits"] = _json(row["tier_limits"]) or []
        rules["draft_order"] = _json(row["draft_order"])
        rules["locked"] = bool(row["locked"])
    return rules


def ensure_settings_row(cursor, season: str) -> None:
    """Create the season's Season_Settings row (with the Schedule/Standings defaults) if it doesn't exist."""
    cursor.execute("SELECT 1 FROM Season_Settings WHERE draft_season = %s", (season,))
    if not cursor.fetchone():
        upsert_settings(cursor, season)


def league_stamp() -> datetime:
    """Now in league time, for the DATETIME columns of Team_Transaction and Trade (stored in US Eastern; the
    database clock is UTC, so the app writes these itself rather than using NOW())."""
    return league_now().replace(tzinfo=None)


def league_iso(value: datetime | None) -> str | None:
    """A stored league-time DATETIME as ISO text with the Eastern offset, so browsers show it in the viewer's time."""
    return value.replace(tzinfo=LEAGUE_TZ).isoformat() if value else None


def league_now() -> datetime:
    return datetime.now(LEAGUE_TZ)


def grace_ends_at(rules: dict) -> datetime | None:
    """End of day (league time) fa_grace_days after the day the draft ended; None before the draft ends."""
    end = rules["draft_ended_at"]
    if not end:
        return None
    if isinstance(end, datetime):
        end = end.date()
    return datetime.combine(end + timedelta(days=rules["fa_grace_days"]), time.max, LEAGUE_TZ)


def in_grace(rules: dict) -> bool:
    ends = grace_ends_at(rules)
    return ends is not None and league_now() <= ends


def phase(rules: dict) -> str:
    """pre_draft | draft | free_agency | locked (see the module docstring)."""
    today = league_now().date()
    if rules["roster_lock_date"] and today > rules["roster_lock_date"]:
        return "locked"
    if rules["draft_ended_at"]:
        return "free_agency"
    if rules["draft_started_at"]:
        return "draft"
    return "pre_draft"


# ==================================================================================================
# Teams, Pokemon and rosters
# ==================================================================================================


def season_teams(cursor, season: str) -> dict[int, dict]:
    """Every Team_Info row in the season, by team_id (Team_Info.unique_id)."""
    cursor.execute(
        """
        SELECT unique_id AS team_id, discord_id, discord_name, team_name, role
        FROM Team_Info
        WHERE draft_season = %s
        ORDER BY team_name
        """,
        (season,)
    )
    return {row["team_id"]: row for row in cursor.fetchall()}


def team_for_user(teams: dict[int, dict], discord_id: str) -> dict | None:
    return next((t for t in teams.values() if t["discord_id"] == discord_id), None)


def _num(value):
    return float(value) if isinstance(value, Decimal) else value


def load_pool(cursor, season: str, cost_field: str) -> dict[str, dict]:
    """The season's Pokemon by pokemon_id, with `points`: the cost that counts toward roster_points."""
    cursor.execute(
        """
        SELECT pokemon_id, name, tier, is_mega, tier_cost, tier_cost_custom, cost, sprite_path
        FROM Pokemon
        WHERE draft_season = %s
        """,
        (season,)
    )
    pool = {}
    for row in cursor.fetchall():
        row = {k: _num(v) for k, v in row.items()}
        points = row.get(cost_field)
        row["points"] = points if points is not None else row["tier_cost"]
        row["is_mega"] = bool(row["is_mega"])
        pool[row["pokemon_id"]] = row
    return pool


def load_owners(cursor, season: str) -> dict[str, int]:
    """pokemon_id -> team_id for every Pokemon on a roster this season."""
    cursor.execute(
        """
        SELECT t.pokemon_id, ti.unique_id AS team_id
        FROM Team t
        JOIN Team_Info ti ON ti.discord_id = t.discord_id AND ti.draft_season = t.draft_season
        WHERE t.draft_season = %s
        """,
        (season,)
    )
    return {row["pokemon_id"]: row["team_id"] for row in cursor.fetchall()}


def rosters_from(owners: dict[str, int]) -> dict[int, set[str]]:
    rosters: dict[int, set[str]] = {}
    for pokemon_id, team_id in owners.items():
        rosters.setdefault(team_id, set()).add(pokemon_id)
    return rosters


def count_picks(cursor, season: str) -> int:
    cursor.execute(
        "SELECT COUNT(*) AS n FROM Team_Transaction WHERE draft_season = %s AND transaction_type = 'pick'",
        (season,)
    )
    return cursor.fetchone()["n"]


def edits_used(cursor, season: str, team_id: int) -> int:
    cursor.execute(
        """
        SELECT COUNT(*) AS n FROM Team_Transaction
        WHERE draft_season = %s AND counts_against_limit = 1
          AND (primary_team_id = %s OR secondary_team_id = %s)
        """,
        (season, team_id, team_id)
    )
    return cursor.fetchone()["n"]


def edits_left(cursor, season: str, rules: dict, team_id: int) -> int | None:
    """Swaps the team has left after the grace period; None = no limit."""
    if rules["max_roster_edits"] is None:
        return None
    return max(0, rules["max_roster_edits"] - edits_used(cursor, season, team_id))


# ==================================================================================================
# Draft order and board
# ==================================================================================================


def snake_order(draft_order: list[int] | None, rounds: int) -> list[int]:
    """The team_id for each pick, first pick first: round 1 in draft_order, round 2 reversed, and so on."""
    if not draft_order:
        return []
    order = []
    for rnd in range(rounds):
        order.extend(draft_order if rnd % 2 == 0 else reversed(draft_order))
    return order


def on_the_clock(rules: dict, picks_made: int) -> dict | None:
    """The pick that is due: {pick_number, round, team_id}, or None if there is no order or every pick is made."""
    order = snake_order(rules["draft_order"], rules["max_roster_size"])
    if picks_made >= len(order):
        return None
    return {
        "pick_number": picks_made + 1,
        "round": picks_made // len(rules["draft_order"]) + 1,
        "team_id": order[picks_made],
    }


def build_board(cursor, season: str, rules: dict) -> list[dict]:
    """Every pick slot in snake order, with the Pokemon drafted there and the one in that slot now.

    Built from the draft order and the Team_Transaction log: picks fill the slots in order, then every
    swap or trade row replaces the Pokemon it gave up with the one it gained, in the slot of the team
    that held it. So the board always matches Team, without storing the board anywhere.
    """
    order = snake_order(rules["draft_order"], rules["max_roster_size"])
    teams_per_round = len(rules["draft_order"] or []) or 1
    slots = [
        {
            "pick_number": i + 1,
            "round": i // teams_per_round + 1,
            "team_id": team_id,
            "drafted_pokemon_id": None,
            "current_pokemon_id": None,
            "picked_at": None,
        }
        for i, team_id in enumerate(order)
    ]

    def replace(team_id, old, new):
        for slot in slots:
            if slot["team_id"] == team_id and slot["current_pokemon_id"] == old:
                slot["current_pokemon_id"] = new
                return

    cursor.execute(
        """
        SELECT transaction_type, primary_team_id, primary_pokemon_id, secondary_team_id, secondary_pokemon_id,
               created_at
        FROM Team_Transaction
        WHERE draft_season = %s
        ORDER BY row_id
        """,
        (season,)
    )
    picks = 0
    for row in cursor.fetchall():
        if row["transaction_type"] == "pick":
            if picks < len(slots):
                slot = slots[picks]
                slot["drafted_pokemon_id"] = slot["current_pokemon_id"] = row["primary_pokemon_id"]
                slot["picked_at"] = league_iso(row["created_at"])
            picks += 1
        elif row["secondary_pokemon_id"]:
            replace(row["primary_team_id"], row["secondary_pokemon_id"], row["primary_pokemon_id"])
            if row["secondary_team_id"]:
                replace(row["secondary_team_id"], row["primary_pokemon_id"], row["secondary_pokemon_id"])
    return slots


# ==================================================================================================
# Roster validation
# ==================================================================================================


def _limit_label(limit: dict) -> str:
    return "/".join(limit["tiers"])


def _is_captain(rules: dict, poke: dict) -> bool:
    check = CAPTAIN_CHECKS.get(rules["captain_type"] or "")
    return bool(check and check(poke))


def cheapest_completion(roster: list[dict], available: list[dict], rules: dict, slots: int,
                        captains_needed: int) -> float | None:
    """Fewest points that can fill `slots` open slots from `available` while meeting the captain rule and the
    tier limits; None if they can't be filled at all.

    Exact: Pokemon are grouped by what matters to the rules (captain or not, and which tier limits their tier
    falls under). Within a group only the cheapest `slots` can ever be worth taking, so the search tries every
    way of splitting the open slots between the groups (a few hundred combinations at most) and keeps the
    cheapest one that meets the rules.
    """
    limits = rules["tier_limits"]
    room = [lim["max"] - sum(1 for p in roster if p["tier"] in lim["tiers"]) for lim in limits]
    if any(r < 0 for r in room):
        return None   # the roster already breaks a tier limit

    groups: dict[tuple, list[float]] = {}
    for poke in available:
        key = (_is_captain(rules, poke),
               tuple(i for i, lim in enumerate(limits) if poke["tier"] in lim["tiers"]))
        groups.setdefault(key, []).append(poke["points"])
    keys = list(groups)
    # Cost of taking the n cheapest of each group: prefix sums over its cheapest `slots`
    prefix = {}
    for key in keys:
        cheapest = sorted(groups[key])[:slots]
        sums = [0.0]
        for points in cheapest:
            sums.append(sums[-1] + points)
        prefix[key] = sums

    best: float | None = None

    def search(i: int, left: int, captains: int, used: list[int], cost: float) -> None:
        nonlocal best
        if best is not None and cost >= best:
            return
        if i == len(keys):
            if left == 0 and captains >= captains_needed:
                best = cost
            return
        key = keys[i]
        is_captain, in_limits = key
        most = min(left, len(prefix[key]) - 1, *(room[j] - used[j] for j in in_limits)) if in_limits \
            else min(left, len(prefix[key]) - 1)
        for n in range(most, -1, -1):
            for j in in_limits:
                used[j] += n
            search(i + 1, left - n, captains + (n if is_captain else 0), used, cost + prefix[key][n])
            for j in in_limits:
                used[j] -= n

    search(0, slots, 0, [0] * len(limits), 0.0)
    return best


def roster_errors(team_name: str, roster_ids: set[str], pool: dict[str, dict], available_ids: set[str],
                  rules: dict) -> list[str]:
    """Why this roster breaks the season's rules (empty if it's fine).

    A roster that isn't full yet must still be completable: there must be a way to fill its open slots from
    the Pokemon nobody has, within the point cap, the tier limits and the captain rule. For example, with
    10 points left and 2 open slots, a 9-point Pokemon would leave 1 point for the last slot, which no
    Pokemon costs.
    """
    errors = []
    roster = [pool[p] for p in roster_ids if p in pool]
    size = rules["max_roster_size"]
    if len(roster) > size:
        errors.append(f"{team_name} would have {len(roster)} Pokemon; the limit is {size}.")

    for lim in rules["tier_limits"]:
        n = sum(1 for p in roster if p["tier"] in lim["tiers"])
        if n > lim["max"]:
            errors.append(f"{team_name} would have {n} Pokemon from {_limit_label(lim)}; the limit is {lim['max']}.")

    total = sum(p["points"] for p in roster)
    cap = rules["roster_points"]
    if cap is not None and total > cap:
        errors.append(f"{team_name} would have {total:g} points; the cap is {cap}.")

    captain_type = rules["captain_type"]
    captains_needed = 0
    if captain_type and captain_type in CAPTAIN_CHECKS:
        captains_needed = max(0, rules["min_captains"] - sum(1 for p in roster if _is_captain(rules, p)))

    open_slots = size - len(roster)
    if errors:
        return errors
    if open_slots <= 0:
        if captains_needed:
            errors.append(f"{team_name} needs at least {rules['min_captains']} {captain_type} captain(s).")
        return errors

    available = [pool[p] for p in available_ids if p in pool]
    cheapest = cheapest_completion(roster, available, rules, open_slots, captains_needed)
    if cheapest is None:
        what = f" including {captains_needed} more {captain_type} captain(s)" if captains_needed else ""
        errors.append(
            f"{team_name} couldn't fill its {open_slots} open slot(s){what} from the Pokemon still available "
            f"within the tier limits."
        )
    elif cap is not None and total + cheapest > cap:
        what = f" (with {captains_needed} {captain_type} captain(s))" if captains_needed else ""
        errors.append(
            f"{team_name} would have {cap - total:g} points left for {open_slots} open slot(s), but the "
            f"cheapest way to fill them{what} costs {cheapest:g}."
        )
    return errors


# ==================================================================================================
# Executing a transaction
# ==================================================================================================
# A transaction is a list of moves. Each move is one Team_Transaction row:
#   {"team": primary team_id, "gain": pokemon_id, "give": pokemon_id or None, "other": secondary team_id or None}
# pick: gain only. swap: gain + give. trade: gain (from `other`) + give (to `other`).


def plan_moves(cursor, season: str, rules: dict, moves: list[dict], teams: dict[int, dict],
               pool: dict[str, dict]) -> dict[int, set[str]]:
    """Check that the moves fit who owns what now, and that the resulting rosters follow the rules.
    Returns the new roster of every team involved. Raises 409 (OwnershipError for ownership problems)."""
    owners = load_owners(cursor, season)
    gains = [m["gain"] for m in moves]
    gives = [m["give"] for m in moves if m["give"]]
    if len(set(gains)) != len(gains) or len(set(gives)) != len(gives) or set(gains) & set(gives):
        raise HTTPException(409, "Each Pokemon can appear only once in a transaction.")

    for m in moves:
        if m["gain"] not in pool:
            raise HTTPException(404, f"Unknown Pokemon {m['gain']} for season {season}.")
        name = pool[m["gain"]]["name"]
        team_name = teams[m["team"]]["team_name"] or teams[m["team"]]["discord_name"]
        if m["other"] is None and m["gain"] in owners:
            raise OwnershipError(f"{name} is already on a roster.")
        if m["other"] is not None and owners.get(m["gain"]) != m["other"]:
            raise OwnershipError(f"{name} is no longer on the other team's roster.")
        if m["give"] and owners.get(m["give"]) != m["team"]:
            give_name = pool.get(m["give"], {}).get("name", m["give"])
            raise OwnershipError(f"{give_name} is not on {team_name}'s roster.")

    rosters = rosters_from(owners)
    involved = {m["team"] for m in moves} | {m["other"] for m in moves if m["other"] is not None}
    new = {t: set(rosters.get(t, set())) for t in involved}
    for m in moves:
        if m["give"]:
            new[m["team"]].discard(m["give"])
        new[m["team"]].add(m["gain"])
        if m["other"] is not None:
            new[m["other"]].discard(m["gain"])
            new[m["other"]].add(m["give"])

    owned_after = set(owners) - set(gives) - set(gains)
    for roster in new.values():
        owned_after |= roster
    available = set(pool) - owned_after

    errors = []
    for t in sorted(involved):
        name = teams[t]["team_name"] or teams[t]["discord_name"]
        errors += roster_errors(name, new[t], pool, available, rules)
    if errors:
        raise HTTPException(409, " ".join(errors))
    return new


def _write_moves(cursor, season: str, kind: str, moves: list[dict], teams: dict[int, dict], actor_id: str,
                 counts: bool, trade_id: int | None) -> int:
    """Apply the moves to Team and log them. Returns the transaction_id."""
    deletes, inserts = [], []
    for m in moves:
        team_discord = teams[m["team"]]["discord_id"]
        if m["give"]:
            deletes.append((team_discord, m["give"]))
        inserts.append((team_discord, m["gain"]))
        if m["other"] is not None:
            other_discord = teams[m["other"]]["discord_id"]
            deletes.append((other_discord, m["gain"]))
            inserts.append((other_discord, m["give"]))
    # Deletes first: Team allows a Pokemon on only one roster per season
    for discord_id, pokemon_id in deletes:
        cursor.execute(
            "DELETE FROM Team WHERE discord_id = %s AND draft_season = %s AND pokemon_id = %s",
            (discord_id, season, pokemon_id)
        )
    for discord_id, pokemon_id in inserts:
        cursor.execute(
            "INSERT INTO Team (discord_id, draft_season, pokemon_id) VALUES (%s, %s, %s)",
            (discord_id, season, pokemon_id)
        )

    transaction_id = None
    stamp = league_stamp()
    for m in moves:
        cursor.execute(
            """
            INSERT INTO Team_Transaction
                (transaction_id, trade_id, draft_season, transaction_type, primary_team_id, primary_pokemon_id,
                 secondary_team_id, secondary_pokemon_id, counts_against_limit, created_by_discord_id, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (transaction_id, trade_id, season, kind, m["team"], m["gain"], m["other"], m["give"],
             int(counts), actor_id, stamp)
        )
        if transaction_id is None:
            transaction_id = cursor.lastrowid
            cursor.execute("UPDATE Team_Transaction SET transaction_id = %s WHERE row_id = %s",
                           (transaction_id, transaction_id))

    invalidate_trades(cursor, season, {m["gain"] for m in moves} | {m["give"] for m in moves if m["give"]},
                      exclude=trade_id)
    return transaction_id


def invalidate_trades(cursor, season: str, pokemon_ids: set[str], exclude: int | None = None) -> None:
    """Pending trades that include any of these Pokemon can no longer happen as proposed."""
    cursor.execute(
        "SELECT trade_id, proposer_gives, recipient_gives FROM Trade WHERE draft_season = %s AND status = 'pending'",
        (season,)
    )
    stale = [
        row["trade_id"] for row in cursor.fetchall()
        if row["trade_id"] != exclude
        and (set(_json(row["proposer_gives"])) | set(_json(row["recipient_gives"]))) & pokemon_ids
    ]
    for trade_id in stale:
        cursor.execute(
            "UPDATE Trade SET status = 'invalidated', resolved_at = %s WHERE trade_id = %s",
            (league_stamp(), trade_id)
        )


def acting_team(teams: dict[int, dict], actor: dict, team_id: int | None) -> int:
    """The team the actor is acting for: their own, or (admins only) the one they chose."""
    is_admin = actor["role"] == "Admin"
    if team_id is not None:
        if team_id not in teams:
            raise HTTPException(404, "That team is not in this season.")
        if not is_admin and teams[team_id]["discord_id"] != actor["discord_id"]:
            raise HTTPException(403, "You can only make roster moves for your own team.")
        return team_id
    if actor["role"] == "Guest":
        raise HTTPException(403, "Guests can't make roster moves.")
    own = team_for_user(teams, actor["discord_id"])
    if not own:
        raise HTTPException(403, "You don't have a team this season.")
    return own["team_id"]


def execute(cursor, season: str, actor: dict, kind: str, payload: dict) -> dict:
    """Run one transaction: check the phase and turn or edit budget, validate the resulting rosters, update
    Team and log it. The caller commits.

    kind 'pick':  payload {pokemon_id, team_id?}
    kind 'swap':  payload {swaps: [{drop_id, add_id}], team_id?}
    kind 'trade': payload {trade: Trade row}; the caller has checked that the actor may accept it.
    """
    if kind not in TRANSACTION_TYPES:
        raise HTTPException(400, f"Unknown transaction type {kind}.")

    rules = load_rules(cursor, season, for_update=True)
    current = phase(rules)
    teams = season_teams(cursor, season)
    pool = load_pool(cursor, season, rules["cost_field"])
    is_admin = actor["role"] == "Admin"
    counts = False
    trade_id = None
    result: dict = {}

    if kind == "pick":
        if current != "draft":
            raise HTTPException(409, "Picks can only be made during the draft.")
        picks_made = count_picks(cursor, season)
        clock = on_the_clock(rules, picks_made)
        if clock is None:
            raise HTTPException(409, "Every pick in the draft has been made.")
        team_id = acting_team(teams, actor, payload.get("team_id") or (clock["team_id"] if is_admin else None))
        if team_id != clock["team_id"]:
            on_clock = teams.get(clock["team_id"], {})
            raise HTTPException(409, f"It's not your turn: {on_clock.get('team_name') or 'another team'} is on the clock.")
        moves = [{"team": team_id, "gain": payload["pokemon_id"], "give": None, "other": None}]
        result["pick_number"] = clock["pick_number"]

    elif kind == "swap":
        swaps = payload["swaps"]
        if not swaps:
            raise HTTPException(400, "Choose at least one Pokemon to drop and one to add.")
        team_id = acting_team(teams, actor, payload.get("team_id"))
        if current == "draft":
            clock = on_the_clock(rules, count_picks(cursor, season))
            if clock is None or clock["team_id"] != team_id:
                raise HTTPException(409, "During the draft only the team on the clock can swap, and only its own picks.")
        elif current == "free_agency":
            counts = not in_grace(rules)
            left = edits_left(cursor, season, rules, team_id) if counts else None
            if left is not None and len(swaps) > left:
                raise HTTPException(409, f"This needs {len(swaps)} roster edit(s); {teams[team_id]['team_name']} has {left} left.")
        elif current == "locked":
            raise HTTPException(409, "Rosters are locked for the season.")
        else:
            raise HTTPException(409, "Swaps open once the draft starts.")
        moves = [{"team": team_id, "gain": s["add_id"], "give": s["drop_id"], "other": None} for s in swaps]

    else:  # trade
        trade = payload["trade"]
        if current != "free_agency":
            raise HTTPException(409, "Trades can only be made during free agency." if current != "locked"
                                else "Rosters are locked for the season.")
        trade_id = trade["trade_id"]
        proposer, recipient = trade["proposer_team_id"], trade["recipient_team_id"]
        gives, gets = _json(trade["proposer_gives"]), _json(trade["recipient_gives"])
        if len(gives) != len(gets) or not gives:
            raise HTTPException(409, "A trade must swap the same number of Pokemon each way.")
        if proposer not in teams or recipient not in teams:
            raise HTTPException(404, "A team in this trade is not in the season.")
        # Like a swap, each traded pair uses one edit for both teams (free during the grace period)
        counts = not in_grace(rules)
        if counts:
            for t in (proposer, recipient):
                left = edits_left(cursor, season, rules, t)
                if left is not None and len(gives) > left:
                    raise HTTPException(409, f"This trade needs {len(gives)} roster edit(s); {teams[t]['team_name']} has {left} left.")
        # Pair the Pokemon: the proposer gains recipient_gives[i] and gives up proposer_gives[i]
        moves = [{"team": proposer, "gain": got, "give": gave, "other": recipient} for gave, got in zip(gives, gets)]
        team_id = proposer

    plan_moves(cursor, season, rules, moves, teams, pool)
    transaction_id = _write_moves(cursor, season, kind, moves, teams, actor["discord_id"], counts, trade_id)

    if kind == "pick" and on_the_clock(rules, count_picks(cursor, season)) is None:
        # Last pick: the draft is over and free agency starts
        cursor.execute("UPDATE Season_Settings SET draft_ended_at = %s WHERE draft_season = %s",
                       (league_stamp(), season))
        result["draft_complete"] = True

    return {
        **result,
        "transaction_id": transaction_id,
        "team_id": team_id,
        "team_name": teams[team_id]["team_name"],
        "discord_id": teams[team_id]["discord_id"],
        "counts_against_limit": counts,
    }


def preview_trade(cursor, season: str, proposer: int, recipient: int, gives: list[str], gets: list[str]) -> None:
    """Check a proposed trade against the rosters and rules as they are now (no locks, no writes)."""
    rules = load_rules(cursor, season)
    if phase(rules) != "free_agency":
        raise HTTPException(409, "Trades can only be proposed during free agency.")
    if not gives or len(gives) != len(gets):
        raise HTTPException(400, "A trade must swap the same number of Pokemon each way.")
    teams = season_teams(cursor, season)
    pool = load_pool(cursor, season, rules["cost_field"])
    moves = [{"team": proposer, "gain": got, "give": gave, "other": recipient} for gave, got in zip(gives, gets)]
    plan_moves(cursor, season, rules, moves, teams, pool)


def season_state(cursor, season: str, rules: dict | None = None) -> dict:
    """Phase, grace period and draft clock for the season (shared by both tabs' read endpoints)."""
    rules = rules or load_rules(cursor, season)
    picks_made = count_picks(cursor, season)
    ends = grace_ends_at(rules)
    return {
        "phase": phase(rules),
        "picks_made": picks_made,
        "total_picks": len(snake_order(rules["draft_order"], rules["max_roster_size"])),
        "on_the_clock": on_the_clock(rules, picks_made) if phase(rules) == "draft" else None,
        "grace_ends_at": ends.isoformat() if ends else None,
        "in_grace": in_grace(rules),
    }


def rules_out(rules: dict) -> dict:
    """Rules as JSON-safe values. The draft times are stored in league time and sent with its offset,
    so each browser shows them in the viewer's own time."""
    out = {k: v for k, v in rules.items()}
    for key in ("draft_scheduled_start", "draft_scheduled_end", "draft_started_at", "draft_ended_at"):
        if isinstance(out.get(key), datetime):
            out[key] = league_iso(out[key])
        elif isinstance(out.get(key), date):    # draft_ended_at before migration 007
            out[key] = out[key].isoformat()
    if isinstance(out.get("roster_lock_date"), date):
        out["roster_lock_date"] = out["roster_lock_date"].isoformat()
    return out
