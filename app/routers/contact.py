import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import AdminUser, OptionalUser
from ..db import get_session
from ..models import ContactMessage
from ..rate_limit import RateLimiter, Rule, client_key
from ..security import SameSiteOnly

router = APIRouter(tags=["contact"])
DB = Annotated[Session, Depends(get_session)]

limiter = RateLimiter([Rule(3, 60), Rule(10, 24 * 3600)])


class ContactIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: EmailStr
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=5000)]
    # Hidden field people never see; bots fill it in
    website: str = Field(default="", max_length=200)


class MessageOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    body: str
    signed_in: bool
    created_at: datetime
    read_at: datetime | None


@router.post("/contact", status_code=status.HTTP_202_ACCEPTED, dependencies=[SameSiteOnly])
def send_message(payload: ContactIn, request: Request, user: OptionalUser, session: DB):
    limiter.enforce(client_key(request), "You've sent a few messages already. Please try again later.")
    if payload.website:  # a bot: pretend it worked
        return {"ok": True}
    session.add(
        ContactMessage(
            name=payload.name,
            email=str(payload.email),
            body=payload.message,
            user_id=user.id if user else None,
        )
    )
    session.commit()
    return {"ok": True}


@router.get("/admin/messages")
def inbox(_: AdminUser, session: DB, limit: int = 100) -> list[MessageOut]:
    rows = session.scalars(
        select(ContactMessage).order_by(ContactMessage.created_at.desc()).limit(min(max(limit, 1), 500))
    ).all()
    return [
        MessageOut(
            id=r.id,
            name=r.name,
            email=r.email,
            body=r.body,
            signed_in=r.user_id is not None,
            created_at=r.created_at,
            read_at=r.read_at,
        )
        for r in rows
    ]


@router.post(
    "/admin/messages/{message_id}/read", status_code=status.HTTP_204_NO_CONTENT, dependencies=[SameSiteOnly]
)
def mark_read(message_id: uuid.UUID, _: AdminUser, session: DB):
    row = session.get(ContactMessage, message_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found.")
    row.read_at = row.read_at or datetime.now(UTC)
    session.commit()
