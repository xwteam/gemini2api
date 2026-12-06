"""Host 头不能影响鉴权和日志（v1.6.58）。

starlette < 1.0.1 用 Host 头拼出 request.url 再解析（CVE-2026-48710）：
``Host: x/admin?`` 会让 request.url.path 变成 ``/admin``，可路由仍按 scope["path"]
走 /v1/chat/completions。以前 verify_api_key 看的是 request.url.path，于是不带密钥
就能调用业务接口。现在鉴权、日志、422 脱敏都只认 scope["path"]。

这些用例不依赖 starlette 的版本：新旧版本下都必须通过。
"""

import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

_AUTH = {"Authorization": "Bearer sk-test-key"}  # conftest 设的 API_KEY

# 每个都曾让 request.url.path 落进放行分支：/admin 前缀、静态后缀、公开页面、/app/、/components/
_EVIL_HOSTS = [
    "x/admin?",
    "x/admin#",
    "x/admin/",
    "x/a.js?",
    "x/health?",
    "x/login.html?",
    "x/index.html#",
    "x/app/z?",
    "x/components/z?",
]

_CHAT = {"model": "gemini-pro", "messages": [{"role": "user", "content": "hi"}]}
_BUSINESS = [
    ("POST", "/v1/chat/completions", _CHAT),
    ("POST", "/openai/v1/chat/completions", _CHAT),
    ("POST", "/v1/messages", {"model": "gemini-pro", "max_tokens": 8,
                              "messages": [{"role": "user", "content": "hi"}]}),
    ("POST", "/claude/v1/messages", {"model": "gemini-pro", "max_tokens": 8,
                                     "messages": [{"role": "user", "content": "hi"}]}),
    ("POST", "/v1beta/models/gemini-pro:generateContent", {"contents": [{"parts": [{"text": "hi"}]}]}),
    ("POST", "/gemini/v1beta/models/gemini-pro:streamGenerateContent", {"contents": [{"parts": [{"text": "hi"}]}]}),
    ("POST", "/v1/responses", {"model": "gemini-pro", "input": "hi"}),
    ("POST", "/v1/images/generations", {"model": "gemini-pro", "prompt": "a cat"}),
    ("POST", "/gemini/v1beta/deepresearch", {"query": "hi"}),
    ("GET", "/v1/models", None),
    ("GET", "/openai/v1/models", None),
    ("GET", "/claude/v1/models", None),
    ("GET", "/v1beta/models", None),
]


@pytest.fixture
def no_upstream(monkeypatch):
    """万一鉴权被绕过，也别真的去连谷歌：生成函数一律直接报错。"""
    from app.routers.openai import gemini_client

    async def _boom(*a, **k):
        raise AssertionError("鉴权被绕过：请求到了生成函数")

    monkeypatch.setattr(gemini_client, "generate", _boom)


def _send(client, method, path, body, headers):
    if method == "GET":
        return client.get(path, headers=headers)
    return client.post(path, json=body, headers=headers)


@pytest.mark.parametrize("host", _EVIL_HOSTS)
@pytest.mark.parametrize("method,path,body", _BUSINESS, ids=[f"{m} {p}" for m, p, _ in _BUSINESS])
def test_crafted_host_cannot_skip_the_api_key(gem_client, no_upstream, method, path, body, host):
    r = _send(gem_client, method, path, body, {"host": host})
    assert r.status_code == 401, f"Host={host!r} {method} {path} -> {r.status_code} {r.text[:120]}"


@pytest.mark.parametrize("host", _EVIL_HOSTS)
def test_crafted_host_cannot_skip_the_admin_key(gem_client, host):
    assert gem_client.get("/admin/status", headers={"host": host}).status_code == 401


@pytest.mark.parametrize("host", ["testserver", *_EVIL_HOSTS])
@pytest.mark.parametrize("path", ["/", "/login.html", "/index.html", "/health", "/app/app.js",
                                  "/app/i18n.js", "/components/logo.png"])
def test_panel_pages_and_assets_stay_public(gem_client, path, host):
    assert gem_client.get(path, headers={"host": host}).status_code == 200, path


@pytest.mark.parametrize("path", ["/v1/models/foo.js", "/openai/v1/models/x.png",
                                  "/claude/v1/models/a.css", "/v1/models/gemini-pro.html"])
