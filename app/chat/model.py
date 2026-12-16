"""Gemini, streamed as text deltas."""

from collections.abc import AsyncIterator, Callable, Sequence

import httpx
from google import genai
from google.genai import errors, types

from .limits import MAX_OUTPUT_TOKENS
from .schema import AssistantMessage, UserMessage

# Streams the answer of one model as text deltas
TextStreamer = Callable[[str], AsyncIterator[str]]

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def is_retryable(error: BaseException) -> bool:
    """Overloaded, rate limited or a dropped connection: worth asking again."""
    if isinstance(error, errors.APIError):
        return error.code in RETRYABLE_STATUS
    return isinstance(error, httpx.TransportError | TimeoutError)


def to_contents(messages: Sequence[UserMessage | AssistantMessage]) -> list[types.Content]:
    return [
        types.Content(
            role="user" if m.role == "user" else "model",
            parts=[types.Part.from_text(text=p.text) for p in m.parts],
        )
        for m in messages
    ]


def gemini_streamer(
    api_key: str, instructions: str, messages: Sequence[UserMessage | AssistantMessage]
) -> TextStreamer:
    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=instructions,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        # Short factual answers need little reasoning; keeps replies fast and within quota
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
    )
    contents = to_contents(messages)

    async def stream(model: str) -> AsyncIterator[str]:
        response = await client.aio.models.generate_content_stream(
            model=model, contents=contents, config=config
        )
        async for chunk in response:
            if chunk.text:
                yield chunk.text

    return stream
