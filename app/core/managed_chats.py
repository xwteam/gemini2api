"""本服务自己在 Gemini 网页端建出来的会话名单（白名单清理的数据底座，issue #23）。

旧的自动清理（``cleanup_old_web_chats``）按「超过保留期 + 未置顶」删账号下的**全部**网页会话。
拿自己日常在用的谷歌账号接反代的人，手动在 gemini.google.com 上建的会话就会被悄悄删掉 ——
真实的数据丢失。修复只有一条原则：**删除集合必须严格 ⊆ 本服务自己建出来的会话集合**，本模块
就是那个集合的底座。名单外的会话（= 用户自己的）从机制上不可能被自动清理碰到。

记什么：每次生成，观测到的上游会话 id ≠ 这一轮传进去的那个，就是本服务新开的会话
（口径见 ``gemini_client.managed_cid_of``，记录点见 ``GeminiWebClient._note_new_conversation``
与 ``AccountPool._note_managed_chat``）。

为什么按账号分区：会话 id 是账号私有的。不分区的话，多账号池里第一个账号清理时会把属于其它
账号的 cid 全判成「网页里不存在」而剔出名单，那些会话从此永远删不掉。

一切不确定都选「不删」：
- 名单读不到 / 坏文件 → 当空名单（这一轮一个都不删），记 warning，不静默清空盘上的文件；
- 列表拉取失败、或撞上单页上限（拉不全）→ 调用方这一轮不做任何「名单里有、网页里没有」的判定；
- 连续 ``STALE_CONFIRMATIONS`` 轮在**完整**列表里确认缺失、且记录时间已超过保留期，才剔出名单
  （一次网络抖动、一个刚建好还没出现在列表里的会话，都不足以让条目消失）；
- 条目超过 ``MAX_PER_ACCOUNT`` 丢最旧的：后果只是那个会话删不到（上游留垃圾），绝不会多删一个。

写盘：内存是权威，改动打脏标记、合批落盘（``atomic_write_json``：同目录临时文件 + ``os.replace``），
落盘动作一律放线程里（见 ``flush_soon`` / ``flush_async``）—— 每条新会话一次同步写实测 6.5ms，
清理一轮连续几十次写会把事件循环卡住好几秒。

本模块只依赖标准库和 ``app.utils.atomic_io``（不 import config / gemini_client / account_pool），
tests/conftest.py 会在每个测试前把它指到临时文件。
"""

import asyncio
import json
import logging
import math
import os
import re
import threading
import time
from pathlib import Path

from app.utils.atomic_io import atomic_write_json

logger = logging.getLogger(__name__)

# 测试（tests/conftest.py）把这个模块变量指到临时文件；None = 按 DATA_DIR 现算。
MANAGED_CHATS_PATH: Path | None = None

# 单账号最多记多少条。满了丢最旧的（见模块说明：丢了只会少删，不会多删）。
MAX_PER_ACCOUNT = 5000
# 连续多少轮在**完整**列表里确认缺失，才把条目剔出名单。
STALE_CONFIRMATIONS = 3
# 合批落盘的延迟（秒）：这段时间里的新会话合成一次写。
FLUSH_DELAY = 2.0

# 与 gemini_client._CID_RE 同口径（这里不 import 它：那是个很重的模块，而名单在请求路径上）。
_CID_RE = re.compile(r"^c_[0-9A-Za-z_.-]{1,128}$")


def _default_path() -> Path:
    """``data/managed-chats.json``（DATA_DIR 可改，与 conversation_store 同口径）。

    每次现算：DATA_DIR 在 import 之后才设的部署 / 测试也能生效。docker-compose 把 data/ 挂出来，
    所以名单重启、升级都不丢 —— 丢了的后果是旧会话删不到（孤儿堆积），不会误删。
    """
    return Path(os.environ.get("DATA_DIR", "data")) / "managed-chats.json"


def _at(value) -> float:
    """记录时间：不是有限数就当 0（= 很久以前，可参与 stale 判定，但与删除无关）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    try:
        return float(value) if math.isfinite(value) else 0.0
    except (OverflowError, ValueError):
        return 0.0


def _miss(value) -> int:
    """连续确认缺失的轮数：不合格 / 超范围一律当 0（宁可多确认几轮，不要少确认）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    try:
        n = int(value)
    except (OverflowError, ValueError):
        return 0
    return n if 0 <= n < STALE_CONFIRMATIONS else 0


