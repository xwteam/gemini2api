"""面板设置项的标签/翻译完整性守卫。

这里防的是一类反复发生的缺陷：后端往 EDITABLE_FIELDS 里加了字段，前端忘了加标签，
面板就直接把 snake_case 原始字段名显示给用户（extended_thinking_enabled 曾经如此）；
或者标签写成硬编码中文字面量，英日韩面板照样显示中文
（usage_stats_interval / usage_stats_retention_days 曾经如此）。

纯文本解析静态资源。为避免"随机变红"，解析器只认仓库里实际使用的书写格式，
一旦解析不到东西就直接失败并提示格式已变，而不是静默通过。
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SETTINGS_JS = _ROOT / "static" / "app" / "settings.js"
_I18N_JS = _ROOT / "static" / "app" / "i18n.js"

_LANGS = ("zh-CN", "en-US", "ja-JP", "ko-KR", "zh-TW", "vi-VN")


def _extract_object_literal(source: str, opening: str) -> dict:
    """抽出 `opening` 之后第一个对象字面量里的 `key: 'value'` 键值对。"""
    start = source.index(opening) + len(opening)
    end = source.index("};", start)
    body = source[start:end]
    pairs = re.findall(r"^\s*([A-Za-z_][A-Za-z_0-9]*)\s*:\s*'([^']*)'", body, re.M)
    assert pairs, f"没解析到任何键值对，{_SETTINGS_JS.name} 的书写格式可能变了: {opening!r}"
    return dict(pairs)


def _field_label_map() -> dict:
    src = _SETTINGS_JS.read_text(encoding="utf-8")
    head = src.index("function getFieldLabel(")
    return _extract_object_literal(src[head:], "const map = {")


def _group_title_map() -> dict:
    src = _SETTINGS_JS.read_text(encoding="utf-8")
    head = src.index("function getGroupTitle(")
    return _extract_object_literal(src[head:], "const map = {")


def _field_hint_map() -> dict:
    src = _SETTINGS_JS.read_text(encoding="utf-8")
    return _extract_object_literal(src, "const FIELD_HINTS = {")


def _i18n_settings_keys() -> dict:
    """{语言: 该语言块里所有 settings.* 键}"""
    blocks = {}
    current = None
    for line in _I18N_JS.read_text(encoding="utf-8").splitlines():
        lang = re.match(r"^ {4}'([A-Za-z-]+)': \{$", line)
        if lang:
            current = lang.group(1)
            blocks[current] = set()
            continue
        if current is None:
            continue
        key = re.match(r"^ +'(settings\.[^']+)':", line)
        if key:
            blocks[current].add(key.group(1))
    assert set(_LANGS) <= set(blocks), f"i18n.js 语言块解析异常: {sorted(blocks)}"
    return blocks


def test_every_editable_field_has_a_label():
    from app.routers.settings import EDITABLE_FIELDS

    missing = set(EDITABLE_FIELDS) - set(_field_label_map())
    assert not missing, f"这些可编辑字段在 getFieldLabel 里没有标签，面板会显示原始字段名: {sorted(missing)}"


def test_every_backend_group_has_a_title():
    """同一类漂移的上一层：后端加了分组、settings.js 的 getGroupTitle 没加。

    getGroupTitle 的兜底是 `t(map[groupKey] || groupKey)`，而 t() 对未知键直接返回
    键名本身，于是面板会在所有语言下把 "security" 这种原始分组名当标题显示出来。
    """
    from app.routers.settings import _get_grouped_settings

    missing = set(_get_grouped_settings()) - set(_group_title_map())
    assert not missing, f"这些后端分组在 getGroupTitle 里没有标题，面板会显示原始分组名: {sorted(missing)}"


def test_response_model_exposes_every_backend_group():
    """SettingsResponse 未声明的分组会被 pydantic 静默丢弃，面板根本看不到。"""
    from app.routers.settings import SettingsResponse, _get_grouped_settings

    dropped = set(_get_grouped_settings()) - set(SettingsResponse.model_fields)
    assert not dropped, f"这些分组没在 SettingsResponse 上声明，会被响应模型丢掉: {sorted(dropped)}"


def test_labels_and_group_titles_are_i18n_keys_not_literals():
    """标签值必须是 i18n 键；写死字面量会让非中文面板显示中文。"""
    offenders = {
        k: v
        for k, v in {**_field_label_map(), **_group_title_map(), **_field_hint_map()}.items()
        if not v.startswith("settings.")
    }
    assert not offenders, f"这些标签是硬编码字面量而不是 i18n 键: {offenders}"


def test_referenced_i18n_keys_exist_in_every_language():
    referenced = set(_field_label_map().values()) | set(_group_title_map().values()) | set(_field_hint_map().values())
    referenced = {k for k in referenced if k.startswith("settings.")}
    assert referenced, "没解析到任何 i18n 键引用"

    blocks = _i18n_settings_keys()
    missing = {lang: sorted(referenced - blocks[lang]) for lang in _LANGS if referenced - blocks[lang]}
    assert not missing, f"这些语言块缺少已被引用的 i18n 键: {missing}"


def test_all_language_blocks_share_the_same_settings_keys():
    blocks = _i18n_settings_keys()
    baseline = blocks["zh-CN"]
    drift = {
        lang: {"missing": sorted(baseline - blocks[lang]), "extra": sorted(blocks[lang] - baseline)}
        for lang in _LANGS
        if blocks[lang] != baseline
    }
    assert not drift, f"6 个语言块的 settings.* 键集合不一致: {drift}"


_NODE = shutil.which("node")


def _extract_js_function(source: str, name: str) -> str:
    head = source.index(f"function {name}(")
    depth, i = 0, source.index("{", head)
    while i < len(source):
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        if depth == 0:
            return source[head:i + 1]
        i += 1
    raise AssertionError(f"{name} 的大括号没配对，源码格式可能变了")


def _extract_js_const(source: str, name: str) -> str:
    m = re.search(rf"^const {re.escape(name)} = .*?^(?:[}}\]]|\]\));$", source, re.M | re.S)
    assert m, f"没找到 {name}，源码格式可能变了"
    return m.group(0)


def _settings_hint_harness() -> str:
    src = _SETTINGS_JS.read_text(encoding="utf-8")
    pieces = [
        _extract_js_const(src, "GROUP_ICONS"),
        _extract_js_function(src, "getGroupTitle"),
        _extract_js_function(src, "getFieldLabel"),
        _extract_js_const(src, "FIELD_HINTS"),
        _extract_js_function(src, "getFieldHint"),
        _extract_js_const(src, "ROTATION_OPTIONS"),
        _extract_js_const(src, "THINKING_LEVEL_OPTIONS"),
        _extract_js_const(src, "ENUM_OPTIONS"),
        _extract_js_const(src, "FLOAT_FIELDS"),
        _extract_js_function(src, "isFloatField"),
        _extract_js_function(src, "createFieldInput"),
        _extract_js_function(src, "renderSettings"),
    ]
    return textwrap.dedent("""
        import { pathToFileURL } from 'node:url';

        const _CFG = JSON.parse(process.argv[2]);
        const _storage = {};
        globalThis.localStorage = {
            getItem(k) { return Object.prototype.hasOwnProperty.call(_storage, k) ? _storage[k] : null; },
            setItem(k, v) { _storage[k] = String(v); },
        };
        const _container = { innerHTML: '' };
        globalThis.document = {
            documentElement: { lang: 'zh-CN' },
            getElementById(id) { return id === 'settings-container' ? _container : null; },
            querySelectorAll() { return []; },
        };
        const { t, setLanguage } = await import(pathToFileURL(_CFG.i18nPath).href);
        function escapeHtml(str) {
            return String(str ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;');
        }
        """) + "\n".join(pieces) + textwrap.dedent("""
        const results = {};
        for (const lang of _CFG.langs) {
            setLanguage(lang);
            _container.innerHTML = '';
            renderSettings({
                chat_cleanup: {
                    chat_cleanup_enabled: false,
                    chat_cleanup_keep_hours: 24,
                    chat_cleanup_interval_hours: 1,
                    chat_cleanup_skip_pinned: true,
                },
            });
            const fields = {};
            for (const block of _container.innerHTML.split('<div class="setting-field">').slice(1)) {
                const keyMatch = block.match(/data-key="chat_cleanup\\.([^"]+)"/);
                if (!keyMatch) continue;
                const hintMatch = block.match(/<small class="form-hint">([\\s\\S]*?)<\\/small>/);
                fields[keyMatch[1]] = hintMatch ? hintMatch[1] : null;
            }
            results[lang] = {
                hintKey: FIELD_HINTS.chat_cleanup_enabled ?? null,
                directHint: getFieldHint('chat_cleanup_enabled'),
                renderedHints: fields,
                html: _container.innerHTML,
            };
        }
        process.stdout.write(JSON.stringify(results));
        """)


def test_chat_cleanup_enabled_is_registered_in_field_hints():
    """chat_cleanup_enabled 必须在 FIELD_HINTS 登记对应的 settings.hint.* 键。"""
    hints = _field_hint_map()
    assert hints.get("chat_cleanup_enabled") == "settings.hint.chatCleanupEnabled"


@pytest.mark.skipif(_NODE is None, reason="node 不可用，跳过前端行为测试")
def test_chat_cleanup_enabled_renders_localized_hint(tmp_path):
    """真跑 settings.js + i18n.js：renderSettings 必须渲染 <small class="form-hint"> 并含译文。"""
    runner = tmp_path / "settings_hint.mjs"
    runner.write_text(_settings_hint_harness(), encoding="utf-8")
    payload = {"i18nPath": str(_I18N_JS), "langs": list(_LANGS)}
    proc = subprocess.run(
        [_NODE, str(runner), json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"node 执行失败:\n{proc.stderr}"
    results = json.loads(proc.stdout)

    zh_hint = results["zh-CN"]["directHint"]
    assert "默认关闭" in zh_hint
    assert "自己创建" in zh_hint
    assert "不会被删" in zh_hint
    assert "v1.6.59" in zh_hint

    for lang in _LANGS:
        entry = results[lang]
        assert entry["hintKey"] == "settings.hint.chatCleanupEnabled"
        hint = entry["directHint"]
        assert hint and hint != "settings.hint.chatCleanupEnabled", f"{lang} 缺少提示译文: {hint!r}"
        assert '<small class="form-hint">' in entry["html"]
        assert entry["renderedHints"]["chat_cleanup_enabled"] == hint
        for other_field in ("chat_cleanup_keep_hours", "chat_cleanup_interval_hours", "chat_cleanup_skip_pinned"):
            assert entry["renderedHints"][other_field] is None
        if lang != "zh-CN":
            assert hint != zh_hint, f"{lang} 提示未翻译，仍与 zh-CN 相同"
