"""白名单清理（issue #23）：自动清理只删**本服务自己建的**上游会话。

线上真实的数据丢失：`cleanup_old_web_chats` 按「超过保留期 + 未置顶」删账号下的**全部**网页
会话，而清理默认开着（24h 保留、每 6h 一轮）。拿自己日常在用的谷歌账号接反代的人，手动在
gemini.google.com 上建的会话会被悄悄删掉。

本文件钉死的红线：
1. 删除集合严格 ⊆ 自建会话名单（app/core/managed_chats.py）；名单外的会话无论多老、是否置顶，
   自动清理一个都不碰；
2. 名单记的是**线上真实格式**的会话 id（json.dumps([cid, rid, rcid])，以 `[` 开头）——
   拿 startswith("c_") 判会把全部真实格式判成不合格，名单永远是空的；
3. 名单按账号分区：一个账号的清理轮绝不会把别的账号的 cid 判成「网页里不存在」而剔出名单；
4. 失败方向一律是「不删」：列表拉取失败、列表被单页上限截断、解析失败，都不做缺失判定；
5. 记录点覆盖异常路径（流式静默截断 / 失败套话抛错时，会话已经在谷歌那边建好了）；
6. 按时间删号下所有会话的老路径只保留给人工 dry-run + 确认的手动清理；
7. 落盘原子、有锁、认 DATA_DIR，坏文件记 warning 而不是静默清空；
8. 记录只改内存，落盘合批、放线程里（每条一次同步写实测 6.5ms）；
9. 清理出厂关闭（公开仓里拿主力账号接反代的人不在少数）。
"""

import asyncio
import json
import logging
import time

import pytest

from app.config import Settings, settings
from app.core import managed_chats as mc
from app.core import account_pool as ap
from app.core.account_pool import Account, AccountPool, AccountStatus
from app.core.gemini_client import (
    GeminiFailureReply, GeminiWebClient, encode_conversation_metadata, managed_cid_of,
)
from app.core import gemini_client as gc

# 线上真实的「续接元数据」：v1.6.45 起存的就是这个 JSON 三元组
REAL_ID = encode_conversation_metadata(["c_new_1", "r_1", "rc_1"])
OTHER_ID = encode_conversation_metadata(["c_other", "r_2", "rc_2"])


# ===========================================================================
# 一、口径：什么叫「本服务新建的会话」（issue #23 的 1 / 5）
# ===========================================================================

def test_the_stored_conversation_id_format_is_not_a_bare_cid():
    """守住致命前提：真实格式以 `[` 开头，``startswith("c_")`` 那种判法在真机上恒为假。"""
    assert REAL_ID.startswith("[") and not REAL_ID.startswith("c_")
    assert json.loads(REAL_ID) == ["c_new_1", "r_1", "rc_1"]


@pytest.mark.parametrize("observed", [
    REAL_ID,                                  # JSON 三元组（v1.6.45 起的存储格式）
    "['c_new_1', 'r_1']",                     # 旧的 Python repr（v1.6.44 及以前）
    "c_new_1",                                # 裸 cid
], ids=["json-triple", "legacy-repr", "bare-cid"])
def test_all_three_real_formats_are_parsed_into_the_cid(observed):
    assert managed_cid_of("", observed) == "c_new_1"


def test_the_cid_we_sent_is_never_treated_as_ours():
    """续接轮拿回同一个会话：它早就在名单里（或者根本是调用方递来的别人的会话），不重新记。"""
    assert managed_cid_of(REAL_ID, REAL_ID) == ""
    assert managed_cid_of("c_new_1", REAL_ID) == ""
    assert managed_cid_of(REAL_ID, encode_conversation_metadata(["c_new_1", "r_9", "rc_9"])) == ""


def test_a_resume_turn_where_google_opened_a_new_conversation_is_ours():
    """续接轮上游自己另开了新会话（谷歌偶发）：那也是本服务建出来的，必须记上。"""
    assert managed_cid_of(REAL_ID, OTHER_ID) == "c_other"


@pytest.mark.parametrize("observed", ["", None, "not-an-id", "[]", "['r_1']", "[123]"])
def test_unusable_values_record_nothing(observed):
    assert managed_cid_of("", observed) == ""


# ===========================================================================
# 二、名单本身（issue #23 的 2 / 3 / 7 / 8）
# ===========================================================================

def test_the_list_survives_a_restart_and_rejects_junk(tmp_path):
    store = mc.ManagedChatStore(tmp_path / "m.json")
    assert store.record("account-0", "c_a") is True
    assert store.record("account-0", "c_a") is False, "幂等：记过的不重复记"
    assert store.record("account-0", "not-a-cid") is False
    assert store.record("", "c_b") is False
    store.flush()

    reborn = mc.ManagedChatStore(tmp_path / "m.json")      # = 进程重启
    assert set(reborn.snapshot("account-0")) == {"c_a"}


def test_each_account_has_its_own_partition(tmp_path):
    """不分区的话，第一个账号清理时会把别人的 cid 全判成「网页里不存在」而剔出名单。"""
    store = mc.ManagedChatStore(tmp_path / "m.json")
    store.record("account-0", "c_a")
    store.record("account-1", "c_b")

    assert set(store.snapshot("account-0")) == {"c_a"}
    assert set(store.snapshot("account-1")) == {"c_b"}
    assert store.snapshot("account-2") == {}
    assert store.count() == 2


