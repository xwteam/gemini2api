"""Shared pytest configuration & fixtures for the Gemini2API test suite.

The test env is configured BEFORE the ``app`` package is imported so that
``app.config.Settings()`` (instantiated at import time) picks up deterministic,
side-effect-free values. Fixtures exercise the FastAPI app WITHOUT running the
lifespan startup, so tests never touch the network or the account pool.
"""

import os
import sys
from pathlib import Path

# Make `import app...` work regardless of the current working directory.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Deterministic settings for tests. Must run before any `app.*` import.
# Background loops that would do real I/O are disabled here.
os.environ.setdefault("API_KEY", "sk-test-key")
os.environ.setdefault("LOG_LEVEL", "warning")
os.environ.setdefault("VERSION_SYNC_ENABLED", "false")
os.environ.setdefault("USAGE_STATS_ENABLED", "false")
os.environ.setdefault("CHAT_CLEANUP_ENABLED", "false")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

import pytest

TEST_API_KEY = os.environ["API_KEY"]

# 面板保存会把改动落到 data/settings-overrides.json（相对 CWD，即仓库根），并且
# app.config 在 import 期就会回放它。测试必须既不读也不写开发者/CI 的真实文件，
# 所以在任何 `app.*` 被导入之前就把路径重定向到一个临时目录。
import tempfile  # noqa: E402
import uuid  # noqa: E402
import app.core.settings_overrides as _settings_overrides  # noqa: E402

_settings_overrides.OVERRIDES_PATH = (
    Path(tempfile.mkdtemp(prefix="g2a-overrides-")) / "settings-overrides.json"
)

# 同理：账号保活方式的记录（data/keepalive-modes.json）每次轮换、每次 /admin/status 都会读，
# 换 cookie 成功时会写。测试绝不能读到或改动开发者/CI 的真实文件。
import app.core.keepalive_modes as _keepalive_modes  # noqa: E402

_KEEPALIVE_DIR = Path(tempfile.mkdtemp(prefix="g2a-keepalive-"))
_keepalive_modes.MODES_PATH = _KEEPALIVE_DIR / "keepalive-modes.json"


@pytest.fixture(autouse=True)
def _fresh_keepalive_modes(monkeypatch):
    """每个测试一份空的保活方式记录：某个测试把 PSID "p" 记成 browser，不能把后面别的测试
    里同名 PSID 的轮换闸口一起关掉（那种失败只在特定执行顺序下出现，极难查）。"""
    monkeypatch.setattr(_keepalive_modes, "MODES_PATH", _KEEPALIVE_DIR / f"{uuid.uuid4().hex}.json")


import app.core.model_names as _model_names  # noqa: E402

_MODEL_NAMES_DIR = Path(tempfile.mkdtemp(prefix="g2a-model-names-"))
_model_names.NAMES_PATH = _MODEL_NAMES_DIR / "model-names.json"


@pytest.fixture(autouse=True)
def _fresh_model_name_history(monkeypatch):
    """每个测试一份空的改名历史（data/model-names.json，v1.6.54 规格 R2）。

    心跳解析会把真实名字记进这张进程全局的表；不隔离的话，前一个测试的心跳记下的 gemini-4-neon
    会让后一个测试里的同名请求按「历史名」路由，结果取决于执行顺序。"""
    path = _MODEL_NAMES_DIR / f"{uuid.uuid4().hex}.json"
    monkeypatch.setattr(_model_names, "NAMES_PATH", path)
    _model_names.history.reset()
    yield
    _model_names.history.reset()


import app.core.managed_chats as _managed_chats  # noqa: E402

_MANAGED_CHATS_DIR = Path(tempfile.mkdtemp(prefix="g2a-managed-chats-"))
_managed_chats.MANAGED_CHATS_PATH = _MANAGED_CHATS_DIR / "managed-chats.json"


@pytest.fixture(autouse=True)
def _fresh_managed_chats(monkeypatch):
    """每个测试一份空的自建会话名单（data/managed-chats.json，issue #23 的白名单清理）。

    名单是进程全局的：不隔离的话前一个测试记下的 cid 会让后一个测试里的清理删掉别的东西，
    而且绝不能读到或改动开发者 / CI 的真实文件。"""
    path = _MANAGED_CHATS_DIR / f"{uuid.uuid4().hex}.json"
    monkeypatch.setattr(_managed_chats, "MANAGED_CHATS_PATH", path)
    _managed_chats.managed_chats.reset()
    yield
    _managed_chats.managed_chats.reset()


@pytest.fixture(autouse=True)
def _fresh_model_breaker():
    """每个测试一个空的全局模型熔断器（v1.6.46 规格 I.13）。

    熔断器是进程全局的、用真实单调钟：池层的测试拿 "gemini-flash" 造一串超时 / 失败套话，就会让
    全局的 flash 熔断开着几十秒，之后开了兜底的路由测试结果取决于执行顺序。"""
    from app.core.model_breaker import model_breaker

    model_breaker.reset()
    yield
    model_breaker.reset()


@pytest.fixture
def app_main():
    """Import the FastAPI application module; skip if runtime deps are absent."""
    pytest.importorskip("fastapi", reason="fastapi not installed (runtime deps)")
    from app import main

    return main


@pytest.fixture
def client(app_main):
    """A TestClient that does NOT run the app lifespan (no startup / no network).

    The logging middleware reads ``app.state.log_store`` for API/admin paths,
    which is normally created during lifespan startup. We inject a no-op stub so
    those paths can be exercised deterministically without booting the pool.
    """
    from fastapi.testclient import TestClient

    class _DummyLogStore:
        def add(self, *args, **kwargs):
            return None

        def flush(self, *args, **kwargs):
            return None

    app_main.app.state.log_store = _DummyLogStore()
    return TestClient(app_main.app)


@pytest.fixture
def gem_client(app_main, tmp_path):
    """TestClient（不跑 lifespan），但把路由依赖的 app.state 对象用临时文件装好。"""
    from fastapi.testclient import TestClient
    from app.core.model_mapping import ModelMapping
    from app.core.gem_mapping import GemMapping

    class _DummyLogStore:
        def add(self, *a, **k): return None
        def flush(self, *a, **k): return None

    app_main.app.state.log_store = _DummyLogStore()
    app_main.app.state.model_mapping = ModelMapping(path=str(tmp_path / "mm.json"))
    app_main.app.state.gem_mapping = GemMapping(path=str(tmp_path / "gm.json"))
    return TestClient(app_main.app)
