"""白名单清理（issue #23 修复）：只删本服务自己创建的上游会话。

红线：
1. 删除集合必须严格 ⊆ managed_cids 名单（用户手动创建的会话从机制上不可能被删）；
2. 名单外的会话无论多老、是否置顶，清理一律不碰；
3. 所有失败方向都是「不删」（时间戳解析不出、名单加载失败、列表拉取失败）。
"""
import asyncio
import time

import app.core.managed_cids as mc_module
from app.core.account_pool import Account, AccountPool, AccountStatus
from app.core.gemini_client import GeminiWebClient


class _CleanupClient:
    """最小 GeminiWebClient 替身：只实现池会用到的健康与三件事（列表/删除/生成）。

    cleanup_managed_web_chats 不重写——unbound 借用**真实实现**（它只依赖
    list_web_chats / delete_web_chat / time / asyncio，替身都提供），测的就是线上代码。
    """

    def __init__(self, chats, fail_delete=()):
        self._healthy = True
        self._heal_lock = asyncio.Lock()
        self._chats = chats
        self._fail_delete = set(fail_delete)
        self.deleted: list[str] = []

    @property
    def is_healthy(self) -> bool:
        return True

    async def reload_cookies(self, psid=None, psidts=None) -> dict:
        return {"success": True}

    async def check_account(self) -> dict:
        return {"valid": True}

    async def generate(self, prompt, model, conversation_id="", attachments=None,
                       gem_id=None, extended_thinking=False) -> dict:
        return {"text": "ok", "conversation_id": "c_new_1", "images": []}

    async def list_web_chats(self, recent=300) -> list[dict]:
        return list(self._chats)

    async def delete_web_chat(self, cid: str) -> bool:
        if cid in self._fail_delete:
            return False
        self.deleted.append(cid)
        return True

    async def cleanup_managed_web_chats(self, only_cids, keep_hours: float = 24.0) -> dict:
        return await GeminiWebClient.cleanup_managed_web_chats(self, only_cids, keep_hours)


def _pool(client) -> AccountPool:
    pool = AccountPool()
    pool._accounts = [Account(id="account-0", psid="p", psidts="", label="l",
                              status=AccountStatus.ACTIVE, client=client)]
    pool._max_concurrent = 8
    pool._acquire_timeout = 0
    return pool


def _chats(ages_hours, pinned=()):
    now = time.time()
    out = []
    for i, age in enumerate(ages_hours):
        cid = f"c_{i}"
        out.append({"cid": cid, "title": f"t{i}", "pinned": cid in pinned,
                    "ts": now - age * 3600})
    out.append({"cid": "c_user_manual", "title": "用户自己的会话",
                "pinned": False, "ts": now - 100 * 3600})
    return out


def test_managed_cids_store_roundtrip(tmp_path, monkeypatch):
    store = mc_module.ManagedCidStore(tmp_path / "managed_cids.json")
    store.add("c_abc")
    store.add("c_abc")           # 幂等
    store.add("not-a-cid")       # 非 c_ 前缀拒绝
    assert set(store.snapshot()) == {"c_abc"}
    store.discard("c_abc")
    assert not store.snapshot()
    store.add("c_xyz")
    # 重启后（新实例同文件）名单仍在
    store2 = mc_module.ManagedCidStore(tmp_path / "managed_cids.json")
    assert set(store2.snapshot()) == {"c_xyz"}


def test_cleanup_deletes_only_managed_and_expired(monkeypatch, tmp_path):
    store = mc_module.ManagedCidStore(tmp_path / "managed_cids.json")
    monkeypatch.setattr(mc_module, "managed_cid_store", store)   # 池内函数级 from-import 取的是模块属性
    # 名单里：0(新,1h) 1(旧,48h) 2(旧但置顶) 5(名单有、网页列表里没有 → stale)
    for i in (0, 1, 2, 5):
        store.add(f"c_{i}")
    client = _CleanupClient(_chats([1, 48, 72, 24, 96], pinned=("c_2",)))
    pool = _pool(client)

    async def _run():
        return await pool.cleanup_web_chats(keep_hours=24.0)

    results = asyncio.run(_run())
    # 只删名单内、超期(>24h)、未置顶的 c_1；c_5 网页里不存在 → stale 清出名单；
    # c_4(96h，名单外)、c_3(24h，名单外)与用户手动会话（c_user_manual，100h 旧）绝不被删
    assert sorted(client.deleted) == ["c_1"]
    assert results[0]["deleted"] == 1
    assert "c_5" not in store.snapshot()             # stale 已清出名单
    assert {"c_0", "c_1", "c_2"} <= set(store.snapshot())  # 删除成功的记录惰性保留（下次清理变 stale 再清）
    assert "c_user_manual" not in client.deleted


def test_cleanup_with_empty_list_touches_nothing(monkeypatch, tmp_path):
    store = mc_module.ManagedCidStore(tmp_path / "managed_cids.json")
    monkeypatch.setattr(mc_module, "managed_cid_store", store)
    client = _CleanupClient(_chats([48, 96]))
    pool = _pool(client)

    async def _run():
        return await pool.cleanup_web_chats(keep_hours=1.0)

    results = asyncio.run(_run())
    assert results == []            # 名单为空直接跳过，不发任何删除
    assert client.deleted == []


def test_generate_records_new_cid_into_managed_list(monkeypatch, tmp_path):
    store = mc_module.ManagedCidStore(tmp_path / "managed_cids.json")
    monkeypatch.setattr(mc_module, "managed_cid_store", store)
    client = _CleanupClient([])
    pool = _pool(client)

    async def _new():
        return await pool.generate("测试", "test-model")

    r = asyncio.run(_new())
    assert r["text"] == "ok"
    assert set(store.snapshot()) == {"c_new_1"}     # 新会话被记入白名单