def test_an_entry_is_only_dropped_after_several_confirmed_misses(tmp_path):
    store = mc.ManagedChatStore(tmp_path / "m.json")
    store.record("account-0", "c_a")
    # now 往后挪两小时：保留期(下界 1 小时)之外，记录时间才算「够老、可以参与缺失判定」
    old = time.time() + 7200

    for _ in range(mc.STALE_CONFIRMATIONS - 1):
        assert store.mark_missing("account-0", ["c_a"], keep_hours=-1.0, now=old) == []
        assert "c_a" in store.snapshot("account-0")
    assert store.mark_missing("account-0", ["c_a"], keep_hours=-1.0, now=old) == ["c_a"]
    assert store.snapshot("account-0") == {}


def test_a_single_round_of_misses_is_forgiven_once_the_chat_shows_up_again(tmp_path):
    """一次抖动不该累计：确认存在就把计数归零。"""
    store = mc.ManagedChatStore(tmp_path / "m.json")
    store.record("account-0", "c_a")
    old = time.time() + 7200

    store.mark_missing("account-0", ["c_a"], keep_hours=-1.0, now=old)
    store.mark_present("account-0", ["c_a"])
    for _ in range(mc.STALE_CONFIRMATIONS - 1):
        assert store.mark_missing("account-0", ["c_a"], keep_hours=-1.0, now=old) == []
    assert "c_a" in store.snapshot("account-0")


def test_a_freshly_recorded_chat_never_participates_in_the_miss_judgement(tmp_path):
    """刚建出来的会话可能还没出现在网页列表里：记录时间不足保留期的一个都不碰。"""
    store = mc.ManagedChatStore(tmp_path / "m.json")
    store.record("account-0", "c_a")

    for _ in range(mc.STALE_CONFIRMATIONS + 2):
        assert store.mark_missing("account-0", ["c_a"], keep_hours=24.0) == []
    assert "c_a" in store.snapshot("account-0")


def test_the_oldest_entries_are_dropped_when_an_account_is_full(tmp_path, monkeypatch):
    """满了只会少删（上游留垃圾），绝不会多删一个。"""
    monkeypatch.setattr(mc, "MAX_PER_ACCOUNT", 2)
    store = mc.ManagedChatStore(tmp_path / "m.json")
    for i in range(4):
        store.record("account-0", f"c_{i}")
        time.sleep(0.001)

    assert set(store.snapshot("account-0")) == {"c_2", "c_3"}


