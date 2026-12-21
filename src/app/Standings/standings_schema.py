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
