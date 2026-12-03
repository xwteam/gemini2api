"""检查更新只在 Release 比当前版本新时提示（以前用 != ，正在跑的版本更新时会反过来提示「更新到」旧版本）。"""

import pytest

from app.routers.admin import _is_newer


@pytest.mark.parametrize("latest,current,expected", [
    ("1.6.60", "1.6.59", True),
    ("1.7.0", "1.6.59", True),
    ("1.6.10", "1.6.9", True),      # 按数字比，不按字符串比
    ("1.6.58", "1.6.59", False),    # Release 比正在跑的旧：不提示
    ("1.6.59", "1.6.59", False),
    ("", "1.6.59", False),
    ("1.6.60-beta", "1.6.59", True),
])
def test_is_newer(latest, current, expected):
    assert _is_newer(latest, current) is expected
