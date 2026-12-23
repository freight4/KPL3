from datetime import date, datetime

from pydantic import BaseModel, Field


class TierLimit(BaseModel):
    tiers: list[str] = Field(min_length=1)   # e.g. ["OU", "UUBL"]
    max: int = Field(ge=0, le=20)


class FaSettingsUpdate(BaseModel):
    """Only the fields sent are changed; send null to clear a nullable one (e.g. roster_points = no cap)."""
    season: str
    max_roster_size: int | None = Field(default=None, ge=1, le=20)
    roster_points: int | None = Field(default=None, ge=0, le=1000)
    cost_field: str | None = None
    tier_limits: list[TierLimit] | None = None
    captain_type: str | None = None
    min_captains: int | None = Field(default=None, ge=0, le=20)
    # Planned draft times, shown to coaches; send them with a time zone offset. The official start and end
    # (draft_started_at, draft_ended_at) are set by Start draft and the last pick, not here.
    draft_scheduled_start: datetime | None = None
    draft_scheduled_end: datetime | None = None
    fa_grace_days: int | None = Field(default=None, ge=0, le=30)
    max_roster_edits: int | None = Field(default=None, ge=0, le=100)
    roster_lock_date: date | None = None


class SwapPair(BaseModel):
    drop_id: str    # pokemon_id leaving the roster
    add_id: str     # pokemon_id joining it (must be unowned)


class SwapRequest(BaseModel):
    season: str
    swaps: list[SwapPair] = Field(min_length=1, max_length=20)
    team_id: int | None = None   # Team_Info.unique_id; admins may act for any team


class TradeProposal(BaseModel):
    season: str
    recipient_team_id: int
    proposer_gives: list[str] = Field(min_length=1, max_length=20)
    recipient_gives: list[str] = Field(min_length=1, max_length=20)
    team_id: int | None = None   # proposing team; admins may act for any team
