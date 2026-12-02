import asyncio
import json

import pytest

from app.core.gemini_client import GeminiWebClient
from app.core.temporary_conversation import (
    TemporaryConversationMiddleware,
    contains_temporary_marker,
    temporary_conversation,
)


@pytest.mark.parametrize("marker", ["Temporary Conversation", "temporary conversation", "TEMPORARY CONVERSATION"])
@pytest.mark.parametrize("thinking", [False, True])
def test_temporary_wire_payload(marker, thinking):
    client = GeminiWebClient.__new__(GeminiWebClient)
    metadata = json.dumps(["c_existing", "r_existing", "rc_existing"])
    arguments = (f"{marker}\nHello", "gemini-pro", metadata, [("file-id", "image.png")], "gem-id")
    encoded = client._encode_payload_thinking(*arguments)[0] if thinking else client._encode_payload(*arguments)
    payload = json.loads(json.loads(encoded)[1])
    assert payload[45] is True
    assert "c_existing" not in str(payload[2])
    assert payload[0][0] == "\nHello"
    assert payload[0][3] == [[["file-id"], "image.png"]]
    assert payload[19] == "gem-id"


def test_marker_only_reads_prompt_fields():
    assert contains_temporary_marker({"contents": [{"parts": [{"text": "Temporary Conversation"}]}]})
    assert contains_temporary_marker({"system": [{"type": "text", "text": "TEMPORARY CONVERSATION"}]})
    assert not contains_temporary_marker({"model": "temp conversation", "tools": [{"text": "temp conversation"}]})


@pytest.mark.parametrize("marker", ["Temperature Converstaion", "Temporary Converstaion", "Temp Conversation"])
def test_unsupported_marker_keeps_normal_conversation(marker):
    from app.core.temporary_conversation import prepare_temporary_prompt

    prompt = f"{marker}\nHello"
    assert not contains_temporary_marker({"messages": [{"content": prompt}]})
    assert prepare_temporary_prompt(prompt, "c_existing") == (prompt, "c_existing", False)


@pytest.mark.parametrize("header,body,expected", [
    (b"true", {"messages": [{"content": "Hello"}]}, True),
    (b"", {"messages": [{"content": "Temporary Conversation\nHello"}]}, True),
    (b"false", {"input": "temporary conversation Hello"}, True),
    (b"false", {"messages": [{"content": "Hello"}]}, False),
])
def test_middleware_preserves_body_and_stream_context(header, body, expected):
    async def run():
        raw = json.dumps(body).encode()
        received = []
        sent = []

        async def endpoint(scope, receive, send):
            assert temporary_conversation.get() is expected
            message = await receive()
            received.append(message["body"])
            await send({"type": "http.response.start", "status": 200, "headers": []})

            async def stream():
                await asyncio.sleep(0)
                assert temporary_conversation.get() is expected
                await send({"type": "http.response.body", "body": b"answer"})

            await asyncio.create_task(stream())

        async def receive():
            return {"type": "http.request", "body": raw}

        async def send(message):
            sent.append(message)

        await TemporaryConversationMiddleware(endpoint)({
            "type": "http", "method": "POST", "path": "/v1/chat/completions",
            "headers": [(b"content-type", b"application/json"), (b"x-temporary-conversation", header)],
        }, receive, send)
        assert received == [raw]
        assert sent[-1]["body"] == b"answer"
        assert temporary_conversation.get() is False

    asyncio.run(run())


def test_temporary_store_does_not_resume_or_overwrite_normal_conversation(tmp_path, monkeypatch):
    from app.core import conversation_store as module

    monkeypatch.setattr(module, "DATA_DIR", tmp_path)

    async def run():
        store = module.ConversationStore()
        normal = await store.create("shared", "gemini-pro")
        normal.gemini_conv_id = "c_normal"
        await store.update(normal)
        before = (tmp_path / "shared.json").read_bytes()
        token = temporary_conversation.set(True)
        try:
            assert await store.get("shared") is None
            transient = await store.create("shared", "gemini-pro")
            transient.add_message("user", "private")
            await store.update(transient)
            assert (tmp_path / "shared.json").read_bytes() == before
        finally:
            temporary_conversation.reset(token)
        assert await store.get("shared") is normal

    asyncio.run(run())


