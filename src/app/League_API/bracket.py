"""Single-elimination playoff bracket. Pure Python, no database.

The bracket has a power-of-two number of positions. When fewer teams qualify, the top seeds get byes and
start in round 2.

Seeding modes:
- locked: the standard bracket (4 teams: 1v4, 2v3; 8 teams: 1v8, 4v5, 2v7, 3v6).
- select: round-1 pairings are picked. The highest seed that has no opponent yet picks one from the teams
  still unpaired (any seed), then the next highest unpaired seed picks, and so on; the last two play each
  other. Each pair takes the round-1 slot of its picker in the standard bracket, or the first free slot if
  that one is taken. Picks happen in round 1 only.

Rounds and slots are numbered from 1. The winner of round r, slot s goes to round r + 1, slot ceil(s / 2), as
the home team if s is odd and the away team if s is even.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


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

    for s in range(1, size // 2 + 1):
        top, bottom = order[2 * s - 2], order[2 * s - 1]
        if bottom > p:
            # Bye: the seed goes straight to round 2
            _place(slots, 2, s, seeded_ids[top - 1], top, size)
            del slots[(1, s)]
        elif mode == "locked":
            slot = slots[(1, s)]
            slot.home_id, slot.home_seed = seeded_ids[top - 1], top
            slot.away_id, slot.away_seed = seeded_ids[bottom - 1], bottom

    result = sorted(slots.values(), key=lambda x: (x.round, x.slot))
    pool = select_pool(seeded_ids)
    if mode == "select" and len(pool) == 2:
        # Nothing to pick: the only two round-1 teams play each other
        _fill(seeded_ids, [s for s in result if s.round == 1], pool[0], pool[1])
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


def select_pool(seeded_ids: list[str]) -> list[int]:
    """Seeds that play in round 1 (no bye)."""
    p = len(seeded_ids)
    size = bracket_size(p)
    byes = size - p
    return list(range(byes + 1, p + 1))


def current_picker(seeded_ids: list[str], round1: list[Slot]) -> int | None:
    """Seed whose turn it is to pick, or None when every round-1 pair is set.

    When only two unpaired teams are left, they are paired automatically by apply_pick's caller, so this
    returns None in that case too.
    """
    paired = {s for slot in round1 for s in (slot.home_seed, slot.away_seed) if s}
    unpaired = [s for s in select_pool(seeded_ids) if s not in paired]
    if len(unpaired) <= 2:
        return None
    return min(unpaired)


def apply_pick(seeded_ids: list[str], round1: list[Slot], picker_seed: int, opponent_seed: int) -> list[Slot]:
    """Record `picker_seed` choosing `opponent_seed`. If only two teams are then left, pair them too.

    Returns the round-1 slots that changed.
    """
    pool = select_pool(seeded_ids)
    paired = {s for slot in round1 for s in (slot.home_seed, slot.away_seed) if s}
    unpaired = [s for s in pool if s not in paired]

    if current_picker(seeded_ids, round1) != picker_seed:
        raise BracketError("It is not this seed's turn to pick.")
    if opponent_seed == picker_seed or opponent_seed not in unpaired:
        raise BracketError("That opponent is not available.")

    changed = [_fill(seeded_ids, round1, picker_seed, opponent_seed)]
    remaining = [s for s in unpaired if s not in (picker_seed, opponent_seed)]
    if len(remaining) == 2:
        changed.append(_fill(seeded_ids, round1, min(remaining), max(remaining)))
    return changed


def _fill(seeded_ids, round1: list[Slot], home_seed: int, away_seed: int) -> Slot:
    size = bracket_size(len(seeded_ids))
    order = standard_order(size)
    empty = [s for s in round1 if s.home_id is None]
    picker_slot = math.ceil((order.index(home_seed) + 1) / 2)
    target = next((s for s in empty if s.slot == picker_slot), None) or min(empty, key=lambda s: s.slot)
    target.home_id, target.home_seed = seeded_ids[home_seed - 1], home_seed
    target.away_id, target.away_seed = seeded_ids[away_seed - 1], away_seed
    return target
