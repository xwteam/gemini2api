"""没拿到 SNlM0e 时，报错必须分清「真被打回登录页」与「页面正常但谷歌没下发令牌」。

真机实测过一个账号：GET /app 回 HTTP 200、页面不是登录页（_is_google_signin_page 判 False），
谷歌就是没在页面里下发 SNlM0e（那个号没有 Pro 订阅）。而过去只要页面里出现
`accounts.google.com`（正常的 Gemini 页面里本来就有，账号切换器），面板和日志一律报
`Google session expired (login redirect)` —— 运维照着这句话换一轮 Cookie 也救不回来。

这里钉死的语义：
- ①最终落在谷歌登录页本身 → 照旧是「缺完整 Cookie」的提示（AUTH_FULL_COOKIE_REQUIRED）；
- ②改版前的形态（跳登录页的壳子：页面很小、只有 ServiceLogin 链接）→ 照旧笼统那句
  （auth_error 为空，/admin/status 补 SESSION_EXPIRED_ERROR）—— 既有文案一个字都不许变；
- ③页面正常、只是没下发令牌 → NO_SESSION_TOKEN_ISSUED，面板和日志都看得出区别；
- 三种都仍然算账号不可用（auth_expired 照旧置位：浏览器保活插件只认 expired）。
"""

import asyncio

import pytest

from app.core import account_pool as ap
from app.core import gemini_client as gc

# 正常的 Gemini /app 页面：几百 KB，里面本来就有 accounts.google.com（账号切换器），但没有 SNlM0e
NORMAL_PAGE_NO_TOKEN = (
    "<html><title>Gemini</title>" + "x" * 60000
    + '<a href="https://accounts.google.com/SignOutOptions">Sign out</a></html>'
)
# 改版前的「跳登录页的壳子」：很小，只有一个 ServiceLogin 链接
LOGIN_STUB = (
    "<html>" + "x" * 2000
    + '<a href="https://accounts.google.com/ServiceLogin?continue=https://gemini.google.com/app">'
    "Sign in</a></html>"
)
SIGNIN_PAGE = (
    '<html><head><title>Sign in - Google Accounts</title><script>"cfb2h":"boq_identityfrontend_1"'
    "</script></head><body>" + "x" * 3000 + "</body></html>"
)
SIGNIN_URL = "https://accounts.google.com/v3/signin/identifier"


class _Resp:
    def __init__(self, status_code=200, text="", url=""):
        self.status_code = status_code
        self.text = text
        self.url = url
        self.cookies: dict = {}


class _Jar:
    def request_cookies(self, url):
        return {}

    def get_all(self, domain="google.com"):
        return {}

    def get(self, name):
        return None

    def set(self, name, value, **kw):
        return None

    def update_from_response(self, resp):
        return None


class _Http:
    """GEMINI_APP_EN_URL 回指定页面；其它导航 GET 一律 200 空页。"""

    def __init__(self, page, final_url=""):
        self.page = page
        self.final_url = final_url or gc.GEMINI_APP_EN_URL

    async def get(self, url, **kw):
        if url != gc.GEMINI_APP_EN_URL:
            return _Resp(200, "", url)
        return _Resp(200, self.page, self.final_url)

    async def post(self, url, **kw):
        return _Resp(401, "", url)

    async def close(self):
        return None


def _client(monkeypatch, page, final_url=""):
    async def _noop(*a, **kw):
        return None

    monkeypatch.setattr(gc, "apply_jitter", _noop)
    c = gc.GeminiWebClient(psid="PSID-1", psidts="PSIDTS-1")
    c._cookie_jar = _Jar()
    c._http = _Http(page, final_url)
    c._healthy = False
    c._session_token = ""
    monkeypatch.setattr(c, "_ensure_session_current", _noop)
    monkeypatch.setattr(c, "_get_headers", lambda *a, **kw: {})
    monkeypatch.setattr(c, "_clear_session_cookies", lambda: None)

    async def _heartbeat():
        return True

    monkeypatch.setattr(c, "_send_heartbeat", _heartbeat)
    return c


def _status_last_error(client) -> str:
    """面板账号列表 / 浏览器插件读的 /admin/status 里那条 last_error。"""
    acc = ap.Account(id="account-1", psid="P", psidts="T", label="a1")
    acc.client = client
    acc.status = ap.AccountStatus.ACTIVE
    pool = ap.AccountPool.__new__(ap.AccountPool)
    pool._accounts = [acc]
    pool._cond = asyncio.Condition()
    pool._strategy = type("S", (), {"value": "round-robin"})()
    pool._max_concurrent = 3
    (info,) = pool.get_status()["accounts"]
    return info["last_error"]