def test_the_list_lands_under_data_dir_and_leaves_no_temp_file(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setattr(mc, "MANAGED_CHATS_PATH", None)
    store = mc.ManagedChatStore()

    store.record("account-0", "c_a")
    store.flush()

    target = tmp_path / "d" / "managed-chats.json"
    assert json.loads(target.read_text(encoding="utf-8"))["accounts"]["account-0"]["c_a"]["miss"] == 0
    assert [p.name for p in (tmp_path / "d").iterdir()] == ["managed-chats.json"], "原子写不留 .tmp 残渣"


def test_a_corrupt_file_is_ignored_with_a_warning_and_left_on_disk(tmp_path, caplog):
    """读不出来就当空名单（= 这一轮一个都不删），不静默清空盘上的文件。"""
    path = tmp_path / "m.json"
    path.write_text("{ not json", encoding="utf-8")
    store = mc.ManagedChatStore(path)

    with caplog.at_level(logging.WARNING):
        assert store.snapshot("account-0") == {}

    assert "managed chat list" in caplog.text
    assert path.read_text(encoding="utf-8") == "{ not json"


def test_recording_never_writes_to_disk_on_the_event_loop(tmp_path, monkeypatch):
    """每条新会话一次同步写实测 6.5ms：记录只改内存，落盘合批、而且在线程里（issue #23 的 8）。"""
    store = mc.ManagedChatStore(tmp_path / "m.json")
    writes: list = []
    monkeypatch.setattr(mc, "atomic_write_json", lambda p, o, **k: writes.append(p))
    monkeypatch.setattr(mc, "FLUSH_DELAY", 0)

    async def go():
        for i in range(5):
            store.record("account-0", f"c_{i}")
            store.flush_soon()
        assert writes == [], "记录阶段一次盘都不该写"
        await asyncio.sleep(0.05)       # 让合批任务跑完

    asyncio.run(go())
    assert len(writes) == 1, "5 条新会话只合成一次写"


def test_flush_does_nothing_when_nothing_changed(tmp_path):
    store = mc.ManagedChatStore(tmp_path / "m.json")
    store.snapshot("account-0")
    store.flush()
    assert not (tmp_path / "m.json").exists(), "没有改动就不该多出这个文件"


# ===========================================================================
# 三、清理：真实的 cleanup_managed_web_chats（issue #23 的 1 / 3 / 4 / 6）
# ===========================================================================

def _chat(cid, age_hours, pinned=False, title="t"):
    return {"cid": cid, "title": title, "pinned": pinned, "ts": time.time() - age_hours * 3600}


class _ChatsClient:
    """最小 client 替身：只提供「拉列表 / 删一个」两件事。

    cleanup_managed_web_chats / plan_web_chats_cleanup 不重写 —— 借 GeminiWebClient 的
    **真实实现**跑，测的就是线上代码。

    page 给了的话模拟谷歌的单页上限：一次只给最新的 page 条（真实现是「删一批、再拉一次，
    窗口往前挪」，dry-run 却只看得见第一页 —— 第 2 / 4 条审查发现的差距就在这里）。
    """

    def __init__(self, chats, *, ok=True, complete=True, fail_delete=(), page=None):
        self._chats = list(chats)
        self._ok = ok
        self._complete = complete
        self._fail = set(fail_delete)
        self._page = page
        self.deleted: list[str] = []
        self.list_calls = 0
        self._heal_lock = asyncio.Lock()

    @property
    def is_healthy(self) -> bool:
        return True

    @property
    def cids(self) -> set:
        return {c["cid"] for c in self._chats}

    async def reload_cookies(self, psid=None, psidts=None) -> dict:
        return {"success": True}

    async def check_account(self) -> dict:
        return {"valid": True}

    async def _list_web_chats_detail(self, recent: int = 300):
        self.list_calls += 1
        chats = sorted(self._chats, key=lambda c: c["ts"], reverse=True)
        complete = self._ok and self._complete
        if self._page is not None:
            chats = chats[:self._page]
            # 和真实现同口径：这一页满了就是「拉不全」
            complete = complete and len(chats) < self._page
        return {"ok": self._ok, "complete": complete, "limit": recent}, list(chats)

    async def delete_web_chat(self, cid: str) -> bool:
        if cid in self._fail:
            return False
        self._chats = [c for c in self._chats if c["cid"] != cid]
        self.deleted.append(cid)
        return True

    list_web_chats = GeminiWebClient.list_web_chats
    cleanup_managed_web_chats = GeminiWebClient.cleanup_managed_web_chats
    plan_web_chats_cleanup = GeminiWebClient.plan_web_chats_cleanup


def _pool(*clients) -> AccountPool:
    pool = AccountPool()
    pool._accounts = [
        Account(id=f"account-{i}", psid=f"p{i}", psidts="", label=f"a{i}",
                status=AccountStatus.ACTIVE, client=c)
        for i, c in enumerate(clients)
    ]
    pool._max_concurrent = 8
    pool._acquire_timeout = 5.0
    return pool


@pytest.fixture
def seed(monkeypatch, tmp_path):
    """把全局名单换成预置内容的临时文件（模拟「之前已经记下了这些自建会话」）。

    rows: {账号 id: {cid: 记录时间距今多少小时}}
    """
    def _seed(rows: dict):
        now = time.time()
        data = {
            "version": 1,
            "accounts": {
                account_id: {cid: {"at": now - age * 3600, "miss": 0} for cid, age in cids.items()}
                for account_id, cids in rows.items()
            },
        }
        path = tmp_path / "seeded-managed-chats.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(mc, "MANAGED_CHATS_PATH", path)
        mc.managed_chats.reset()
        return path
    return _seed


def test_the_auto_cleanup_only_touches_conversations_this_service_created(seed):
    """红线：用户自己建的会话（名单外），无论多老都一个都不删。"""
    seed({"account-0": {"c_ours_old": 48, "c_ours_pinned": 72, "c_ours_fresh": 1}})
    client = _ChatsClient([
        _chat("c_ours_old", 48),
        _chat("c_ours_pinned", 72, pinned=True),
        _chat("c_ours_fresh", 1),
        _chat("c_user_manual", 500, title="用户自己建的会话"),
        _chat("c_user_manual_2", 999, title="用户自己建的另一个"),
    ])
    pool = _pool(client)

    (res,) = asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))

    assert client.deleted == ["c_ours_old"]
    assert res["deleted"] == 1 and res["skipped"] == 2
    assert {"c_user_manual", "c_user_manual_2"} <= client.cids, "用户自己的会话必须还在"
    assert set(mc.managed_chats.snapshot("account-0")) == {"c_ours_pinned", "c_ours_fresh"}, \
        "删成功的从名单移除，跳过的留着"


def test_an_empty_list_sends_not_a_single_upstream_request(seed):
    """名单为空 = 没有任何会话可删：连列表都不拉（任何不确定下的默认选择都是「不删」）。"""
    seed({})
    client = _ChatsClient([_chat("c_user_manual", 999)])
    pool = _pool(client)

    assert asyncio.run(pool.cleanup_web_chats(keep_hours=1.0)) == []
    assert client.list_calls == 0 and client.deleted == []


def test_a_failed_listing_deletes_nothing_and_forgets_nothing(seed):
    """list_web_chats 失败也返回 []，与「这个账号没有会话」不可区分 —— 不区分就会把名单清空。"""
    seed({"account-0": {"c_ours": 100}})
    client = _ChatsClient([_chat("c_ours", 100)], ok=False)
    pool = _pool(client)

    for _ in range(mc.STALE_CONFIRMATIONS + 2):
        (res,) = asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))
        assert res["list_ok"] is False

    assert client.deleted == []
    assert set(mc.managed_chats.snapshot("account-0")) == {"c_ours"}, "拉取失败一个都不许剔除"


