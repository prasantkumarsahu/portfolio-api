from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, OptionalUser
from ..chat.instructions import build_instructions, load_profile
from ..chat.limits import MAX_MESSAGE_CHARS
from ..chat.model import gemini_streamer
from ..chat.schema import ChatRequest, recent_messages
from ..chat.stream import HEADERS, answer_stream
from ..config import Settings, get_settings
from ..db import get_session, get_sessionmaker
from ..models import ChatConversation
from ..rate_limit import RateLimiter, Rule, client_key
from ..security import SameSiteOnly

router = APIRouter(tags=["chat"])

limiter = RateLimiter([Rule(8, 60), Rule(60, 24 * 3600)])  # bursts, and a day


def get_streamer_factory():
    """Overridden in tests to avoid calling Gemini."""
    return gemini_streamer


@router.post("/chat", dependencies=[SameSiteOnly])
async def chat(
    request: Request,
    user: OptionalUser,
    settings: Annotated[Settings, Depends(get_settings)],
    make_streamer: Annotated[object, Depends(get_streamer_factory)],
):
    if not settings.google_generative_ai_api_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The chat isn't set up yet. Please use the contact page."
        )

    limiter.enforce(
        str(user.id) if user else client_key(request),
        "You're sending messages quickly. Please wait a moment and try again.",
    )

    try:
        body = ChatRequest.model_validate(await request.json())
    except ValidationError as error:
        too_long = any(e["type"] == "string_too_long" for e in error.errors())
        detail = (
            f"Please keep messages under {MAX_MESSAGE_CHARS} characters." if too_long else "Invalid request."
        )
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail) from None
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid request.") from None

    profile = await load_profile(settings.profile_url)
    if not profile:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The chat is unavailable right now. Please try again later."
        )

    streamer = make_streamer(
        settings.google_generative_ai_api_key, build_instructions(profile), recent_messages(body.messages)
    )

    on_finish = None
    if user and body.id:
        conversation_id, user_id = body.id, user.id
        sent = [m.model_dump() for m in body.messages]

        async def on_finish(message_id: str, answer: str) -> None:
            reply = {"id": message_id, "role": "assistant", "parts": [{"type": "text", "text": answer}]}
            with get_sessionmaker()() as session:
                row = session.get(ChatConversation, conversation_id)
                if row is None:
                    session.add(
                        ChatConversation(id=conversation_id, user_id=user_id, messages=[*sent, reply])
                    )
                elif row.user_id == user_id:
                    row.messages = [*sent, reply]
                session.commit()

    return StreamingResponse(
        answer_stream(streamer, settings.gemini_model, settings.gemini_backup_model, on_finish),
        media_type="text/event-stream",
        headers=HEADERS,
    )


@router.get("/chat/history")
def chat_history(user: CurrentUser, session: Annotated[Session, Depends(get_session)]):
    """The signed-in visitor's latest conversation, to restore the chat panel."""
    row = session.scalars(
        select(ChatConversation)
        .where(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.updated_at.desc())
        .limit(1)
    ).first()
    return {"id": row.id, "messages": row.messages} if row else {"id": None, "messages": []}


@router.delete("/chat/history", status_code=status.HTTP_204_NO_CONTENT, dependencies=[SameSiteOnly])
def clear_chat_history(user: CurrentUser, session: Annotated[Session, Depends(get_session)]):
    session.execute(delete(ChatConversation).where(ChatConversation.user_id == user.id))
    session.commit()
