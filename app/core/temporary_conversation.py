import json
import re
from contextvars import ContextVar


temporary_conversation: ContextVar[bool] = ContextVar("temporary_conversation", default=False)
TEMPORARY_MARKER = re.compile(r"\btemporary\s+conversation\b", re.IGNORECASE)


def contains_temporary_marker(value) -> bool:
    if isinstance(value, str):
        return bool(TEMPORARY_MARKER.search(value))
    if isinstance(value, list):
        return any(contains_temporary_marker(item) for item in value)
    if isinstance(value, dict):
        return any(
            contains_temporary_marker(value[key])
            for key in ("messages", "content", "text", "prompt", "input", "instructions",
                        "system", "systemInstruction", "contents", "parts")
            if key in value
        )
    return False


def prepare_temporary_prompt(prompt: str, conversation_id: str) -> tuple[str, str, bool]:
    enabled = temporary_conversation.get() or bool(TEMPORARY_MARKER.search(prompt))
    if enabled:
        return TEMPORARY_MARKER.sub("", prompt), "", True
    return prompt, conversation_id, False


class TemporaryConversationMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or not scope["path"].startswith(
            ("/v1/", "/v1beta/", "/openai/", "/claude/", "/gemini/")
        ):
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        enabled = headers.get(b"x-temporary-conversation", b"").strip().lower() in (b"true", b"1", b"yes")
        buffered = []
        if headers.get(b"content-type", b"").startswith(b"application/json"):
            body = bytearray()
            while True:
                message = await receive()
                buffered.append(message)
                if message["type"] != "http.request":
                    break
                body.extend(message.get("body", b""))
                if not message.get("more_body", False):
                    break
            try:
                enabled = enabled or contains_temporary_marker(json.loads(body))
            except (ValueError, UnicodeDecodeError):
                pass

        async def replay():
            if buffered:
                return buffered.pop(0)
            return await receive()

        token = temporary_conversation.set(enabled)
        try:
            await self.app(scope, replay, send)
        finally:
            temporary_conversation.reset(token)