def test_a_truncated_listing_never_evicts_anything(seed):
    """撞上单页上限（300）说明最旧的会话排在窗口之外，不是不存在。"""
    seed({"account-0": {"c_beyond_window": 100}})
    client = _ChatsClient([], complete=False)
    pool = _pool(client)

    for _ in range(mc.STALE_CONFIRMATIONS + 2):
        (res,) = asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))
        assert res["list_ok"] is True and res["list_complete"] is False

    assert set(mc.managed_chats.snapshot("account-0")) == {"c_beyond_window"}


def test_a_complete_listing_eventually_evicts_a_chat_the_user_deleted_by_hand(seed):
    """用户在网页上把我们建的会话删了：连续确认够轮数才从名单剔除（剔除≠删除，只是不再惦记它）。"""
    seed({"account-0": {"c_gone": 100}})
    client = _ChatsClient([_chat("c_user_manual", 999)])
    pool = _pool(client)

    for _ in range(mc.STALE_CONFIRMATIONS - 1):
        asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))
        assert "c_gone" in mc.managed_chats.snapshot("account-0")
    asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))

    assert mc.managed_chats.snapshot("account-0") == {}
    assert client.deleted == [], "剔出名单的过程里一个会话都没被删"


def test_one_accounts_round_never_evicts_another_accounts_conversations(seed):
    """会话 id 是账号私有的：account-0 的清理轮里看不见 c_b，但它绝不能因此被判「不存在」。"""
    seed({"account-0": {"c_a": 100}, "account-1": {"c_b": 100}})
    first = _ChatsClient([])                            # account-0 名下已经空了
    second = _ChatsClient([_chat("c_b", 1)])            # c_b 还在，而且很新（不该删）
    pool = _pool(first, second)

    for _ in range(mc.STALE_CONFIRMATIONS + 1):
        asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))

    assert set(mc.managed_chats.snapshot("account-1")) == {"c_b"}, "别的账号的 cid 不许被剔除"
    assert second.deleted == [] and "c_b" in second.cids
    assert mc.managed_chats.snapshot("account-0") == {}


def test_a_failed_delete_keeps_the_entry_for_the_next_round(seed):
    seed({"account-0": {"c_ours": 48}})
    client = _ChatsClient([_chat("c_ours", 48)], fail_delete=["c_ours"])
    pool = _pool(client)

    (res,) = asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))

    assert res["failed"] == 1 and res["deleted"] == 0
    assert set(mc.managed_chats.snapshot("account-0")) == {"c_ours"}


def test_a_chat_without_a_usable_timestamp_is_skipped(seed):
    seed({"account-0": {"c_ours": 48}})
    client = _ChatsClient([{"cid": "c_ours", "title": "t", "pinned": False, "ts": 0.0}])
    pool = _pool(client)

    (res,) = asyncio.run(pool.cleanup_web_chats(keep_hours=24.0))

    assert client.deleted == [] and res["skipped"] == 1


def test_cleanup_falls_back_to_the_configured_window(seed, monkeypatch):
    """自动循环不传参数时用配置里的保留期 / 置顶策略。"""
    seed({"account-0": {"c_ours": 48}})
    monkeypatch.setattr(settings, "chat_cleanup_keep_hours", 1000.0)
    client = _ChatsClient([_chat("c_ours", 48)])
    pool = _pool(client)

    asyncio.run(pool.cleanup_web_chats())

    assert client.deleted == [], "48 小时还在 1000 小时的保留窗口里"


# ===========================================================================
# 四、手动清理：dry-run 先出清单，scope=all 才可能删到用户自己的会话（issue #23 的 6）
# ===========================================================================

def test_the_dry_run_lists_what_would_be_deleted_without_deleting_anything(seed):
    seed({"account-0": {"c_ours": 48}})
    client = _ChatsClient([_chat("c_ours", 48), _chat("c_user_manual", 500, title="用户自己的")])
    pool = _pool(client)

    (managed_plan,) = asyncio.run(pool.plan_web_chats_cleanup(keep_hours=24.0))
    (all_plan,) = asyncio.run(pool.plan_web_chats_cleanup(keep_hours=24.0, only_managed=False))

    assert [c["cid"] for c in managed_plan["to_delete"]] == ["c_ours"]
    assert {c["cid"] for c in all_plan["to_delete"]} == {"c_ours", "c_user_manual"}
    assert {c["cid"]: c["managed"] for c in all_plan["to_delete"]} == {
        "c_ours": True, "c_user_manual": False}
    assert client.deleted == [], "dry-run 什么都不删"


