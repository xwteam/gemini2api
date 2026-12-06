"""网页会话自动清理循环的起停（只删本服务自己建的会话，issue #23）。

循环本来写在 ``app/main.py`` 的 lifespan 里，而且 ``chat_cleanup_enabled`` **只在启动时判一次**。
清理出厂改成关闭之后，「在面板上把开关打开」成了常规路径，而那条路从来没生效过：名单照记、
一条也不清，直到有人手动重启进程 —— 面板的设置页却写着「修改后立即生效」，开关的说明还写着
「开启后每隔「清理间隔」检查一次」。所以把循环挪到这里：

- ``app/routers/settings.py`` 保存设置时调 ``apply_enabled()``，面板一打开就真的开始跑、一关掉
  就当场停；
- 循环每轮现读开关与间隔 —— 面板改间隔下一轮生效，开关被别的路径改掉也不会接着删东西；
- **关着的时候一个任务都不建**（lifespan 只在 enabled 时 ``start()``）：不开清理的部署与改动前
  逐字节一致。
"""

import asyncio
import logging

from app.config import settings
from app.core.account_pool import account_pool

logger = logging.getLogger(__name__)

_task: asyncio.Task | None = None


def _interval_seconds() -> float:
    """两轮之间睡多久。每轮现读（面板改完下一轮生效），下界 1 小时 —— 与改动前一致。"""
    return max(1, settings.chat_cleanup_interval_hours) * 3600


async def _loop() -> None:
    """定时清理 Gemini 网页端堆积的会话（API 每次对话都会在网页端留记录）。

    **只删本服务自己建的那些**（白名单，见 app/core/managed_chats.py）：拿自己日常在用的谷歌
    账号接反代的人，手动建的会话过去会被这条循环悄悄删掉。
    保留窗口 >> 反代上下文窗口(6h)，不会误删正在续接的活跃对话；置顶可保留。
    """
    while True:
        await asyncio.sleep(_interval_seconds())
        if not settings.chat_cleanup_enabled:
            # 开关被关掉了（apply_enabled 一般已经把任务停掉，这里是兜底）：这一轮什么都不做
            continue
        try:
            results = await account_pool.cleanup_web_chats(
                keep_hours=settings.chat_cleanup_keep_hours,
                skip_pinned=settings.chat_cleanup_skip_pinned,
            )
            total_deleted = sum(r.get("deleted", 0) for r in results if isinstance(r, dict))
            if total_deleted:
                logger.info(f"[web_chat_cleanup] 清理本服务自建的网页会话 {total_deleted} 个")
        except Exception as e:
            logger.warning(f"[web_chat_cleanup] 清理异常: {e}")


def is_running() -> bool:
    return _task is not None and not _task.done()


def start() -> bool:
    """起循环（已经在跑 / 没有运行中的事件循环 → False，什么都不做）。"""
    global _task
    if is_running():
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # 没有事件循环（同步调用方 / 单元测试）：起不了也不该抛，调用方不关心
        return False
    _task = loop.create_task(_loop())
    logger.info(
        f"Web chat cleanup loop started for conversations created by this service only "
        f"(keep {settings.chat_cleanup_keep_hours}h, every {settings.chat_cleanup_interval_hours}h)"
    )
    return True


def stop() -> bool:
    """停循环（不等它收尾：它只是在 sleep，cancel 下一拍就生效）。"""
    global _task
    task = _task
    _task = None
    if task is None or task.done():
        return False
    task.cancel()
    logger.info("Web chat cleanup loop stopped")
    return True


def apply_enabled(enabled: bool) -> None:
    """面板改了 ``chat_cleanup_enabled``：当场起 / 停（设置页承诺的「修改后立即生效」）。"""
    if enabled:
        start()
    else:
        stop()


async def aclose() -> None:
    """关停：取消循环并等它退出（lifespan 退出时调）。"""
    global _task
    task = _task
    _task = None
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
