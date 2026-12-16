"""Tables. User ids are Supabase Auth user ids (auth.users.id); names and avatars are
copied from the sign-in token when a visitor writes something, so reads need no join."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Index, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now() -> datetime:
    return datetime.now(UTC)


JsonType = JSON().with_variant(JSONB(), "postgresql")


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    post_slug: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    author_name: Mapped[str] = mapped_column(String(100))
    author_avatar: Mapped[str | None] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Like(Base):
    __tablename__ = "likes"
    __table_args__ = (UniqueConstraint("post_slug", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    post_slug: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ContactMessage(Base):
    __tablename__ = "contact_messages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254))
    body: Mapped[str] = mapped_column(Text)
    # Set when the sender was signed in
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatConversation(Base):
    """A signed-in visitor's chat with the assistant, saved as the panel's own message list."""

    __tablename__ = "chat_conversations"

    # The chat id the panel generates
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    messages: Mapped[list[dict]] = mapped_column(JsonType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)

    __table_args__ = (Index("ix_chat_conversations_user_updated", "user_id", "updated_at"),)


__all__ = ["Base", "ChatConversation", "Comment", "ContactMessage", "Like"]


class Writer(Base):
    __tablename__ = "writers"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: "article-" + uuid.uuid4().hex)
    owner: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    author: Mapped[str]
    section: Mapped[str]
    draft: Mapped[dict] = mapped_column(JsonType)
    live: Mapped[dict | None] = mapped_column(JsonType)
    search_text: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(default="draft", index=True)
    version: Mapped[int] = mapped_column(default=1)
    published: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __mapper_args__ = {"version_id_col": version}


class Bookmark(Base):
    __tablename__ = "bookmarks"
    article: Mapped[str] = mapped_column(primary_key=True)
    reader: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ArticleView(Base):
    __tablename__ = "article_views"
    article: Mapped[str] = mapped_column(primary_key=True)
    visit: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Asset(Base):
    __tablename__ = "blog_assets"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    article: Mapped[str] = mapped_column(index=True)
    mime: Mapped[str]
    # Private fallback for installations without a Storage bucket. Never loaded in article queries.
    content: Mapped[bytes | None] = mapped_column(deferred=True)
