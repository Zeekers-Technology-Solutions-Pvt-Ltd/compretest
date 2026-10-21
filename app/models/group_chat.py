"""Group chat messages (app/routers/group_chat.py).

One row per message posted in a Group's chat. Chat itself is switched on per
group by Group.chat_enabled; messages are kept when it is switched off and
deleted with the group (or the author's account).
"""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, Text

from app.database import Base
from app.models.quiz import now_ist


class GroupMessage(Base):
    __tablename__ = "group_messages"

    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, default=now_ist, nullable=False)

    __table_args__ = (
        Index("ix_group_messages_group_id_id", "group_id", "id"),
    )
