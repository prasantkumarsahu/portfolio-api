import json
from datetime import date

import httpx
import pytest
from google.genai import errors

from app.chat import instructions as instructions_module
from app.chat.instructions import build_instructions, load_profile
from app.chat.schema import ChatRequest, recent_messages
from app.chat.stream import ERROR_TEXT, answer_stream
from app.main import app
from app.routers.chat import get_streamer_factory

from .conftest import SITE, bearer, make_token


def overloaded():
    return errors.ServerError(503, {"error": {"message": "The model is overloaded."}})


def events(chunks: list[str]) -> list:
    out = []
    for chunk in chunks:
        data = chunk.removeprefix("data: ").strip()
        out.append(data if data == "[DONE]" else json.loads(data))
    return out


def scripted(plan: dict[str, list]):
    """A streamer whose answers per model come from `plan`: a list of deltas, or an
    exception raised before or partway through them."""
    calls: list[str] = []

    def stream(model: str):
        calls.append(model)
        steps = plan[model].pop(0)

        async def gen():
            for step in steps:
                if isinstance(step, Exception):
                    raise step
                yield step

        return gen()

    return stream, calls


async def collect(stream_text, **kwargs):
    return events([c async for c in answer_stream(stream_text, "main", "backup", **kwargs)])


def texts(evts):
    parts: dict[str, str] = {}
    for e in evts:
        if isinstance(e, dict) and e["type"] == "text-delta":
            parts[e["id"]] = parts.get(e["id"], "") + e["delta"]
    return parts


async def test_stream_has_the_ui_message_shape():
    stream, _ = scripted({"main": [["Hello", " there"]]})
    evts = await collect(stream)
    assert [e if e == "[DONE]" else e["type"] for e in evts] == [
        "start",
        "start-step",
        "text-start",
        "text-delta",
        "text-delta",
        "text-end",
        "finish-step",
        "finish",
        "[DONE]",
    ]
    assert texts(evts) == {"text-0": "Hello there"}


async def test_overload_before_the_answer_retries_on_the_backup_model():
    stream, calls = scripted({"main": [[overloaded()]], "backup": [["Hi"]]})
    evts = await collect(stream)
    assert calls == ["main", "backup"]
    assert texts(evts) == {"text-0": "Hi"}


async def test_failure_partway_restarts_as_a_new_part():
    stream, calls = scripted({"main": [["Half an ", overloaded()]], "backup": [["Whole answer"]]})
    saved = []

    async def on_finish(message_id, answer):
        saved.append(answer)

    evts = await collect(stream, on_finish=on_finish)
    assert calls == ["main", "backup"]
    assert texts(evts) == {"text-0": "Half an ", "text-1": "Whole answer"}
    assert evts[-1] == "[DONE]" and evts[-2]["type"] == "finish"
    assert saved == ["Whole answer"]


async def test_gives_up_with_a_generic_message():
    stream, calls = scripted({"main": [[overloaded()]], "backup": [[overloaded()], [overloaded()]]})
    evts = await collect(stream)
    assert calls == ["main", "backup", "backup"]
    assert {"type": "error", "errorText": ERROR_TEXT} in evts


async def test_non_retryable_errors_stop_at_once():
    stream, calls = scripted({"main": [[errors.ClientError(400, {"error": {"message": "bad"}})]]})
    evts = await collect(stream)
    assert calls == ["main"]
    assert evts[-2]["type"] == "error"


def message(role, text, i=0):
    return {"id": f"{role}-{i}", "role": role, "parts": [{"type": "text", "text": text}]}


def test_assistant_parts_are_trimmed_to_text():
    body = ChatRequest.model_validate(
        {
            "messages": [
                message("user", "Hi"),
                {
                    "id": "a",
                    "role": "assistant",
                    "parts": [{"type": "step-start"}, {"type": "text", "text": "Hello"}],
                },
                message("user", "More?", 2),
            ]
        }
    )
    assert [p.text for p in body.messages[1].parts] == ["Hello"]