def test_the_manual_all_scope_is_still_the_way_out_for_old_junk(seed):
    """改动之前堆下来的会话不在名单里，自动清理碰不到 —— 人工确认的这条路必须还能清掉它们。"""
    seed({"account-0": {"c_ours": 48}})
    client = _ChatsClient([_chat("c_ours", 48), _chat("c_old_junk", 500)])
    pool = _pool(client)

    (plan,) = asyncio.run(pool.plan_web_chats_cleanup(keep_hours=24.0, only_managed=False))
    (res,) = asyncio.run(pool.cleanup_confirmed_web_chats(
        [c["cid"] for c in plan["to_delete"]], keep_hours=24.0))

    assert sorted(client.deleted) == ["c_old_junk", "c_ours"]
    assert res["deleted"] == 2
    assert mc.managed_chats.snapshot("account-0") == {}, "删掉的从名单里一起去掉"


def test_an_unbounded_delete_everything_path_no_longer_exists():
    """守住结构：删会话只有 cleanup_managed_web_chats 一条路，而它的删除集合 ⊆ 给定清单。

    老的 cleanup_old_web_chats（按时间删号下全部会话）就是 issue #23 那场数据丢失的来源，
    留着它就等于留着一个「哪天有人再调一次」的坑。"""
    assert not hasattr(GeminiWebClient, "cleanup_old_web_chats")
    assert not hasattr(AccountPool, "cleanup_all_old_web_chats")

    import inspect
    callers = sorted(
        name for name, fn in vars(GeminiWebClient).items()
        if hasattr(fn, "__code__") and "self.delete_web_chat(" in inspect.getsource(fn)
    )
    assert callers == ["cleanup_managed_web_chats"], f"又多了会删会话的路径: {callers}"


def test_the_confirmed_list_is_the_only_thing_that_can_be_deleted(seed):
    """人工确认的那条路也只删清单里的：清单外的会话（= 用户自己的）一个都不碰。"""
    seed({})
    client = _ChatsClient([_chat("c_confirmed", 500), _chat("c_not_confirmed", 500)])
    pool = _pool(client)

    (res,) = asyncio.run(pool.cleanup_confirmed_web_chats(["c_confirmed"], keep_hours=24.0))

    assert client.deleted == ["c_confirmed"]
    assert res["confirmed"] == 1 and res["deleted"] == 1


def test_the_managed_scope_can_also_be_narrowed_to_the_confirmed_list(seed):
    """scope=managed 带着清单来执行时再收一层：删除集合 = 名单 ∩ 清单。"""
    seed({"account-0": {"c_ours_a": 48, "c_ours_b": 48}})
    client = _ChatsClient([_chat("c_ours_a", 48), _chat("c_ours_b", 48)])
    pool = _pool(client)

    asyncio.run(pool.cleanup_web_chats(keep_hours=24.0, only_cids=["c_ours_a"]))

    assert client.deleted == ["c_ours_a"]
    assert sorted(mc.managed_chats.snapshot("account-0")) == ["c_ours_b"], "没确认的留在名单里"


def test_the_dry_run_count_matches_what_the_execution_actually_deletes(seed):
    """清单只看得见一页时，真执行也只删清单里那几条 —— 不许「确认 3 条、删掉 7 条」。

    三路审查实测到的那条：plan 只拉一页（上限 300），而老的全量清理是「删一批、再拉一次」最多
    50 轮，于是 dry-run 报 300、真执行删 700。现在执行要把清单原样回传，删除集合只在清单里取。
    """
    seed({})
    chats = [_chat(f"c_user_{i}", 500 - i) for i in range(7)]
    client = _ChatsClient(chats, page=3)       # 谷歌只给最新的 3 条
    pool = _pool(client)

    (plan,) = asyncio.run(pool.plan_web_chats_cleanup(keep_hours=24.0, only_managed=False))
    confirmed = [c["cid"] for c in plan["to_delete"]]
    assert plan["would_delete"] == 3 and plan["list_complete"] is False
    assert plan["would_delete_is_lower_bound"] is True, "拉不全就得说清楚这只是下界"

    asyncio.run(pool.cleanup_confirmed_web_chats(confirmed, keep_hours=24.0))

    assert sorted(client.deleted) == sorted(confirmed), "删的就是人确认的那几条，一条不多"
    assert len(client.deleted) == 3


def test_a_page_capped_below_what_we_asked_for_is_not_called_complete():
    """谷歌的单页上限比我们请求的数小时，列表不许报「完整」（否则名单会被错剔）。"""
    raw = _list_raw([_chat(f"c_{i}", i + 1) for i in range(280)])
    info, chats = asyncio.run(_RpcClient([raw, raw])._list_web_chats_detail(recent=300))

    assert len(chats) == 280
    assert info["ok"] is True
    assert info["complete"] is False, "条数接近请求上限 → 只能按拉不全处理"


def test_the_admin_endpoint_defaults_to_a_dry_run_and_guards_scope_all(client):
    """面板端点：出厂 dry-run；scope=all 真执行必须带 confirm（不可逆）。"""
    auth = {"Authorization": "Bearer sk-test-key"}

    blocked = client.post("/admin/cleanup-web-chats",
                          json={"scope": "all", "dry_run": False}, headers=auth)
    assert blocked.status_code == 400
    assert "confirm" in blocked.json()["error"]

    bad_scope = client.post("/admin/cleanup-web-chats", json={"scope": "everything"}, headers=auth)
    assert bad_scope.status_code == 400

    dry = client.post("/admin/cleanup-web-chats", json={}, headers=auth)
    assert dry.status_code == 200
    body = dry.json()
    assert body["status"] == "dry-run" and body["scope"] == "managed"


