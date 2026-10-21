"""Group chat -- members of a group (and the group's managers) talk to each
other, but only while the group's owner / an org admin has turned chat on.

    GET    /group-chat/groups                                 my groups + whether chat is on + can I manage it
    PUT    /group-chat/groups/{id}/enabled                    turn chat on/off (owner / org admin / super admin)
    GET    /group-chat/groups/{id}/messages?after_id=&limit=  recent messages, or only newer ones (for polling)
    POST   /group-chat/groups/{id}/messages                   post a message
    DELETE /group-chat/groups/{id}/messages/{message_id}      delete a message (own, or any if you manage the group)

Who can read/post: a member of the group, or someone who manages it (the
owner, an org admin of the group's organization, a super admin). Anyone else
gets a 404, so group ids can't be probed. Switching chat off hides it and
blocks posting, but keeps the history.
"""
from datetime import timedelta
from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database import get_db
from app.models.group_chat import GroupMessage
from app.models.quiz import Group, GroupMember, now_ist
from app.models.user import User, UserRole

router = APIRouter(prefix="/group-chat", tags=["Group Chat"])

MAX_MESSAGE_LENGTH = 1000
MAX_PAGE = 100
DEFAULT_PAGE = 50
# Simple flood guard: at most this many messages per user per group in the window.
FLOOD_MAX_MESSAGES = 8
FLOOD_WINDOW_SECONDS = 30

STAFF_ROLES = (UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.MANAGER)


# ── schemas ────────────────────────────────────────────────

class GroupChatStatus(BaseModel):
    group_id: int
    chat_enabled: bool
    can_manage: bool


class ChatEnabledRequest(BaseModel):
    enabled: bool


class ChatMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)

    @field_validator("body")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Message can't be empty")
        return v


class ChatMessageOut(BaseModel):
    id: int
    user_id: int
    author_name: str
    author_is_staff: bool
    is_mine: bool
    body: str
    created_at: str


class ChatMessagesResponse(BaseModel):
    chat_enabled: bool
    can_manage: bool
    messages: List[ChatMessageOut]


# ── helpers ────────────────────────────────────────────────

def _can_manage(group: Group, user: User) -> bool:
    if user.role == UserRole.SUPER_ADMIN:
        return True
    if group.owner_id == user.id:
        return True
    return (
        user.role == UserRole.ADMIN
        and user.organization_id is not None
        and user.organization_id == group.organization_id
    )


async def _load_group(db: AsyncSession, group_id: int, user: User) -> Tuple[Group, bool]:
    """The group plus whether `user` manages it. 404 unless the user is a
    member or a manager (never reveals that a group exists)."""
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(404, "Group not found")
    can_manage = _can_manage(group, user)
    if not can_manage:
        is_member = (await db.execute(
            select(GroupMember.student_id).where(
                GroupMember.group_id == group_id, GroupMember.student_id == user.id
            )
        )).first() is not None
        if not is_member:
            raise HTTPException(404, "Group not found")
    return group, can_manage


def _require_chat_on(group: Group) -> None:
    if not group.chat_enabled:
        raise HTTPException(403, "Chat is turned off for this group")


def _out(m: GroupMessage, author: User, me: User) -> ChatMessageOut:
    return ChatMessageOut(
        id=m.id,
        user_id=m.user_id,
        author_name=author.name or author.username,
        author_is_staff=author.role in STAFF_ROLES,
        is_mine=m.user_id == me.id,
        body=m.body,
        created_at=m.created_at.isoformat(),
    )


# ── routes ─────────────────────────────────────────────────

@router.get("/groups", response_model=List[GroupChatStatus])
async def my_group_chat_status(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Chat status for every group the caller is in or manages."""
    member_ids = select(GroupMember.group_id).where(GroupMember.student_id == user.id)
    conditions = [Group.id.in_(member_ids), Group.owner_id == user.id]
    if user.role == UserRole.ADMIN and user.organization_id is not None:
        conditions.append(Group.organization_id == user.organization_id)
    if user.role == UserRole.SUPER_ADMIN:
        conditions.append(Group.id.isnot(None))

    groups = (await db.execute(select(Group).where(or_(*conditions)))).scalars().all()
    return [
        GroupChatStatus(group_id=g.id, chat_enabled=bool(g.chat_enabled), can_manage=_can_manage(g, user))
        for g in groups
    ]


@router.put("/groups/{group_id}/enabled", response_model=GroupChatStatus)
async def set_chat_enabled(
    group_id: int,
    data: ChatEnabledRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    group, can_manage = await _load_group(db, group_id, user)
    if not can_manage:
        raise HTTPException(403, "Only the group's owner or an organization admin can change this")
    group.chat_enabled = data.enabled
    group.updated_at = now_ist()
    await db.commit()
    return GroupChatStatus(group_id=group.id, chat_enabled=group.chat_enabled, can_manage=True)


@router.get("/groups/{group_id}/messages", response_model=ChatMessagesResponse)
async def list_messages(
    group_id: int,
    after_id: int = Query(default=0, ge=0, description="Only messages newer than this id (for polling)"),
    limit: int = Query(default=DEFAULT_PAGE, ge=1, le=MAX_PAGE),
    before_id: Optional[int] = Query(default=None, ge=1, description="Older messages than this id (load earlier)"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    group, can_manage = await _load_group(db, group_id, user)
    _require_chat_on(group)

    stmt = (
        select(GroupMessage, User)
        .join(User, User.id == GroupMessage.user_id)
        .where(GroupMessage.group_id == group_id)
    )
    if after_id:
        # Polling: everything new, oldest first.
        rows = (await db.execute(stmt.where(GroupMessage.id > after_id).order_by(GroupMessage.id).limit(limit))).all()
    else:
        # First load / "load earlier": the newest `limit` (older than before_id if given), shown oldest first.
        if before_id:
            stmt = stmt.where(GroupMessage.id < before_id)
        rows = list(reversed((await db.execute(stmt.order_by(GroupMessage.id.desc()).limit(limit))).all()))

    return ChatMessagesResponse(
        chat_enabled=True,
        can_manage=can_manage,
        messages=[_out(m, author, user) for m, author in rows],
    )


@router.post("/groups/{group_id}/messages", response_model=ChatMessageOut, status_code=201)
async def post_message(
    group_id: int,
    data: ChatMessageCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    group, _ = await _load_group(db, group_id, user)
    _require_chat_on(group)

    since = now_ist() - timedelta(seconds=FLOOD_WINDOW_SECONDS)
    recent = (await db.execute(
        select(func.count(GroupMessage.id)).where(
            and_(GroupMessage.group_id == group_id, GroupMessage.user_id == user.id, GroupMessage.created_at >= since)
        )
    )).scalar() or 0
    if recent >= FLOOD_MAX_MESSAGES:
        raise HTTPException(429, "You're sending messages too fast — wait a few seconds.")

    msg = GroupMessage(group_id=group_id, user_id=user.id, body=data.body)
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return _out(msg, user, user)


@router.delete("/groups/{group_id}/messages/{message_id}", status_code=204)
async def delete_message(
    group_id: int,
    message_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    group, can_manage = await _load_group(db, group_id, user)
    msg = (await db.execute(
        select(GroupMessage).where(GroupMessage.id == message_id, GroupMessage.group_id == group_id)
    )).scalar_one_or_none()
    if msg is None:
        raise HTTPException(404, "Message not found")
    if msg.user_id != user.id and not can_manage:
        raise HTTPException(403, "You can only delete your own messages")
    await db.execute(delete(GroupMessage).where(GroupMessage.id == message_id))
    await db.commit()