def test_recent_messages_start_on_a_visitor_message():
    body = ChatRequest.model_validate(
        {"messages": [message("user" if i % 2 == 0 else "assistant", f"m{i}", i) for i in range(15)]}
    )
    recent = recent_messages(body.messages, limit=4)
    assert recent[0].role == "user" and len(recent) == 3


def test_instructions_embed_the_profile_and_date():
    text = build_instructions("# Prasant\nJava engineer", today=date(2026, 12, 16))
    assert "16 December 2026" in text
    assert "<profile>\n# Prasant\nJava engineer\n</profile>" in text


async def test_profile_is_cached_and_survives_a_failed_refresh(monkeypatch):
    instructions_module._cache.clear()
    hits = []

    def handler(request):
        hits.append(1)
        return httpx.Response(200, text="# Profile") if len(hits) == 1 else httpx.Response(500)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await load_profile("https://site.test/p.md", client) == "# Profile"
    assert (
        await load_profile(
            "https://site.test/p.md", httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        == "# Profile"
    )
    assert len(hits) == 1  # cached
    monkeypatch.setattr(instructions_module, "PROFILE_TTL_SECONDS", -1)
    assert (
        await load_profile(
            "https://site.test/p.md", httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        == "# Profile"
    )


@pytest.fixture
def fake_gemini(monkeypatch):
    seen = {}

    def factory(api_key, instructions, messages):
        seen["messages"] = messages

        async def stream(model):
            yield "Prasant works at IBM."

        return stream

    async def profile(url):
        return "# Prasant"

    monkeypatch.setattr("app.routers.chat.load_profile", profile)
    app.dependency_overrides[get_streamer_factory] = lambda: factory
    return seen


def test_chat_endpoint_streams_and_saves_history_for_signed_in_visitors(client, fake_gemini):
    token = make_token()
    body = {"id": "chat-1", "messages": [message("user", "Where does Prasant work?")]}
    response = client.post("/chat", json=body, headers=bearer(token))
    assert response.status_code == 200
    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    assert "Prasant works at IBM." in response.text

    history = client.get("/chat/history", headers=bearer(token)).json()
    assert history["id"] == "chat-1"
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    assert history["messages"][1]["parts"][0]["text"] == "Prasant works at IBM."

    # Another visitor sees nothing, and can't overwrite this chat
    other = make_token()
    assert client.get("/chat/history", headers=bearer(other)).json() == {"id": None, "messages": []}
    client.post("/chat", json=body, headers=bearer(other))
    assert client.get("/chat/history", headers=bearer(token)).json()["id"] == "chat-1"

    assert client.delete("/chat/history", headers=bearer(token)).status_code == 204
    assert client.get("/chat/history", headers=bearer(token)).json()["messages"] == []


def test_chat_works_signed_out_without_saving(client, fake_gemini):
    response = client.post(
        "/chat", json={"id": "x", "messages": [message("user", "Hi")]}, headers={"Origin": SITE}
    )
    assert response.status_code == 200 and "IBM" in response.text


def test_chat_validation_and_limits(client, fake_gemini):
    headers = {"Origin": SITE}
    too_long = client.post("/chat", json={"messages": [message("user", "x" * 501)]}, headers=headers)
    assert too_long.status_code == 400 and "500 characters" in too_long.json()["detail"]
    ends_with_assistant = {"messages": [message("user", "Hi"), message("assistant", "Hello", 1)]}
    assert client.post("/chat", json=ends_with_assistant, headers=headers).status_code == 400
    assert client.post("/chat", content="not json", headers=headers).status_code == 400
    other_site = client.post(
        "/chat", json={"messages": [message("user", "Hi")]}, headers={"Origin": "https://evil.example"}
    )
    assert other_site.status_code == 403

    codes = [
        client.post("/chat", json={"messages": [message("user", "Hi")]}, headers=headers).status_code
        for _ in range(9)
    ]
    assert 429 in codes
