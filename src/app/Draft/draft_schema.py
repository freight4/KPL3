from pydantic import BaseModel

class DraftPickRequest(BaseModel):
    pokemon_id: str      # dex number + forme, e.g. "6_Mega-X" (see Pokemon table in scripts/db/schema.sql)
    draft_season: str    # e.g. "s4"
