"""Request body sent by the AI SDK's DefaultChatTransport on the site.

Only plain text parts are accepted from visitors. The assistant's own earlier answers come
back as sent (text parts plus step markers the SDK adds) and are trimmed to text.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from .limits import CONTEXT_MESSAGES, MAX_MESSAGE_CHARS, MAX_MESSAGES


class TextPart(BaseModel):
    type: Literal["text"]
    text: str


class UserTextPart(TextPart):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)]


class UserMessage(BaseModel):
    id: str = Field(max_length=100)
    role: Literal["user"]
    parts: list[UserTextPart] = Field(min_length=1, max_length=4)


class AssistantMessage(BaseModel):
    id: str = Field(max_length=100)
    role: Literal["assistant"]
    parts: list[TextPart] = Field(max_length=50)

    @field_validator("parts", mode="before")
    @classmethod
    def keep_text(cls, parts: Any) -> Any:
        if not isinstance(parts, list) or len(parts) > 50:
            return parts
        return [
            p
            for p in parts
            if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
        ]


Message = Annotated[UserMessage | AssistantMessage, Field(discriminator="role")]


class ChatRequest(BaseModel):
    # The chat id; used to save the conversation for signed-in visitors
    id: str | None = Field(default=None, max_length=100)
    messages: list[Message] = Field(min_length=1, max_length=MAX_MESSAGES)

    @model_validator(mode="after")
    def ends_with_visitor(self) -> "ChatRequest":
        if self.messages[-1].role != "user":
            raise ValueError("The last message must come from the visitor.")
        return self


def recent_messages(messages: list[UserMessage | AssistantMessage], limit: int = CONTEXT_MESSAGES):
    """The most recent messages, starting on a visitor message, for the model's context."""
    recent = messages[-limit:]
    first_user = next((i for i, m in enumerate(recent) if m.role == "user"), None)
    if first_user is None:
        return []
    return [m for m in recent[first_user:] if m.parts]
