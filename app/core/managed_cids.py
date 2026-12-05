"""服务自建上游会话的持久名单（白名单清理的数据底座，issue #23）。

旧清理逻辑按「超过保留期 + 未置顶」删账号下的**全部**网页会话，会误删用户手动创建
的会话。修复原则：清理的删除集合必须严格 ⊆ 本服务自己创建的上游会话集合——每次
非续接轮生成拿到新的会话 id 时记入本名单，清理只从名单出发。名单 append-only 落盘
（data/managed_cids.json），不随 conversation_store 的 6h TTL 过期、不随重启丢失；
条目超过上限丢最旧，丢了的后果只是那个会话删不到（孤儿堆积，无安全风险）——
任何失败方向都是「不删」，与误删正好相反。
"""
import json
import time
from pathlib import Path

DATA_DIR = Path("data")
FILE = DATA_DIR / "managed_cids.json"
MAX_ENTRIES = 5000


class ManagedCidStore:
    def __init__(self, file_path: Path = FILE):
        self._file = file_path
        self._cids: dict[str, float] = {}
        self._load()

    def _load(self):
        try:
            with open(self._file, "r") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for cid, ts in data.items():
                    if isinstance(cid, str) and cid.startswith("c_") and isinstance(ts, (int, float)):
                        self._cids[cid] = float(ts)
        except Exception:
            self._cids = {}

    def _save(self):
        # 超上限丢最旧（按记录时间升序保留前 MAX_ENTRIES 条）
        if len(self._cids) > MAX_ENTRIES:
            keep = sorted(self._cids.items(), key=lambda kv: kv[1])[-MAX_ENTRIES:]
            self._cids = dict(keep)
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._file, "w") as f:
                json.dump(self._cids, f)
        except Exception:
            pass  # 落盘失败只影响下次启动的名单完整性（孤儿删不到），不影响安全性

    def add(self, cid: str) -> None:
        if not (isinstance(cid, str) and cid.startswith("c_")):
            return
        if cid in self._cids:
            return
        self._cids[cid] = time.time()
        self._save()

    def discard(self, cid: str) -> None:
        if self._cids.pop(cid, None) is not None:
            self._save()

    def snapshot(self) -> dict[str, float]:
        return dict(self._cids)

    def __len__(self) -> int:
        return len(self._cids)


managed_cid_store = ManagedCidStore()
