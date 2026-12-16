"""The answer as an AI SDK UI message stream (server-sent events), the format the site's
chat panel (useChat with DefaultChatTransport) reads.

Retries go to the backup model: when the free tier says one model is overloaded, asking it
again usually fails too. A failure before any text arrives is retried up to twice; one
partway through is retried once, as a new text part. The panel shows only the last text
part of an answer, so the retried answer replaces the cut-off one.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

from .model import TextStreamer, is_retryable

log = logging.getLogger(__name__)

ERROR_TEXT = "Sorry, something went wrong. Please try again."
HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
    "x-vercel-ai-ui-message-stream": "v1",
}


def sse(event: dict | str) -> str:
    data = event if isinstance(event, str) else json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return f"data: {data}\n\n"


async def answer_stream(
    stream_text: TextStreamer,
    primary: str,
    backup: str,
    on_finish: Callable[[str, str], Awaitable[None]] | None = None,
    max_retries: int = 2,
    stream_retries: int = 1,
) -> AsyncIterator[str]:
    message_id = f"msg-{uuid.uuid4().hex}"
    yield sse({"type": "start", "messageId": message_id})
    yield sse({"type": "start-step"})

    models = [primary] + [backup] * max_retries
    retries_left_midway = stream_retries
    part = 0
    answer: str | None = None
    attempt = 0

    while attempt < len(models):
        model = models[attempt]
        text_id = f"text-{part}"
        started = False
        chunks: list[str] = []
        try:
            async for delta in stream_text(model):
                if not started:
                    yield sse({"type": "text-start", "id": text_id})
                    started = True
                chunks.append(delta)
                yield sse({"type": "text-delta", "id": text_id, "delta": delta})
            if not started:  # an empty answer: show a polite fallback instead of nothing
                yield sse({"type": "text-start", "id": text_id})
                chunks.append(ERROR_TEXT)
                yield sse({"type": "text-delta", "id": text_id, "delta": ERROR_TEXT})
            yield sse({"type": "text-end", "id": text_id})
            answer = "".join(chunks)
            break
        except Exception as error:  # noqa: BLE001 - every model error ends in a retry or a generic message
            log.warning("[chat] %s failed (attempt %d): %r", model, attempt + 1, error)
            if started:
                yield sse({"type": "text-end", "id": text_id})
                part += 1
                if retries_left_midway <= 0 or not is_retryable(error):
                    break
                retries_left_midway -= 1
                # A retry partway through gets the backup model, whatever attempt this was
                models = models[: attempt + 1] + [backup]
            elif not is_retryable(error):
                break
            attempt += 1

    if answer is None:
        yield sse({"type": "error", "errorText": ERROR_TEXT})
        yield sse("[DONE]")
        return

    yield sse({"type": "finish-step"})
    yield sse({"type": "finish"})
    yield sse("[DONE]")
    if on_finish:
        try:
            await on_finish(message_id, answer)
        except Exception:
            log.exception("[chat] saving the conversation failed")