def test_api_paths_ending_like_static_files_still_need_a_key(gem_client, path):
    """业务接口前缀下的路径，最后一段像静态文件也不放行（以前 GET /v1/models/foo.js 不要密钥）。"""
    assert gem_client.get(path).status_code == 401, path
    assert gem_client.get(path, headers=_AUTH).status_code != 401, path


def _request(method: str, path: str, host: str = "testserver") -> Request:
    return Request({
        "type": "http", "method": method, "scheme": "http", "server": ("127.0.0.1", 5918),
        "path": path, "root_path": "", "query_string": b"", "headers": [(b"host", host.encode())],
    })


def test_only_reads_of_public_paths_skip_the_key():
    from app.core.auth import verify_api_key

    assert asyncio.run(verify_api_key(_request("GET", "/app/app.js"))) is None
    assert asyncio.run(verify_api_key(_request("HEAD", "/health"))) is None
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(verify_api_key(_request(method, "/app/app.js")))
        assert exc.value.status_code == 401, method


def test_admin_prefix_match_is_exact():
    """只放行 /admin 和 /admin/...；/administrator 这类路径不算管理路由。"""
    from app.core.auth import verify_api_key

    assert asyncio.run(verify_api_key(_request("POST", "/admin/accounts"))) is None
    with pytest.raises(HTTPException) as exc:
        asyncio.run(verify_api_key(_request("POST", "/administrator")))
    assert exc.value.status_code == 401


def test_admin_422_is_redacted_whatever_the_host(gem_client):
    """管理接口的 422 不回显输入。判断看的是真实路径，Host 头改不了它。"""
    secret = "sk-SECRET-THIRD-PARTY-KEY-123"
    body = {"provider": "openai", "models": ["m"], "api_key": [secret]}  # api_key 应为字符串 → 422
    for host in ("testserver", "x/v1/chat?", "x/v1beta#"):
        r = gem_client.post("/admin/api-keys", json=body, headers={**_AUTH, "host": host})
        assert r.status_code == 422, host
        assert secret not in r.text, host


class _CapturingLogStore:
    def __init__(self):
        self.records = []

    def add(self, record):
        self.records.append(record)

    def flush(self, *a, **k):
        return None


def test_crafted_host_cannot_hide_a_request_from_the_logs(gem_client, app_main):
    """以前 ``Host: x/static/?`` 会让日志中间件把业务请求当成静态资源跳过不记。"""
    store = _CapturingLogStore()
    app_main.app.state.log_store = store
    r = gem_client.get("/v1/models", headers={**_AUTH, "host": "x/static/?"})
    assert r.status_code == 200
    assert store.records, "这条业务请求应该被记进日志"


@pytest.mark.parametrize("ext", ["png", "jpg", "webp", "gif"])
def test_generated_image_links_do_not_need_a_key(gem_client, ext):
    """对话接口返回的 /images/<id> 链接由客户端直接渲染，带不了密钥；所有图片格式都要能打开。"""
    r = gem_client.get(f"/images/{'0' * 32}.{ext}")
    assert r.status_code != 401, ext          # 图不存在 → 404，但不能是 401
    assert gem_client.post(f"/images/{'0' * 32}.{ext}").status_code in (401, 405)


@pytest.mark.parametrize("content_type", [None, "application/json; charset=utf-8"])
def test_json_body_without_json_content_type_is_still_accepted(gem_client, monkeypatch, content_type):
    """新版 FastAPI 默认拒绝没带 Content-Type 的 JSON 请求体；旧版照常解析，不少客户端也不带这个头。
    （明确写成 text/plain 之类的，新旧版本本来都回 422，不在这里管。）"""
    import json
    from app.routers.openai import gemini_client

    async def fake_generate(*a, **k):
        return {"text": "hello", "images": [], "conversation_id": ""}

    monkeypatch.setattr(gemini_client, "generate", fake_generate)
    headers = dict(_AUTH)
    if content_type:
        headers["content-type"] = content_type
    r = gem_client.post("/v1/chat/completions", content=json.dumps(_CHAT).encode(), headers=headers)
    assert r.status_code == 200, (content_type, r.status_code, r.text[:200])
    assert r.json()["choices"][0]["message"]["content"] == "hello"