def test_the_admin_endpoint_refuses_to_execute_scope_all_without_the_confirmed_list(client):
    """scope=all 真执行必须把 dry-run 清单原样回传：没清单就没有删除集合可言（三路审查第 2/4 条）。"""
    auth = {"Authorization": "Bearer sk-test-key"}

    no_list = client.post("/admin/cleanup-web-chats",
                          json={"scope": "all", "dry_run": False, "confirm": True}, headers=auth)
    assert no_list.status_code == 400
    assert "cids" in no_list.json()["error"]


def test_the_admin_dry_run_puts_the_completeness_flag_where_people_can_see_it(client, monkeypatch):
    """清单不完整这件事必须在顶层：埋在 accounts[i] 里，照着残缺清单按确认的人看不见。"""
    auth = {"Authorization": "Bearer sk-test-key"}

    async def _plan(**kwargs):
        return [{"account_id": "account-0", "list_ok": True, "list_complete": False,
                 "would_delete": 2, "would_delete_is_lower_bound": True,
                 "to_delete": [{"cid": "c_a"}, {"cid": "c_b"}]}]

    monkeypatch.setattr(ap.account_pool, "plan_web_chats_cleanup", _plan)

    body = client.post("/admin/cleanup-web-chats",
                       json={"scope": "all"}, headers=auth).json()

    assert body["list_complete"] is False
    assert body["would_delete_is_lower_bound"] is True
    assert body["would_delete"] == 2 and body["cids"] == ["c_a", "c_b"]
    assert "list_complete=false" in body["message"]


def test_the_admin_execution_hands_the_confirmed_list_down_to_the_pool(app_main, monkeypatch):
    """执行时传给池子的就是人确认的那批 cid（删除集合 ⊆ 清单的那一环）。

    直调端点函数而不是走 TestClient：清理是后台任务，HTTP 层那边的事件循环什么时候收尾不确定。
    """
    from app.routers.admin import CleanupWebChatsRequest, cleanup_web_chats

    seen = {}

    async def _confirmed(cids, keep_hours=24.0, skip_pinned=True):
        seen["cids"] = list(cids)
        seen["keep_hours"] = keep_hours
        return []

    monkeypatch.setattr(ap.account_pool, "cleanup_confirmed_web_chats", _confirmed)

    async def _go():
        res = await cleanup_web_chats(CleanupWebChatsRequest(
            scope="all", dry_run=False, confirm=True, cids=["c_a", "c_b"], keep_hours=48.0))
        for _ in range(5):             # 让后台任务跑起来（它里面没有真的 IO）
            await asyncio.sleep(0)
        return res

    res = asyncio.run(_go())

    assert res["status"] == "started" and res["confirmed"] == 2
    assert seen == {"cids": ["c_a", "c_b"], "keep_hours": 48.0}


# ===========================================================================
# 五、记录点（issue #23 的 1 / 5）
# ===========================================================================

class _GenClient:
    """最小 client 替身：generate / generate_stream 回真实格式的会话 id。"""

    def __init__(self, conversation_id=REAL_ID):
        self._conv = conversation_id
        self._heal_lock = asyncio.Lock()
        self.sent: list[str] = []

    @property
    def is_healthy(self) -> bool:
        return True

    async def reload_cookies(self, psid=None, psidts=None) -> dict:
        return {"success": True}

    async def check_account(self) -> dict:
        return {"valid": True}

    async def generate(self, prompt, model, conversation_id="", attachments=None, gem_id=None,
                       extended_thinking=False) -> dict:
        self.sent.append(conversation_id)
        return {"text": "ok", "conversation_id": self._conv, "images": []}

    async def generate_stream(self, prompt, model, conversation_id="", attachments=None,
                              gem_id=None, extended_thinking=False):
        self.sent.append(conversation_id)
        yield {"type": "delta", "text": "ok"}
        yield {"type": "final", "text": "ok", "conversation_id": self._conv, "images": []}


@pytest.fixture
def cleanup_on(monkeypatch):
    monkeypatch.setattr(settings, "chat_cleanup_enabled", True)


def test_a_real_conversation_id_triple_actually_lands_in_the_list(cleanup_on):
    """端到端：业务路径拿回来的是 JSON 三元组，名单里必须真的多出那个 cid。"""
    pool = _pool(_GenClient())

    result = asyncio.run(pool.generate("测试", "gemini-pro"))

    assert result["text"] == "ok"
    assert set(mc.managed_chats.snapshot("account-0")) == {"c_new_1"}


def test_the_streaming_path_records_the_same_way(cleanup_on):
    async def go():
        return [e async for e in _pool(_GenClient()).generate_stream("测试", "gemini-pro")]

    events = asyncio.run(go())

    assert events[-1]["type"] == "final"
    assert set(mc.managed_chats.snapshot("account-0")) == {"c_new_1"}


