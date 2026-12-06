"""网页会话清理循环的起停（issue #23 的三路审查第 3 / 6 条）。

钉死的红线：

1. **关着的时候一个任务都不建**：不开清理的部署与改动前逐字节一致（出厂就是关着的）；
2. **面板把开关打开要当场生效**：清理循环以前只在启动时判一次 ``chat_cleanup_enabled``，
   出厂改成关闭之后「在面板上打开」那条路从来没生效过 —— 名单照记、一条也不清，直到有人
   手动重启。而设置页写着「修改后立即生效」、开关说明写着「开启后每隔清理间隔检查一次」；
3. **开关与间隔每轮现读**：循环跑着的时候被关掉就不许再删东西；
4. 清理循环调的是白名单那条路（只删本服务自建的），参数取配置里的保留期 / 置顶策略。
"""

import asyncio

import pytest

from app.config import settings
from app.core import account_pool as ap
from app.core import web_chat_cleanup as wcc
from app.core.settings_overrides import EDITABLE_FIELDS


@pytest.fixture(autouse=True)
def _no_leftover_task():
    """每个测试前后都确保没有遗留的循环任务（它是模块级全局的）。"""
    wcc.stop()
    yield
    wcc.stop()


@pytest.fixture
def fast_rounds(monkeypatch):
    """把「睡一个清理间隔」压成立即唤醒，这样一轮循环在测试里跑得完。"""
    monkeypatch.setattr(wcc, "_interval_seconds", lambda: 0)


@pytest.fixture
def recorder(monkeypatch):
    """记下清理被调了几次、带的什么参数（不真的碰上游）。"""
    calls = []

    async def _cleanup(keep_hours=None, skip_pinned=None, only_cids=None):
        calls.append({"keep_hours": keep_hours, "skip_pinned": skip_pinned})
        return []

    monkeypatch.setattr(ap.account_pool, "cleanup_web_chats", _cleanup)
    return calls


def test_nothing_is_started_while_cleanup_is_disabled(monkeypatch):
    """关着就不建任务：start() 只有 lifespan 在 enabled 时才调，这里守的是「没人偷偷起它」。"""
    monkeypatch.setattr(settings, "chat_cleanup_enabled", False)

    async def _go():
        wcc.apply_enabled(False)
        return wcc.is_running()

    assert asyncio.run(_go()) is False
    assert wcc.is_running() is False


def test_the_panel_switch_starts_and_stops_the_loop_in_this_process(monkeypatch, fast_rounds,
                                                                    recorder):
    """面板打开开关 → 当场开始清理；关掉 → 当场停。这条路以前要重启进程才生效。"""
    monkeypatch.setattr(settings, "chat_cleanup_enabled", True)

    async def _go():
        wcc.apply_enabled(True)
        assert wcc.is_running(), "打开开关后循环必须真的在跑"
        for _ in range(10):
            await asyncio.sleep(0)
            if recorder:
                break
        ran = len(recorder)

        wcc.apply_enabled(False)
        assert not wcc.is_running(), "关掉开关后循环必须停"
        return ran

    assert asyncio.run(_go()) >= 1, "打开开关后至少跑过一轮清理"


def test_saving_the_setting_is_what_flips_the_loop(monkeypatch, fast_rounds, recorder):
    """面板保存设置走的就是这个钩子（和 rotation_strategy / max_concurrent 同一个地方）。"""
    from app.routers.settings import _update_in_memory_settings

    assert "chat_cleanup_enabled" in EDITABLE_FIELDS, "这个开关是面板里能改的"
    # 这个函数直接改全局 settings：先 monkeypatch 一下，测完由它还原
    monkeypatch.setattr(settings, "chat_cleanup_enabled", False)

    async def _go():
        _update_in_memory_settings({"chat_cleanup_enabled": True})
        started = wcc.is_running()
        _update_in_memory_settings({"chat_cleanup_enabled": False})
        return started, wcc.is_running()

    started, still_running = asyncio.run(_go())
    assert started is True and still_running is False


def test_the_switch_is_re_read_every_round(monkeypatch, fast_rounds, recorder):
    """循环跑着的时候开关被关掉 → 这一轮什么都不做（不是「开着时建的任务就一路删到底」）。"""
    monkeypatch.setattr(settings, "chat_cleanup_enabled", False)

    async def _go():
        task = asyncio.ensure_future(wcc._loop())
        try:
            for _ in range(20):
                await asyncio.sleep(0)
        finally:
            task.cancel()
        return len(recorder)

    assert asyncio.run(_go()) == 0, "开关关着，循环一轮都不许清"


def test_the_loop_uses_the_configured_window_and_the_whitelist_path(monkeypatch, fast_rounds,
                                                                    recorder):
    monkeypatch.setattr(settings, "chat_cleanup_enabled", True)
    monkeypatch.setattr(settings, "chat_cleanup_keep_hours", 72.0)
    monkeypatch.setattr(settings, "chat_cleanup_skip_pinned", False)

    async def _go():
        task = asyncio.ensure_future(wcc._loop())
        try:
            for _ in range(10):
                await asyncio.sleep(0)
                if recorder:
                    break
        finally:
            task.cancel()

    asyncio.run(_go())

    assert recorder and recorder[0] == {"keep_hours": 72.0, "skip_pinned": False}


def test_the_interval_is_re_read_every_round(monkeypatch):
    """间隔也每轮现读（面板改完下一轮生效），下界仍然是 1 小时。"""
    monkeypatch.setattr(settings, "chat_cleanup_interval_hours", 6.0)
    assert wcc._interval_seconds() == 6 * 3600
    monkeypatch.setattr(settings, "chat_cleanup_interval_hours", 0.0)
    assert wcc._interval_seconds() == 3600, "0 / 负值不许变成忙转"


def test_start_without_an_event_loop_is_a_no_op():
    """同步调用方 / 单测里没有事件循环：起不了也不许抛。"""
    assert wcc.start() is False
    assert wcc.is_running() is False