@pytest.mark.parametrize("root_path", ["/g2a", "/admin/g2a", "/images/g2a", "/app/g2a"])
def test_sub_path_deployment_keeps_the_same_rules(gem_client, app_main, no_upstream, root_path):
    """子路径部署（uvicorn --root-path）时 scope["path"] 带着前缀；鉴权要和路由一样先去掉它。
    以前前缀恰好以 /admin/ 开头时，所有业务接口都不用密钥。"""
    from fastapi.testclient import TestClient

    c = TestClient(app_main.app, root_path=root_path)
    assert c.post(f"{root_path}/v1/chat/completions", json=_CHAT).status_code == 401
    assert c.get(f"{root_path}/v1/models").status_code == 401
    assert c.get(f"{root_path}/v1/models", headers=_AUTH).status_code == 200
    for page in ("/login.html", "/health", "/app/app.js"):
        assert c.get(f"{root_path}{page}").status_code == 200, page
    assert c.get(f"{root_path}/admin/status").status_code == 401


# ---------------------------------------------------------------------------
# Gemini 官方 SDK 的两条认证通道（#19）：只兜底，不抢占既有通道
# ---------------------------------------------------------------------------

_PLACEHOLDER = {"Authorization": "Bearer ", "x-goog-api-key": "placeholder-not-a-real-key"}


def test_gemini_native_channels_work_on_their_own(gem_client):
    """官方 SDK 的接法：key 放 x-goog-api-key 头或 ?key= 查询参数。"""
    assert gem_client.get("/v1beta/models", headers={"x-goog-api-key": "sk-test-key"}).status_code == 200
    assert gem_client.get("/v1beta/models?key=sk-test-key").status_code == 200
    assert gem_client.get("/v1/models", headers={"x-goog-api-key": "sk-test-key"}).status_code == 200


@pytest.mark.parametrize("extra_headers,extra_query", [
    ({"x-goog-api-key": "placeholder-not-a-real-key"}, ""),
    ({}, "&key=placeholder-not-a-real-key"),
    ({"x-goog-api-key": "placeholder-not-a-real-key"}, "&key=another-placeholder"),
])
def test_new_channels_never_override_the_old_ones(gem_client, extra_headers, extra_query):
    """既有接法「SDK 里填占位 key + 真 key 放 ?token=」必须照旧 200。

    官方 SDK 一定会把 api_key 发成 x-goog-api-key；在本服务认这个头之前，那批人唯一能用的
    接法就是把真 key 塞进 base_url 的 ?token=。新通道若抢在 ?token= 前面，这些人升级即 401。
    """
    r = gem_client.get(f"/v1beta/models?token=sk-test-key{extra_query}", headers=extra_headers)
    assert r.status_code == 200, r.text[:200]
    # Bearer / x-api-key 同样不能被占位值顶掉
    assert gem_client.get("/v1/models", headers={**extra_headers, **_AUTH}).status_code == 200
    assert gem_client.get("/v1/models", headers={**extra_headers, "x-api-key": "sk-test-key"}).status_code == 200


def test_gemini_native_channels_do_not_open_the_admin_door(gem_client):
    """官方 SDK 永远不会打 /admin/*：管理面只认 Bearer / x-api-key / ?token=。"""
    assert gem_client.get("/admin/status", headers={"x-goog-api-key": "sk-test-key"}).status_code == 401
    assert gem_client.get("/admin/status?key=sk-test-key").status_code == 401
    assert gem_client.get("/admin/status?token=sk-test-key").status_code == 200
    assert gem_client.get("/admin/status", headers=_AUTH).status_code == 200


def test_new_channels_still_require_a_valid_key(gem_client):
    assert gem_client.get("/v1beta/models", headers={"x-goog-api-key": "wrong"}).status_code == 401
    assert gem_client.get("/v1beta/models?key=wrong").status_code == 401
    assert gem_client.get("/v1beta/models", headers={"x-goog-api-key": "   "}).status_code == 401


def test_query_key_is_scrubbed_from_logs():
    """VULN-008 的脱敏要盖住 #19 新增的 key=（否则自定义的非 sk- 密钥会明文进日志）。"""
    from app.main import _scrub_sensitive

    assert _scrub_sensitive("/v1beta/models?key=my-secret-key") == "/v1beta/models?key=****"
    assert _scrub_sensitive("/v1beta/models?token=my-secret-key") == "/v1beta/models?token=****"
    assert _scrub_sensitive("?key=a&token=b") == "?key=****&token=****"
