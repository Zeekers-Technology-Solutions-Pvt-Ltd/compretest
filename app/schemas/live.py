from typing import Optional

from pydantic import BaseModel


class LiveChannelCreate(BaseModel):
    name: str
    quiz_id: int
    password: Optional[str] = None
    time_per_question: int = 20
    scoring_mode: Optional[str] = None
    show_leaderboard: Optional[bool] = None


class LiveChannelOut(BaseModel):
    code: str
    name: str
    locked: bool
    quiz_id: int
    quiz_title: str
    link_token: str
    scoring_mode: str = "fixed"
    show_leaderboard: bool = True


class LiveChannelSummary(BaseModel):
    code: str
    name: str
    locked: bool
    quiz_id: int
    quiz_title: str
    participant_count: int
    state: str
    admin_user_id: int
    # Only populated for the requesting admin's OWN channels (see
    # list_channels in app/routers/live.py) -- it embeds the channel's
    # password, so it must never be generated for a channel some other
    # admin owns. None for anyone else's channel in the same list.
    link_token: Optional[str] = None
