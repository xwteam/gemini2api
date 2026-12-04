"""单账号池遇到拒答套话的同账号兜底重试（2026-12-04 真机场景）。

真机现象：agent 首轮带全套工具定义的超长 prompt 打新会话，Gemini 概率性回
"I'm having a hard time fulfilling your request. …"（Gemini 自己承认是
"a hiccup from how long and heavily structured the previous prompt was"）。
此前该文案不在识别列表 → 被当正文透传；被识别时又因单账号池无处换号而 502。
守卫三条：
1. 新套话必须被 failure_reply_kind 识别（否则整条链路都不成立）；
2. 单账号拒答 → 同账号立即重试一次，成功则客户端无感；
3. 重试一次仍拒 → 最终抛出拒答错误，绝不无限重试。
"""
import asyncio

import pytest

from app.config import settings
from app.core.account_pool import Account, AccountPool, AccountStatus
from app.core.gemini_client import (
    FAILURE_REPLY,
    GeminiFailureReply,
    failure_reply_kind,
)

_HARD_TIME_REPLY = ("I'm having a hard time fulfilling your request. "
                    "Can I help you with something else instead?")


@pytest.fixture(autouse=True)
def _enable_reply_retry(monkeypatch):
    """开关默认关（上游语义：不在同账号快速重试）；这些测试打开它验证重试行为。"""
    monkeypatch.setattr(settings, "reply_retry_single_account", True)


class _ScriptedClient:
    """按脚本逐次返回/抛错的 GeminiWebClient 最小替身。"""

    def __init__(self, script: list):
        self._healthy = True
        self._heal_lock = asyncio.Lock()
        self._script = list(script)
        self.calls = 0

    @property
    def is_healthy(self) -> bool:
        return True

    async def reload_cookies(self, psid=None, psidts=None) -> dict:
        return {"success": True}

    async def check_account(self) -> dict:
        return {"valid": True}

    async def generate(self, prompt, model, conversation_id="", attachments=None,
                       gem_id=None, extended_thinking=False) -> dict:
        self.calls += 1
        step = self._script.pop(0) if self._script else {"text": "ok"}
        if isinstance(step, Exception):
            raise step
        return step


def _single_account_pool(client) -> AccountPool:
    pool = AccountPool()
    pool._accounts = [Account(id="account-0", psid="psid", psidts="", label="l",
                              status=AccountStatus.ACTIVE, client=client)]
    pool._max_concurrent = 8
    pool._acquire_timeout = 0
    return pool


def test_new_canned_replies_are_recognized():
    """真机新文案必须命中 FAILURE_REPLY：识别是整条「拒答→重试」链路的前提。"""
    assert failure_reply_kind(_HARD_TIME_REPLY, None, "ctx") == FAILURE_REPLY
    assert failure_reply_kind("Sorry, something went wrong. Please try your request again.",
                              None, "ctx") == FAILURE_REPLY


def test_single_account_replies_once_then_recovers():
    """单账号第一次拒答、重试成功：客户端无感拿到正常回答。"""
    client = _ScriptedClient([GeminiFailureReply(_HARD_TIME_REPLY), {"text": "好的，这是回答"}])
    pool = _single_account_pool(client)

    async def _run():
        return await pool.generate("记住暗号:红隼号999", "test-reply-retry-model")

    result = asyncio.get_event_loop().run_until_complete(_run())
    assert client.calls == 2
    assert result["text"] == "好的，这是回答"


def test_single_account_reply_twice_gives_up_cleanly():
    """重试一次仍拒：抛出拒答错误（不无限循环），总共恰好两次调用。"""
    client = _ScriptedClient([GeminiFailureReply(_HARD_TIME_REPLY), GeminiFailureReply(_HARD_TIME_REPLY)])
    pool = _single_account_pool(client)

    async def _run():
        return await pool.generate("测试", "test-reply-retry-model")

    loop = asyncio.get_event_loop()
    try:
        loop.run_until_complete(_run())
        raise AssertionError("应当抛出拒答错误")
    except GeminiFailureReply:
        pass
    assert client.calls == 2


def test_two_accounts_both_refuse_then_same_account_retry_recovers():
    """双账号都拒答的组合路径（acquire 轮询起点不定，两侧脚本对称）：
    第一个拒 → 换号 → 第二个也拒 → 换号穷尽 → 同账号重试一次成功。共 3 次调用。"""
    a = _ScriptedClient([GeminiFailureReply(_HARD_TIME_REPLY), {"text": "A 的回答"}])
    b = _ScriptedClient([GeminiFailureReply(_HARD_TIME_REPLY), {"text": "B 的回答"}])
    pool = AccountPool()
    pool._accounts = [
        Account(id="account-0", psid="p0", psidts="", label="l0",
                status=AccountStatus.ACTIVE, client=a),
        Account(id="account-1", psid="p1", psidts="", label="l1",
                status=AccountStatus.ACTIVE, client=b),
    ]
    pool._max_concurrent = 8
    pool._acquire_timeout = 0

    async def _run():
        return await pool.generate("测试", "test-reply-retry-model")

    result = asyncio.get_event_loop().run_until_complete(_run())
    assert a.calls + b.calls == 3   # 两账号各拒一次 + 同账号重试一次成功
    assert result["text"] in ("A 的回答", "B 的回答")