def test_a_conversation_the_caller_handed_us_is_never_recorded(cleanup_on):
    """续接轮：传进去的 cid 原样回来 —— 那可能是用户自己的会话，绝不能进名单。"""
    pool = _pool(_GenClient(conversation_id=REAL_ID))

    asyncio.run(pool.generate("测试", "gemini-pro", conversation_id=REAL_ID))

    assert mc.managed_chats.snapshot("account-0") == {}


def test_a_resume_turn_that_got_a_brand_new_conversation_is_recorded(cleanup_on):
    pool = _pool(_GenClient(conversation_id=OTHER_ID))

    asyncio.run(pool.generate("测试", "gemini-pro", conversation_id=REAL_ID))

    assert set(mc.managed_chats.snapshot("account-0")) == {"c_other"}


def test_nothing_is_recorded_while_cleanup_is_disabled(monkeypatch, tmp_path):
    """零回归：不开清理的人连 data/managed-chats.json 都不该多出来。"""
    path = tmp_path / "must-not-exist.json"
    monkeypatch.setattr(mc, "MANAGED_CHATS_PATH", path)
    mc.managed_chats.reset()
    assert settings.chat_cleanup_enabled is False, "测试环境本来就是关着的"
    pool = _pool(_GenClient())

    asyncio.run(pool.generate("测试", "gemini-pro"))
    mc.managed_chats.flush()

    assert mc.managed_chats.snapshot("account-0") == {}
    assert not path.exists()


# --- 异常路径：会话已经在谷歌那边建好了，不记就是永远删不掉的垃圾 ------------

PHRASE = "I seem to be encountering an error. Can I try something else for you?"


def _frames(*texts) -> str:
    """累积式的 wrb.fr 帧序列，会话 id 固定为 c_1（响应里就是 [cid, rid] 这种形状）。"""
    elems = []
    for text in texts:
        payload = [None, ["c_1", "r_1"], None, None, [["rc_1", [text]]]]
        elems.append(["wrb.fr", None, json.dumps(payload), None, None, None, "generic"])
    return ")]}'\n\n" + json.dumps(elems)


def _real_client(monkeypatch, raw: str):
    """真的 GeminiWebClient（generate / generate_stream 都是真代码），只替掉 HTTP 层。"""
    data = raw.encode()
    chunks = [data[i:i + 41] for i in range(0, len(data), 41)]

    class _Resp:
        status_code = 200
        cookies: dict = {}
        headers: dict = {}
        text = raw

        def aiter_content(self):
            async def gen():
                for c in chunks:
                    yield c
            return gen()

    class _CM:
        async def __aenter__(self):
            return _Resp()

        async def __aexit__(self, *a):
            return False

    class _Session:
        def __init__(self, *a, **kw):
            pass

        def stream(self, *a, **kw):
            return _CM()

        async def close(self):
            return None

    class _Http:
        async def post(self, url, data=None, **kw):
            return _Resp()

    class _Jar:
        def update_from_response(self, resp):
            return None

    async def _noop(*a, **kw):
        return None

    monkeypatch.setattr(gc, "AsyncSession", _Session)
    monkeypatch.setattr(gc, "apply_jitter", _noop)
    c = GeminiWebClient.__new__(GeminiWebClient)
    c._healthy = True
    c._heal_lock = asyncio.Lock()
    c._session_token = "TOKEN"
    c._current_target = "chrome120"
    c._family_model = {}
    c._session_uuid = "SESSION-UUID"
    c._push_id = ""
    c._cookie_jar = _Jar()
    c._http = _Http()
    monkeypatch.setattr(c, "_ensure_session_current", _noop)
    monkeypatch.setattr(c, "_clear_session_cookies", lambda: None)
    monkeypatch.setattr(c, "_get_cookies", lambda *a, **k: {})
    monkeypatch.setattr(c, "_get_headers", lambda *a, **kw: {})
    return c


def test_a_stream_that_dies_on_a_failure_phrase_still_records_the_conversation(monkeypatch, cleanup_on):
    """失败套话抛错时一个 final 事件都没有 —— 可会话已经在谷歌那边建好了，名单必须已经记上。

    装的是**真的**记录回调（池给每个账号装的那个），所以这里一路跑的都是线上代码：
    响应帧 → _extract_text_from_wrb 编出的真实三元组 → managed_cid_of → 名单。
    """
    c = _real_client(monkeypatch, _frames("I", "I seem to be", PHRASE))
    c.conversation_observer = ap._managed_chat_recorder("account-7")

    async def run():
        with pytest.raises(GeminiFailureReply):
            async for _ in c.generate_stream("hi", "gemini-flash"):
                pass

    asyncio.run(run())
    assert set(mc.managed_chats.snapshot("account-7")) == {"c_1"}


def test_the_non_streaming_failure_path_records_the_conversation_too(monkeypatch, cleanup_on):
    c = _real_client(monkeypatch, _frames(PHRASE))
    c.conversation_observer = ap._managed_chat_recorder("account-7")

    with pytest.raises(GeminiFailureReply):
        asyncio.run(c.generate("hi", "gemini-flash"))

    assert set(mc.managed_chats.snapshot("account-7")) == {"c_1"}