# ---------------------------------------------------------------------------
# 三种形态的判定（纯函数）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("page,final_url,expected", [
    (SIGNIN_PAGE, SIGNIN_URL, gc.AUTH_FULL_COOKIE_REQUIRED),
    (LOGIN_STUB, gc.GEMINI_APP_EN_URL, ""),
    (NORMAL_PAGE_NO_TOKEN, gc.GEMINI_APP_EN_URL, gc.NO_SESSION_TOKEN_ISSUED),
], ids=["signin-page", "login-stub", "normal-page-no-token"])
def test_the_reason_tells_the_three_cases_apart(page, final_url, expected):
    assert gc._no_token_reason(page, final_url) == expected


def test_a_normal_page_is_not_mistaken_for_a_login_stub():
    """只看字符串不看大小的话，正常的 Gemini 页面（里面就有 accounts.google.com）会被判成被打回登录页。"""
    assert gc._looks_like_login_stub(LOGIN_STUB) is True
    assert gc._looks_like_login_stub(NORMAL_PAGE_NO_TOKEN) is False


# ---------------------------------------------------------------------------
# 置位与对外文案
# ---------------------------------------------------------------------------

def test_a_normal_page_without_a_token_is_no_longer_reported_as_a_login_redirect(monkeypatch):
    """真机那个账号（页面 200、不是登录页、没有令牌）：如实说没下发令牌，而不是「会话被打回登录页」。"""
    c = _client(monkeypatch, NORMAL_PAGE_NO_TOKEN)

    asyncio.run(c._obtain_session_token())

    assert c._session_token == ""
    assert c.auth_expired is True, "仍然算账号不可用（插件只认 expired，别把自愈路径关掉）"
    assert c.auth_error == gc.NO_SESSION_TOKEN_ISSUED
    assert c._last_reload_error == gc.NO_SESSION_TOKEN_ISSUED, "日志 / reload 的 error 也要如实"
    assert _status_last_error(c) == gc.NO_SESSION_TOKEN_ISSUED
    assert "login redirect" not in _status_last_error(c)


def test_the_old_login_stub_keeps_the_original_wording(monkeypatch):
    """改版前的形态照旧：auth_error 为空、面板补笼统那句、日志是既有文案。"""
    c = _client(monkeypatch, LOGIN_STUB)

    asyncio.run(c._obtain_session_token())

    assert c.auth_expired is True
    assert c.auth_error == ""
    assert c._last_reload_error == "Cookie expired - redirected to Google login page"
    assert _status_last_error(c) == ap.SESSION_EXPIRED_ERROR


def test_a_real_signin_page_keeps_the_full_cookie_hint(monkeypatch):
    c = _client(monkeypatch, SIGNIN_PAGE, SIGNIN_URL)

    asyncio.run(c._obtain_session_token())

    assert c.auth_expired is True
    assert c.auth_error == gc.AUTH_FULL_COOKIE_REQUIRED
    assert _status_last_error(c) == gc.AUTH_FULL_COOKIE_REQUIRED


def test_check_account_reports_the_same_distinction(monkeypatch):
    """健康检查循环 / 面板的 /check 走的是 check_account：那里也要看得出是哪一种。"""
    c = _client(monkeypatch, NORMAL_PAGE_NO_TOKEN)

    result = asyncio.run(c.check_account())

    assert result["valid"] is False and result["has_token"] is False
    assert result["error"] == gc.NO_SESSION_TOKEN_ISSUED


def test_check_account_keeps_a_login_stub_free_of_an_error_hint(monkeypatch):
    """②跳登录页的壳子照旧不带 error（既有行为），面板显示笼统那句。"""
    c = _client(monkeypatch, LOGIN_STUB)

    result = asyncio.run(c.check_account())

    assert result["valid"] is False
    assert "error" not in result


def test_getting_a_token_clears_the_hint(monkeypatch):
    """页面恢复正常、拿到令牌后，这句话必须消失（与 auth_expired 同进同退）。"""
    c = _client(monkeypatch, NORMAL_PAGE_NO_TOKEN)
    asyncio.run(c._obtain_session_token())
    assert c.auth_error == gc.NO_SESSION_TOKEN_ISSUED

    c._http = _Http("<html>" + "y" * 3000 + '"SNlM0e":"TOKEN-FRESH"</html>')
    asyncio.run(c._obtain_session_token())

    assert c._session_token == "TOKEN-FRESH"
    assert c.auth_expired is False and c.auth_error == ""


def test_the_message_does_not_blame_the_account_alone():
    """真机对比过：登录态正常 / Cookie 失效 / 不带 Cookie，拿到的是同一个 Gemini 页面
    （同样的 cfb2h 构建标记、都约 950KB、都含 accounts.google.com），区别只有有没有 SNlM0e。
    所以这句话不能断言「账号受限」—— 最常见的其实是 Cookie 失效，断言错了会让人不去换 Cookie。"""
    msg = gc.NO_SESSION_TOKEN_ISSUED
    assert "cookie" in msg.lower() and "Cookie" in msg, "必须先提 Cookie 失效这种最常见的原因"
    assert "restricted" in msg.lower() and "受限" in msg, "也要保留「账号受限」这种可能"
    assert "login redirect" not in msg.lower() and "过期" not in msg, "别再说成被打回登录页 / 会话过期"