def _trim(rows: dict) -> dict:
    """超过单账号上限时丢最旧的（按记录时间升序丢）。"""
    if len(rows) <= MAX_PER_ACCOUNT:
        return rows
    keep = sorted(rows.items(), key=lambda kv: kv[1]["at"])[-MAX_PER_ACCOUNT:]
    return dict(keep)


def _parse(data) -> dict:
    """文件内容 → ``{账号 id: {cid: {"at": float, "miss": int}}}``，不合格的条目逐条丢掉。

    丢条目 = 那个会话以后删不到，是安全方向；整张表读不出来也只当空名单。
    """
    accounts = data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(accounts, dict):
        return {}
    out: dict = {}
    for account_id, rows in accounts.items():
        if not (isinstance(account_id, str) and account_id and isinstance(rows, dict)):
            continue
        kept: dict = {}
        for cid, rec in rows.items():
            if not (isinstance(cid, str) and _CID_RE.match(cid)):
                continue
            rec = rec if isinstance(rec, dict) else {}
            kept[cid] = {"at": _at(rec.get("at")), "miss": _miss(rec.get("miss"))}
        if kept:
            out[account_id] = _trim(kept)
    return out


class ManagedChatStore:
    """``{账号 id: {cid: {"at": 记录时间, "miss": 连续确认缺失轮数}}}``：内存权威、合批落盘。

    线程安全（threading.Lock）：记录点在事件循环里跑，落盘在线程里跑（``flush_soon``）。
    """

    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self._accounts: dict | None = None      # None = 还没读盘（懒加载）
        self._lock = threading.Lock()
        self._dirty = False
        self._flush_task: asyncio.Task | None = None

    def _file(self) -> Path:
        # 每次现取模块变量：conftest 在导入后才把 MANAGED_CHATS_PATH 指到临时目录
        if self._path is not None:
            return self._path
        return MANAGED_CHATS_PATH if MANAGED_CHATS_PATH is not None else _default_path()

    def _load_locked(self) -> dict:
        if self._accounts is not None:
            return self._accounts
        path = self._file()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        # ValueError：坏 JSON / 不是 UTF-8；RecursionError：嵌套太深的 JSON
        except (OSError, ValueError, RecursionError) as e:
            # 坏文件不静默清空：当空名单（= 这一轮一个都不删），盘上的文件留着等人看
            logger.warning(f"Ignoring unreadable managed chat list {path}: {e}")
            data = {}
        try:
            self._accounts = _parse(data)
        except Exception as e:      # 兜底：解析出错也当空名单，绝不让每次记录都重新读盘再抛一次
            logger.warning(f"Ignoring malformed managed chat list {path}: {e}")
            self._accounts = {}
        return self._accounts

    # -- 读 ----------------------------------------------------------------

    def snapshot(self, account_id: str) -> dict[str, float]:
        """这个账号的名单 ``{cid: 记录时间}``。自动清理的删除集合只能从这里出发。"""
        if not isinstance(account_id, str) or not account_id:
            return {}
        with self._lock:
            rows = self._load_locked().get(account_id) or {}
            return {cid: rec["at"] for cid, rec in rows.items()}

    def is_managed(self, account_id: str, cid: str) -> bool:
        """这个会话是不是本服务自己建的（面板 dry-run 用它标注哪些是「我们的」）。"""
        with self._lock:
            return cid in (self._load_locked().get(account_id) or {})

    def count(self, account_id: str | None = None) -> int:
        with self._lock:
            accounts = self._load_locked()
            if account_id is not None:
                return len(accounts.get(account_id) or {})
            return sum(len(rows) for rows in accounts.values())

    # -- 写（都只改内存 + 打脏标记，落盘走 flush*） ---------------------------

    def record(self, account_id: str, cid: str) -> bool:
        """记下「本服务刚在这个账号下新建的会话」。已经记过 / 不合格 → False。

        幂等、不刷新记录时间：记录时间只用于 stale 判定（见 mark_missing），删不删看上游列表里
        那条会话自己的时间戳 —— 正在被续接的活跃会话时间戳是新的，本来就不会被删。
        """
        if not (isinstance(account_id, str) and account_id):
            return False
        if not (isinstance(cid, str) and _CID_RE.match(cid)):
            return False
        with self._lock:
            accounts = self._load_locked()
            rows = accounts.setdefault(account_id, {})
            if cid in rows:
                return False
            rows[cid] = {"at": time.time(), "miss": 0}
            if len(rows) > MAX_PER_ACCOUNT:
                logger.warning(
                    "Managed chat list for %s is full (%d entries); forgetting the oldest. "
                    "Those upstream conversations will simply never be cleaned up.",
                    account_id, len(rows),
                )
                accounts[account_id] = _trim(rows)
            self._dirty = True
            return True

    def mark_present(self, account_id: str, cids) -> None:
        """这些 cid 这一轮在网页列表里确认存在 → 连续确认缺失的计数归零。"""
        with self._lock:
            rows = self._load_locked().get(account_id) or {}
            for cid in cids:
                rec = rows.get(cid)
                if rec is not None and rec["miss"]:
                    rec["miss"] = 0
                    self._dirty = True

    def mark_missing(self, account_id: str, cids, keep_hours: float, now: float | None = None) -> list[str]:
        """这些 cid 在**完整**列表里确认缺失（用户在网页上自己删了 / 谷歌清掉了）。

        只有「连续 STALE_CONFIRMATIONS 轮都确认缺失」且「记录时间已经超过保留期」的条目才被剔出
        名单并返回。调用方必须先确认这一轮真的拿到了完整列表（拉取成功 + 没撞单页上限），否则
        一次网络抖动就会把名单清空、那些会话从此永远删不掉（issue #23 的 3/4 条）。
        """
        cutoff = (time.time() if now is None else now) - max(1.0, keep_hours) * 3600
        forgotten: list[str] = []
        with self._lock:
            rows = self._load_locked().get(account_id) or {}
            for cid in cids:
                rec = rows.get(cid)
                # 记录时间不足保留期的不参与判定：刚建出来的会话可能还没出现在网页列表里
                if rec is None or rec["at"] > cutoff:
                    continue
                rec["miss"] = rec["miss"] + 1
                self._dirty = True
                if rec["miss"] >= STALE_CONFIRMATIONS:
                    rows.pop(cid, None)
                    forgotten.append(cid)
        return forgotten

    def forget(self, account_id: str, cids) -> int:
        """把这些条目从名单里去掉（删除成功、或已确认不存在）。返回去掉的条数。"""
        removed = 0
        with self._lock:
            rows = self._load_locked().get(account_id)
            if not rows:
                return 0
            for cid in cids:
                if rows.pop(cid, None) is not None:
                    removed += 1
            if removed:
                self._dirty = True
        return removed

    # -- 落盘 --------------------------------------------------------------

    def flush(self) -> None:
        """有改动才写（原子写）。失败只记 warning 并留着脏标记，下次再试。"""
        with self._lock:
            if not self._dirty or self._accounts is None:
                return
            data = {
                "version": 1,
                "accounts": {
                    account_id: {cid: {"at": round(rec["at"], 3), "miss": rec["miss"]}
                                 for cid, rec in rows.items()}
                    for account_id, rows in self._accounts.items() if rows
                },
            }
            path = self._file()
            self._dirty = False
        try:
            atomic_write_json(path, data, indent=2)
        except OSError as e:
            logger.warning(f"Could not persist the managed chat list to {path}: {e}")
            with self._lock:
                self._dirty = True

    async def flush_async(self) -> None:
        """在线程里落盘（清理一轮改完名单后调一次，别在事件循环里连着写几十次）。"""
        await asyncio.to_thread(self.flush)

    def flush_soon(self) -> None:
        """攒一下再落盘：FLUSH_DELAY 秒内的新会话合成一次写，写盘动作在线程里做。

        没有运行中的事件循环（同步调用方 / 测试）→ 当场同步写。
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.flush()
            return
        with self._lock:
            if not self._dirty:
                return
            task = self._flush_task
            if task is not None and not task.done():
                return      # 已经有一次合批写在路上，它会把这一条一起带上
            self._flush_task = loop.create_task(self._flush_later())

    async def _flush_later(self) -> None:
        await asyncio.sleep(FLUSH_DELAY)
        try:
            await asyncio.to_thread(self.flush)
        except Exception as e:      # 记名单绝不能把别的东西带崩
            logger.warning(f"Managed chat list flush failed: {e}")

    async def aclose(self) -> None:
        """关停：取消还没到点的合批写，把最后一次改动同步落盘（没有改动就什么都不写）。"""
        task = self._flush_task
        self._flush_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        await asyncio.to_thread(self.flush)

    def reset(self, path=None) -> None:
        """丢掉内存里的那份（下次用时重新读盘），可顺便换文件。测试用来模拟「进程重启」。"""
        with self._lock:
            self._path = Path(path) if path else None
            self._accounts = None
            self._dirty = False


managed_chats = ManagedChatStore()