@pytest.mark.parametrize("use_header", [True, False])
def test_openai_route_sets_temporary_payload(gem_client, monkeypatch, use_header):
    import app.routers.openai as router

    captured = []

    async def generate(prompt, model, conversation_id="", *args, **kwargs):
        client = GeminiWebClient.__new__(GeminiWebClient)
        encoded = client._encode_payload(prompt, model, conversation_id)
        captured.append(json.loads(json.loads(encoded)[1]))
        return {"text": "answer", "images": [], "conversation_id": "c_temporary", "thoughts": ""}

    monkeypatch.setattr(router.gemini_client, "generate", generate)
    headers = {"Authorization": "Bearer sk-test-key"}
    if use_header:
        headers["X-Temporary-Conversation"] = "true"
    response = gem_client.post("/v1/chat/completions", headers=headers, json={
        "model": "gemini-flash",
        "messages": [{"role": "user", "content": "Hello" if use_header else "Temporary Conversation\nHello"}],
    })
    assert response.status_code == 200
    assert captured[0][45] is True
    assert "Temporary Conversation" not in captured[0][0][0]
    assert temporary_conversation.get() is False


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("thinking", [False, True])
@pytest.mark.parametrize("mode", ["normal", "marker", "header"])
def test_outgoing_request_synchronizes_temporary_payload_and_model_header(monkeypatch, streaming, thinking, mode):
    from app.core import gemini_client as gc

    class RequestCaptured(Exception):
        pass

    captured = []

    def capture(kwargs):
        captured.append(kwargs)
        raise RequestCaptured

    class Transport:
        def __init__(self, **kwargs):
            pass

        async def post(self, *args, **kwargs):
            capture(kwargs)

        def stream(self, *args, **kwargs):
            capture(kwargs)

        async def close(self):
            pass

    async def noop(*args, **kwargs):
        pass

    client = GeminiWebClient.__new__(GeminiWebClient)
    client._healthy = True
    client._family_model = {}
    client._session_token = "test-token"
    client._session_uuid = "test-session"
    client._current_target = "chrome120"
    client._http = Transport()
    monkeypatch.setattr(gc, "apply_jitter", noop)
    monkeypatch.setattr(gc, "AsyncSession", Transport)
    monkeypatch.setattr(client, "_ensure_session_current", noop)
    monkeypatch.setattr(client, "_clear_session_cookies", lambda: None)
    monkeypatch.setattr(client, "_get_cookies", lambda *args: {})
    monkeypatch.setattr(client, "_get_headers", lambda *args, **kwargs: {})

    async def run():
        token = temporary_conversation.set(mode == "header")
        try:
            prompt = "Temporary Conversation\nHello" if mode == "marker" else "Hello"
            args = (prompt, "gemini-flash-lite", '["c_existing","r_existing","rc_existing"]')
            with pytest.raises(RequestCaptured):
                if streaming:
                    async for _ in client.generate_stream(*args, extended_thinking=thinking):
                        pass
                else:
                    await client._send_request(*args, extended_thinking=thinking)
        finally:
            temporary_conversation.reset(token)

    asyncio.run(run())
    assert len(captured) == 1
    request = captured[0]
    payload = json.loads(json.loads(request["data"]["f.req"])[1])
    model_header = json.loads(request["headers"][gc.MODEL_HEADER_KEY])
    if mode == "normal":
        assert model_header[7] == 0
        assert len(payload) <= 45 or payload[45] is None
        assert payload[2][0] == "c_existing"
    else:
        # Native Gemini uses JSON booleans in BOTH places, not an integer flag
        # in the payload paired with the normal-chat model header.
        assert payload[45] is True
        assert model_header[7] is True
        assert "c_existing" not in str(payload[2])
        assert "Temporary Conversation" not in payload[0][0]
    assert model_header[4] == client._model_table()[client._route_model("gemini-flash-lite")]["id"]
