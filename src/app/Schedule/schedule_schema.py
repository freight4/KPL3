from pydantic import BaseModel, Field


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
