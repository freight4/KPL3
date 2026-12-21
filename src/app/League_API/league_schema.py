from typing import Annotated, Literal

from pydantic import BaseModel, Field


class SettingsUpdate(BaseModel):
    games_per_team: int | None = Field(default=None, ge=1, le=30)
    games_per_week: int | None = Field(default=None, ge=1, le=30)
    playoff_teams: int | None = Field(default=None, ge=2, le=32)
    playoff_best_of: int | None = Field(default=None, ge=1, le=9)
    playoff_seeding_mode: Literal["locked", "select"] | None = None
    tiebreakers: list[str] | None = None
    locked: bool | None = None


class ScheduleGenerateRequest(BaseModel):
    season: str
    games_per_team: int = Field(ge=1, le=30)
    games_per_week: int = Field(ge=1, le=30)
    team_ids: list[str] | None = None      # default: every coach in the season with a team name
    force: bool = False                     # replace a schedule that already has scores


class GameResult(BaseModel):
    home_score: int = Field(ge=0, le=6)
    away_score: int = Field(ge=0, le=6)
    winner_id: str


class ScoreReport(BaseModel):
    """A single game (regular season): home_score, away_score, winner_id.
    A playoff series: games, one entry per game played, in order."""
    home_score: int | None = Field(default=None, ge=0, le=6)
    away_score: int | None = Field(default=None, ge=0, le=6)
    winner_id: str | None = None
    games: list[GameResult] | None = None


class GameReport(GameResult):
    """One game of a playoff series. game_number must be the next game (games are reported in order)."""
    game_number: int = Field(ge=1, le=9)


class AdminScoreUpdate(ScoreReport):
    clear: bool = False                     # reset the match to unplayed
    resolve_note: str | None = None


class DisputeRequest(BaseModel):
    proposed_home_score: int | None = Field(default=None, ge=0, le=6)
    proposed_away_score: int | None = Field(default=None, ge=0, le=6)
    proposed_winner_id: str | None = None
    proposed_games: list[GameResult] | None = None
    note: str = Field(min_length=1, max_length=1000)


class DrawRequest(BaseModel):
    discord_ids: list[str]


class PlayoffGenerateRequest(BaseModel):
    season: str
    players: int = Field(ge=2, le=32)
    # One number for every round, or one per round, first round first (e.g. [1, 3, 3])
    best_of: Annotated[int, Field(ge=1, le=9)] | list[Annotated[int, Field(ge=1, le=9)]]
    seeding_mode: Literal["locked", "select"] = "locked"


class PlayoffPickRequest(BaseModel):
    opponent_seed: int = Field(ge=1)


class ReminderRequest(BaseModel):
    season: str | None = None               # default: active season
    through_week: int | None = None         # default: current week
    dry_run: bool = False                   # preview the messages without sending
    force: bool = False                     # send even if the same reminder was already sent
