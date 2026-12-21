"""Access checks and score validation, with the database replaced by an in-memory Team_Info table."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import auth_guard
from League_API.league_schema import GameResult, ScoreReport
from League_API.match_api import result_columns

TEAM_INFO = {
    ("admin1", "s4"): {"discord_id": "admin1", "draft_season": "s4", "discord_name": "A", "team_name": "Admins", "role": "Admin"},
    ("p1", "s4"): {"discord_id": "p1", "draft_season": "s4", "discord_name": "P1", "team_name": "One", "role": "Player"},
    ("p2", "s4"): {"discord_id": "p2", "draft_season": "s4", "discord_name": "P2", "team_name": "Two", "role": "Player"},
    ("p3", "s4"): {"discord_id": "p3", "draft_season": "s4", "discord_name": "P3", "team_name": "Three", "role": "Player"},
    ("g1", "s4"): {"discord_id": "g1", "draft_season": "s4", "discord_name": "G", "team_name": None, "role": "Guest"},
}


class FakeCursor:
    def execute(self, query, params):
        self.row = TEAM_INFO.get(tuple(params))

    def fetchone(self):
        return self.row

    def close(self):
        pass


class FakeConnection:
    def cursor(self, dictionary=False):
        return FakeCursor()

    def close(self):
        pass


@pytest.fixture(autouse=True)
def fake_db(monkeypatch):
    monkeypatch.setattr(auth_guard, "get_db_connection", lambda: FakeConnection())


def request_as(discord_id=None):
    session = {"user": {"discord_id": discord_id, "role": "Admin"}} if discord_id else {}
    return SimpleNamespace(session=session)


MATCH = {"match_id": 1, "draft_season": "s4", "home_id": "p1", "away_id": "p2", "best_of": 1}
SERIES = {**MATCH, "best_of": 3}


# --- access -----------------------------------------------------------------------------------------------

def test_not_logged_in():
    with pytest.raises(HTTPException) as e:
        auth_guard.require_admin(request_as(None), "s4")
    assert e.value.status_code == 401


@pytest.mark.parametrize("who", ["p1", "g1"])
def test_admin_only_refuses_players_and_guests(who):
    with pytest.raises(HTTPException) as e:
        auth_guard.require_admin(request_as(who), "s4")
    assert e.value.status_code == 403


def test_admin_allowed():
    assert auth_guard.require_admin(request_as("admin1"), "s4")["role"] == "Admin"


def test_role_comes_from_database_not_session():
    # The session claims Admin (see request_as), but p1's Team_Info row says Player.
    with pytest.raises(HTTPException):
        auth_guard.require_admin(request_as("p1"), "s4")


def test_not_registered_for_season():
    with pytest.raises(HTTPException) as e:
        auth_guard.require_user(request_as("p1"), "s5")
    assert e.value.status_code == 403


@pytest.mark.parametrize("who,allowed", [("p1", True), ("p2", True), ("admin1", True), ("p3", False), ("g1", False)])
def test_only_the_two_coaches_or_admin(who, allowed):
    if allowed:
        auth_guard.require_coach_of(request_as(who), MATCH)
    else:
        with pytest.raises(HTTPException) as e:
            auth_guard.require_coach_of(request_as(who), MATCH)
        assert e.value.status_code == 403


# --- score validation -------------------------------------------------------------------------------------

def test_single_game():
    cols = result_columns(MATCH, ScoreReport(home_score=3, away_score=0, winner_id="p1"))
    assert cols["winner_id"] == "p1" and cols["home_score"] == 3 and cols["games"] is None


def test_forfeit_with_nonzero_losing_score_is_allowed():
    cols = result_columns(MATCH, ScoreReport(home_score=1, away_score=4, winner_id="p1"))
    assert cols["winner_id"] == "p1"


@pytest.mark.parametrize("report", [
    ScoreReport(home_score=3, away_score=0, winner_id="p3"),      # winner not in the match
    ScoreReport(home_score=3, away_score=0),                       # missing winner
])
def test_bad_single_game(report):
    with pytest.raises(HTTPException) as e:
        result_columns(MATCH, report)
    assert e.value.status_code == 400


def test_series():
    games = [GameResult(home_score=2, away_score=0, winner_id="p1"),
             GameResult(home_score=0, away_score=1, winner_id="p2"),
             GameResult(home_score=4, away_score=0, winner_id="p1")]
    cols = result_columns(SERIES, ScoreReport(games=games))
    assert (cols["home_wins"], cols["away_wins"], cols["winner_id"]) == (2, 1, "p1")
    assert (cols["home_score"], cols["away_score"]) == (6, 1)


def test_series_must_be_finished():
    games = [GameResult(home_score=2, away_score=0, winner_id="p1")]
    with pytest.raises(HTTPException, match="Nobody has 2 wins"):
        result_columns(SERIES, ScoreReport(games=games))


def test_no_games_after_series_is_won():
    games = [GameResult(home_score=2, away_score=0, winner_id="p1"),
             GameResult(home_score=2, away_score=0, winner_id="p1"),
             GameResult(home_score=0, away_score=2, winner_id="p2")]
    with pytest.raises(HTTPException, match="already won"):
        result_columns(SERIES, ScoreReport(games=games))


def test_series_needs_game_list():
    with pytest.raises(HTTPException, match="series"):
        result_columns(SERIES, ScoreReport(home_score=2, away_score=0, winner_id="p1"))


def test_partial_series_is_open_with_no_winner():
    games = [GameResult(home_score=3, away_score=0, winner_id="p1")]
    cols = result_columns(SERIES, ScoreReport(games=games), partial=True)
    assert cols["winner_id"] is None
    assert (cols["home_wins"], cols["away_wins"]) == (1, 0)


def test_partial_series_that_is_clinched_has_a_winner():
    games = [GameResult(home_score=3, away_score=0, winner_id="p2"),
             GameResult(home_score=0, away_score=2, winner_id="p2")]
    cols = result_columns(SERIES, ScoreReport(games=games), partial=True)
    assert cols["winner_id"] == "p2"