def test_the_observer_gets_both_the_sent_and_the_observed_id(monkeypatch):
    """回调的入参是 (这一轮传出去的, 刚观测到的)：判「是不是新建的」只能在回调里做，
    因为清理关着的时候那边一个 bool 就返回、连解析都不做。"""
    seen: list[tuple] = []
    c = _real_client(monkeypatch, _frames("hello"))
    c.conversation_observer = lambda sent, observed: seen.append((sent, observed))

    asyncio.run(c.generate("hi", "gemini-flash", conversation_id=REAL_ID))

    assert seen == [(REAL_ID, encode_conversation_metadata(["c_1", "r_1", "rc_1"]))]


def test_a_client_without_an_observer_just_carries_on(monkeypatch):
    """独立用 client 的脚本、测试替身没装回调：记名单绝不能影响生成。"""
    c = _real_client(monkeypatch, _frames("hello"))

    result = asyncio.run(c.generate("hi", "gemini-flash"))

    assert result["text"] == "hello" and c.conversation_observer is None


def test_a_broken_observer_cannot_break_a_request(monkeypatch):
    def boom(sent, observed):
        raise RuntimeError("名单坏了")

    c = _real_client(monkeypatch, _frames("hello"))
    c.conversation_observer = boom

    assert asyncio.run(c.generate("hi", "gemini-flash"))["text"] == "hello"


# ===========================================================================
# 六、拉列表：失败 / 截断必须可识别（issue #23 的 3 / 4）
# ===========================================================================

def _list_raw(chats, rpc_id="MaZiqc") -> str:
    rows = [[c["cid"], c.get("title", "t"), 1 if c.get("pinned") else 0, None, None,
             [int(c["ts"]), 0]] for c in chats]
    return json.dumps([["wrb.fr", rpc_id, json.dumps([None, None, rows])]])


class _RpcClient:
    def __init__(self, raws):
        self._raws = list(raws)
        self.calls = 0

    async def _batchexecute(self, rpc_id, payload):
        self.calls += 1
        return self._raws.pop(0) if self._raws else None

    _parse_wrb_body = staticmethod(GeminiWebClient._parse_wrb_body)
    _list_web_chats_detail = GeminiWebClient._list_web_chats_detail
    list_web_chats = GeminiWebClient.list_web_chats


def test_a_good_listing_is_reported_as_complete():
    raw = _list_raw([_chat("c_1", 1), _chat("c_2", 2)])
    c = _RpcClient([raw, raw])

    info, chats = asyncio.run(c._list_web_chats_detail(recent=300))

    assert info == {"ok": True, "complete": True, "limit": 300}
    assert [x["cid"] for x in chats] == ["c_1", "c_2"]


def test_a_failed_rpc_is_distinguishable_from_an_empty_account():
    empty = _list_raw([])
    assert asyncio.run(_RpcClient([empty, empty])._list_web_chats_detail())[0] == \
        {"ok": True, "complete": True, "limit": 300}, "真的没有会话：拉取是成功的"

    broken = _RpcClient([None, _list_raw([])])
    info, chats = asyncio.run(broken._list_web_chats_detail())
    assert info["ok"] is False and chats == []
    assert asyncio.run(_RpcClient([None, None]).list_web_chats()) == [], "老接口照旧返回 []"


def test_a_full_page_is_reported_as_incomplete():
    raw = _list_raw([_chat(f"c_{i}", i + 1) for i in range(3)])
    c = _RpcClient([raw, raw])

    info, chats = asyncio.run(c._list_web_chats_detail(recent=3))

    assert info == {"ok": True, "complete": False, "limit": 3}, "这一页满了 → 更旧的会话在窗口外"
    assert len(chats) == 3


# ===========================================================================
# 七、出厂关闭（issue #23 的 9）
# ===========================================================================

def test_cleanup_is_disabled_out_of_the_box():
    assert Settings.model_fields["chat_cleanup_enabled"].default is False


def test_env_example_documents_it_as_disabled():
    from pathlib import Path

    env = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    assert "CHAT_CLEANUP_ENABLED=false" in env


def test_an_account_with_no_conversations_is_not_reported_as_a_failed_listing():
    """真机实证（2026-12-06）：账号下一条会话都没有时，谷歌的列会话 RPC 回的是空列表 `[]`。

    把它当成「拉取失败」的话，dry-run 会对着一个干干净净的账号说「谷歌这次没把会话列全」，
    名单里的条目也永远不会被确认缺失。只少删不多删，但报给人看的结论是错的。
    """
    import asyncio
    import app.core.gemini_client as gc

    client = gc.GeminiWebClient.__new__(gc.GeminiWebClient)

    async def fake_batchexecute(rpc_id, payload, **kw):
        return "fake-raw"

    client._batchexecute = fake_batchexecute
    client._parse_wrb_body = lambda raw, rpc_id: []          # 谷歌对空账号的真实回法
    info, chats = asyncio.run(client._list_web_chats_detail(recent=300))
    assert chats == []
    assert info["ok"] is True, "空账号不是拉取失败"
    assert info["complete"] is True, "空账号的列表当然是完整的"

    client._parse_wrb_body = lambda raw, rpc_id: None        # 真失败仍要能认出来
    info, chats = asyncio.run(client._list_web_chats_detail(recent=300))
    assert info["ok"] is False and info["complete"] is False
