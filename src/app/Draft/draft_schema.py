from pydantic import BaseModel, Field


class DraftPickRequest(BaseModel):
    pokemon_id: str      # dex number + forme, e.g. "6_Mega-X" (see Pokemon table in scripts/db/schema.sql)
    draft_season: str    # e.g. "s4"
    team_id: int | None = None   # Team_Info.unique_id; admins only, and only the team on the clock


class DraftOrderRequest(BaseModel):
    season: str
    team_ids: list[int] = Field(min_length=2)  # Team_Info.unique_id values in round-1 order


class DraftUndoRequest(BaseModel):
    season: str


class DraftStartRequest(BaseModel):
    season: str


class DraftResetRequest(BaseModel):
    season: str
    confirm: str     # must be the season name, typed by the admin
