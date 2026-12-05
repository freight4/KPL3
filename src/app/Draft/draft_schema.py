from pydantic import BaseModel

class DraftPickRequest(BaseModel):
    dex_number: int