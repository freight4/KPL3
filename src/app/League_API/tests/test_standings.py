from League_API.standings import compute_standings


def game(home, away, winner, margin):
    """A normal N-0 game."""
    return {
        "home_id": home, "away_id": away, "winner_id": winner,
        "home_score": margin if winner == home else 0,
        "away_score": margin if winner == away else 0,
    }


def order(rows):
    return [r.team_id for r in rows]


def by_id(rows):
    return {r.team_id: r for r in rows}


def test_record_then_point_diff():
    matches = [
        game("a", "b", "a", 3),
        game("c", "d", "c", 1),
        game("a", "c", "a", 2),
        game("b", "d", "b", 6),
    ]
    rows = compute_standings(["a", "b", "c", "d"], matches)
    assert order(rows) == ["a", "b", "c", "d"]
    # b and c are both 1-1; b's PD is +3, c's is -1
    assert by_id(rows)["b"].separated_by == "point_diff"
    assert rows[0].separated_by == "win_pct"
    assert rows[-1].separated_by is None


def test_opponents_win_pct_breaks_tie():
    # x and y: both 1-0 with the same margin; x beat a stronger team than y did.
    matches = [
        game("x", "strong", "x", 2),
        game("y", "weak", "y", 2),
        game("strong", "weak", "strong", 1),
        game("strong", "z", "strong", 1),
        game("z", "weak", "z", 1),
    ]
    rows = compute_standings(["x", "y", "strong", "weak", "z"], matches)
    o = order(rows)
    assert o.index("x") < o.index("y")
    assert by_id(rows)["x"].separated_by == "opp_win_pct"


def test_two_team_head_to_head():
    # a and b both 1-1; a beat b. Only record and head-to-head are in the list.
    matches = [
        game("a", "b", "a", 2),
        game("c", "a", "c", 3),
        game("b", "d", "b", 5),
    ]
    rows = compute_standings(["a", "b", "c", "d"], matches, tiebreakers=["win_pct", "head_to_head"])
    o = order(rows)
    assert o.index("a") == o.index("b") - 1
    assert by_id(rows)["a"].separated_by == "head_to_head"


def test_points_scored_after_head_to_head():
    # p and q never played each other; same record, PD and opponents' strength; different points scored.
    matches = [
        game("p", "o1", "p", 6),
        game("o2", "p", "o2", 4),
        game("q", "o2", "q", 3),
        game("o1", "q", "o1", 1),
    ]
    rows = compute_standings(["p", "q", "o1", "o2"], matches)
    r = by_id(rows)
    assert r["p"].point_diff == r["q"].point_diff == 2
    assert r["p"].points_for == 6 and r["q"].points_for == 3
    o = order(rows)
    assert o.index("p") < o.index("q")


def test_three_way_cycle_is_pending_until_draw():
    cycle = [game("a", "b", "a", 2), game("b", "c", "b", 2), game("c", "a", "c", 2)]
    rows = compute_standings(["a", "b", "c"], cycle)
    assert [r.draw_pending for r in rows] == [True, True, True]
    assert all(r.draw_rank is None for r in rows)

    ranks = {"c": 1, "a": 2, "b": 3}
    rows = compute_standings(["a", "b", "c"], cycle, draw_ranks=ranks)
    assert order(rows) == ["c", "a", "b"]
    assert not any(r.draw_pending for r in rows)
    assert rows[0].separated_by == "draw"
    assert [r.draw_rank for r in rows] == [1, 2, 3]


def test_draw_needs_a_distinct_rank_for_every_tied_team():
    cycle = [game("a", "b", "a", 2), game("b", "c", "b", 2), game("c", "a", "c", 2)]
    # One team has no rank yet
    rows = compute_standings(["a", "b", "c"], cycle, draw_ranks={"a": 1, "b": 2, "c": None})
    assert all(r.draw_pending for r in rows)
    # Two teams share a rank (e.g. typed in by hand)
    rows = compute_standings(["a", "b", "c"], cycle, draw_ranks={"a": 1, "b": 1, "c": 2})
    assert all(r.draw_pending for r in rows)


def test_draw_ranks_only_matter_for_unbroken_ties():
    ranks = {"c": 1, "a": 2, "b": 3}
    # An admin fixes a score: a beat c by 3 instead of losing. The tie is gone; the draw no longer decides it.
    fixed = [game("a", "b", "a", 2), game("b", "c", "b", 2), game("c", "a", "a", 3)]
    rows = compute_standings(["a", "b", "c"], fixed, draw_ranks=ranks)
    assert order(rows)[0] == "a"
    assert not any(r.separated_by == "draw" for r in rows)


def test_sweep_rule_in_three_way_tie():
    # a, b, c all 2-1 with PD 0; a beat both b and c; b and c never played.
    matches = [
        game("a", "b", "a", 2),
        game("a", "c", "a", 2),
        game("d", "a", "d", 4),
        game("b", "d", "b", 1),
        game("b", "e", "b", 1),
        game("c", "d", "c", 1),
        game("c", "e", "c", 1),
    ]
    rows = compute_standings(["a", "b", "c", "d", "e"], matches,
                             tiebreakers=["win_pct", "point_diff", "head_to_head"])
    o = order(rows)
    assert o[0] == "a"
    assert by_id(rows)["a"].separated_by == "head_to_head"


def test_independent_tie_groups():
    # Two separate 2-way ties at different records, each settled by head-to-head.
    matches = [
        game("a", "b", "a", 1),
        game("c", "d", "c", 1),
        game("a", "x", "a", 1),
        game("b", "x", "b", 1),
        game("x", "c", "x", 2),
        game("x", "d", "x", 2),
    ]
    rows = compute_standings(["a", "b", "c", "d", "x"], matches,
                             tiebreakers=["win_pct", "point_diff", "head_to_head"])
    o = order(rows)
    assert o.index("a") < o.index("b")
    assert o.index("c") < o.index("d")


def test_custom_order_always_starts_with_record():
    matches = [game("a", "b", "a", 1), game("c", "b", "c", 6)]
    rows = compute_standings(["a", "b", "c"], matches, tiebreakers=["points_scored"])
    assert order(rows)[-1] == "b"   # 0-2 is last even though points scored was listed first


def test_no_games_yet():
    rows = compute_standings(["a", "b"], [])
    assert [r.wins for r in rows] == [0, 0]
    assert all(r.draw_pending for r in rows)
