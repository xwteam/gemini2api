"""越南语（vi-VN）与登录页多语言的完整性及行为守卫。

覆盖四类防线：
1. static/app/i18n.js：6 个语言块键集合一致、无多余的 language.tw、vi-VN 键顺序与 zh-CN
   完全一致、无空值/键名回退值、vi-VN 无 HTML 且占位符与 zh-CN 严格一致、14 个 login.*
   简体中文原文一字不差。
2. static/app/language-switcher.js：用 Node 执行真实模块，验证 LANGUAGES 顺序、vi-VN 条目
   （label/short）、无参挂载到 .header-controls 的 #logoutBtn 前、传入自定义容器时挂载进该容器。
3. static/app/i18n.js 运行时：用 Node 实际 import 模块，验证默认语言为 zh-CN、切到 vi-VN 后
   同步 localStorage / html[lang] / data-i18n*（含 data-i18n-aria-label），以及未知语言和
   缺失键时仍回退到 zh-CN 而非英文。
4. static/login.html 静态与语法守卫：元素 data-i18n* 与初始中文原文、Font Awesome 6.4.0 CDN
   与 index.html 一致、index.html 保留 zh-CN、<script type="module"> 无硬编码中文且不把 t()
   拼进 innerHTML、全部 login.* 键在 6 种语言中均存在，以及 node --check 语法校验。
"""

import json
import re
import shutil
import subprocess
import textwrap
from html.parser import HTMLParser
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_STATIC = _ROOT / "static"
_I18N_JS = _STATIC / "app" / "i18n.js"
_SWITCHER_JS = _STATIC / "app" / "language-switcher.js"
_LOGIN_HTML = _STATIC / "login.html"
_INDEX_HTML = _STATIC / "index.html"

_LANGS = ("zh-CN", "en-US", "ja-JP", "ko-KR", "zh-TW", "vi-VN")
_SWITCHER_ORDER = ["zh-CN", "zh-TW", "en-US", "ja-JP", "ko-KR", "vi-VN"]
_FA_640_SNIPPET = "font-awesome/6.4.0/css/all.min.css"

_EXPECTED_LOGIN_ZH_CN = {
    "login.title": "登录 - Gemini2API",
    "login.subtitle": "管理控制台",
    "login.apiKey": "API 密钥",
    "login.placeholder": "请输入您的 API 密钥",
    "login.btn": "登录",
    "login.footer": "请使用您的 API 密钥进行身份验证",
    "login.toggleTheme": "切换主题",
    "login.errEmpty": "请输入 API 密钥",
    "login.errWrong": "密码错误。还剩 {n} 次尝试机会。",
    "login.errLocked": "尝试次数已用完，请稍后再试。",
    "login.errFailed": "登录失败，请稍后重试",
    "login.errNetwork": "网络错误，请检查连接",
    "login.loggingIn": "登录中...",
    "login.success": "登录成功",
}

_NODE = shutil.which("node")
_needs_node = pytest.mark.skipif(_NODE is None, reason="node 不可用，跳过前端行为测试")


# ---------------------------------------------------------------------------
# 解析与 Node 执行辅助
# ---------------------------------------------------------------------------

def _parse_i18n_blocks() -> dict[str, list[tuple[str, str]]]:
    """按仓库约定格式解析 static/app/i18n.js 的语言块，保留每个块的键顺序。"""
    blocks: dict[str, list[tuple[str, str]]] = {}
    malformed: list[tuple[int, str, str]] = []
    current: str | None = None

    for lineno, line in enumerate(_I18N_JS.read_text(encoding="utf-8").splitlines(), 1):
        lang = re.match(r"^ {4}'([A-Za-z-]+)': \{$", line)
        if lang:
            current = lang.group(1)
            assert current not in blocks, f"i18n.js 存在重复语言块: {current}"
            blocks[current] = []
            continue
        if current is None:
            continue
        if re.match(r"^ {4}\},?$", line):
            current = None
            continue
        kv = re.match(r"^ {8}'([^']+)': '((?:\\.|[^'\\])*)',?\s*$", line)
        if kv:
            blocks[current].append((kv.group(1), kv.group(2)))
        elif line.strip() and not line.strip().startswith("//"):
            malformed.append((lineno, current, line))

    assert not malformed, f"i18n.js 语言块内存在无法解析的行: {malformed[:5]}"
    assert set(blocks) == set(_LANGS), f"i18n.js 语言块集合不符合预期: got={sorted(blocks)}, expected={sorted(_LANGS)}"
    return blocks


def _unescape_js_literal(raw: str) -> str:
    """将单引号 JS 字面量里的常见转义还原为运行时字符，便于与 Node 返回值比对。"""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), raw)
    return text.replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\")


class _ElementCollector(HTMLParser):
    _VOID_TAGS = frozenset({
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    })

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self._stack: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        elem = {"tag": tag, "attrs": {k: (v or "") for k, v in attrs}, "text": ""}
        self.elements.append(elem)
        if tag not in self._VOID_TAGS:
            self._stack.append(elem)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        elem = {"tag": tag, "attrs": {k: (v or "") for k, v in attrs}, "text": ""}
        self.elements.append(elem)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i]["tag"] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if self._stack:
            self._stack[-1]["text"] += data


def _parse_html_elements(path: Path) -> list[dict]:
    collector = _ElementCollector()
    collector.feed(path.read_text(encoding="utf-8"))
    collector.close()
    return collector.elements


def _has_class(elem: dict, class_name: str) -> bool:
    return class_name in elem["attrs"].get("class", "").split()


def _extract_login_module_script() -> str:
    elements = _parse_html_elements(_LOGIN_HTML)
    scripts = [e for e in elements if e["tag"] == "script"]
    assert scripts, "static/login.html 缺少 <script> 标签"
    non_module = [e for e in scripts if e["attrs"].get("type") != "module"]
    assert not non_module, f"static/login.html 存在非 module 的 <script> 标签: {non_module}"
    return "\n".join(s["text"] for s in scripts)


def _run_node_esm(tmp_path: Path, name: str, script: str, payload: dict) -> dict:
    runner = tmp_path / name
    runner.write_text(script, encoding="utf-8")
    proc = subprocess.run(
        [_NODE, str(runner), json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"node 执行失败:\n{proc.stderr}"
    return json.loads(proc.stdout)


# ---------------------------------------------------------------------------
# 1. 6 语言键集一致性与翻译质量
# ---------------------------------------------------------------------------

def test_six_language_blocks_share_identical_keys_and_drop_language_tw():
    blocks = _parse_i18n_blocks()
    duplicates = {
        lang: sorted({k for k, _ in items if [x for x, _ in items].count(k) > 1})
        for lang, items in blocks.items()
    }
    duplicates = {lang: keys for lang, keys in duplicates.items() if keys}
    assert not duplicates, f"语言块内存在重复键: {duplicates}"

    baseline = {k for k, _ in blocks["zh-CN"]}
    assert baseline, "zh-CN 语言块为空"
    drift = {
        lang: {
            "missing": sorted(baseline - {k for k, _ in items}),
            "extra": sorted({k for k, _ in items} - baseline),
        }
        for lang, items in blocks.items()
        if {k for k, _ in items} != baseline
    }
    assert not drift, f"6 个语言块的键集合不一致: {drift}"

    has_language_tw = [lang for lang, items in blocks.items() if any(k == "language.tw" for k, _ in items)]
    assert not has_language_tw, f"多余键 language.tw 仍存在于语言块中: {has_language_tw}"


def test_vi_vn_key_order_matches_zh_cn():
    blocks = _parse_i18n_blocks()
    zh_keys = [k for k, _ in blocks["zh-CN"]]
    vi_keys = [k for k, _ in blocks["vi-VN"]]
    assert vi_keys == zh_keys, "vi-VN 块的键顺序与 zh-CN 不一致"


def test_all_six_languages_have_non_empty_values_not_equal_to_key():
    blocks = _parse_i18n_blocks()
    bad: dict[str, list[tuple[str, str]]] = {}
    for lang, items in blocks.items():
        problems = [(k, v) for k, v in items if not v.strip() or v == k]
        if problems:
            bad[lang] = problems[:10]
    assert not bad, f"存在空值、纯空白值或直接填了键名的条目: {bad}"


def test_vi_vn_has_no_html_and_preserves_all_zh_cn_placeholders():
    blocks = _parse_i18n_blocks()
    zh_map = dict(blocks["zh-CN"])
    vi_map = dict(blocks["vi-VN"])

    html_offenders = {k: v for k, v in vi_map.items() if "<" in v or ">" in v}
    assert not html_offenders, f"vi-VN 文案包含 HTML 尖括号: {html_offenders}"

    placeholder_mismatch = {}
    for key, zh_val in zh_map.items():
        vi_val = vi_map[key]
        zh_ph = sorted(re.findall(r"\{[^{}]+\}", zh_val))
        vi_ph = sorted(re.findall(r"\{[^{}]+\}", vi_val))
        if zh_ph != vi_ph or vi_val.count("{") != zh_val.count("{") or vi_val.count("}") != zh_val.count("}"):
            placeholder_mismatch[key] = {"zh-CN": zh_val, "vi-VN": vi_val}
    assert not placeholder_mismatch, f"vi-VN 与 zh-CN 的占位符不一致: {placeholder_mismatch}"


def test_zh_cn_login_keys_match_original_copy_exactly():
    blocks = _parse_i18n_blocks()
    zh_map = {k: _unescape_js_literal(v) for k, v in blocks["zh-CN"]}
    vi_map = {k: _unescape_js_literal(v) for k, v in blocks["vi-VN"]}

    mismatches = {
        key: {"expected": expected, "actual": zh_map.get(key)}
        for key, expected in _EXPECTED_LOGIN_ZH_CN.items()
        if zh_map.get(key) != expected
    }
    assert not mismatches, f"zh-CN 的 login.* 原文与约定不一致: {mismatches}"

    untranslated_vi = [key for key, expected in _EXPECTED_LOGIN_ZH_CN.items() if vi_map.get(key) == expected]
    assert not untranslated_vi, f"vi-VN 的这些 login.* 键仍照抄了简体中文: {untranslated_vi}"


# ---------------------------------------------------------------------------
# 2. LANGUAGES 顺序与 initLanguageSwitcher 行为（Node 真实执行 JS）
# ---------------------------------------------------------------------------

_SWITCHER_HARNESS = textwrap.dedent("""
    import { pathToFileURL } from 'node:url';

    const cfg = JSON.parse(process.argv[2]);
    const storage = Object.assign({}, cfg.initialStorage || {});
    globalThis.localStorage = {
        getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
        setItem(k, v) { storage[k] = String(v); },
        removeItem(k) { delete storage[k]; },
    };
    globalThis.window = {};

    function makeClassList(initial = []) {
        const set = new Set(initial.filter(Boolean));
        return {
            add(...cls) { cls.forEach(c => set.add(c)); },
            remove(...cls) { cls.forEach(c => set.delete(c)); },
            toggle(c) {
                if (set.has(c)) { set.delete(c); return false; }
                set.add(c);
                return true;
            },
            contains(c) { return set.has(c); },
        };
    }

    function makeContainer(name, initialChildren = []) {
        return {
            name,
            children: [...initialChildren],
            querySelector(sel) {
                if (sel === '#logoutBtn') {
                    return this.children.find(c => c.id === 'logoutBtn') || null;
                }
                return null;
            },
            insertBefore(node, ref) {
                const idx = this.children.indexOf(ref);
                if (idx === -1) this.children.push(node);
                else this.children.splice(idx, 0, node);
                return node;
            },
            appendChild(node) {
                this.children.push(node);
                return node;
            },
        };
    }

    function makeSwitcherElement() {
        let html = '';
        let parsed = null;

        function parseHtml(raw) {
            const curMatch = raw.match(/<span[^>]*class="[^"]*current-lang[^"]*"[^>]*>([^<]*)<\\/span>/);
            const currentLangEl = { textContent: curMatch ? curMatch[1].trim() : '' };
            const btn = {
                _listeners: {},
                addEventListener(evt, fn) { (this._listeners[evt] ||= []).push(fn); },
                querySelector(sel) { return sel === '.current-lang' ? currentLangEl : null; },
            };

            const options = [];
            const btnRe = /<button\\b([^>]*)>([\\s\\S]*?)<\\/button>/g;
            let m;
            while ((m = btnRe.exec(raw)) !== null) {
                const attrs = m[1];
                const body = m[2];
                const langMatch = attrs.match(/data-lang="([^"]+)"/);
                if (!langMatch) continue;
                const labelMatch = body.match(/<span[^>]*class="[^"]*lang-label[^"]*"[^>]*>([\\s\\S]*?)<\\/span>/);
                let hasCheck = body.includes('fa-check');
                const initClasses = /\\bactive\\b/.test(attrs)
                    ? ['language-option', 'active']
                    : ['language-option'];
                const opt = {
                    code: langMatch[1],
                    label: labelMatch ? labelMatch[1].trim() : '',
                    classList: makeClassList(initClasses),
                    _listeners: {},
                    getAttribute(attr) { return attr === 'data-lang' ? this.code : null; },
                    addEventListener(evt, fn) { (this._listeners[evt] ||= []).push(fn); },
                    querySelector(sel) {
                        if (sel === '.fa-check') {
                            return hasCheck ? { remove() { hasCheck = false; } } : null;
                        }
                        return null;
                    },
                    insertAdjacentHTML(_pos, snippet) {
                        if (String(snippet).includes('fa-check')) hasCheck = true;
                    },
                    click() {
                        (this._listeners.click || []).forEach(fn => fn({ stopPropagation() {} }));
                    },
                };
                options.push(opt);
            }

            const dropdown = {
                classList: makeClassList(['language-dropdown']),
                querySelectorAll(sel) { return sel === '.language-option' ? options : []; },
            };

            return { currentLangEl, btn, dropdown, options };
        }

        return {
            tagName: 'DIV',
            id: 'switcherNode',
            className: '',
            get innerHTML() { return html; },
            set innerHTML(v) {
                html = String(v);
                parsed = parseHtml(html);
            },
            querySelector(sel) {
                if (!parsed) return null;
                if (sel === '#languageBtn') return parsed.btn;
                if (sel === '#languageDropdown') return parsed.dropdown;
                return null;
            },
            _parsed() { return parsed; },
        };
    }

    const logoutBtn = { id: 'logoutBtn' };
    const themeBtn = { id: 'themeBtn' };
    const headerControls = cfg.hasHeaderControls ? makeContainer('header', [themeBtn, logoutBtn]) : null;
    const customContainer = cfg.useCustomContainer ? makeContainer('custom', []) : null;

    globalThis.document = {
        documentElement: { lang: 'zh-CN' },
        createElement() { return makeSwitcherElement(); },
        querySelector(sel) { return sel === '.header-controls' ? headerControls : null; },
        querySelectorAll() { return []; },
        addEventListener() {},
    };

    const i18n = await import(pathToFileURL(cfg.i18nPath).href);
    const switcherMod = await import(pathToFileURL(cfg.switcherPath).href);

    if (cfg.useCustomContainer) {
        switcherMod.initLanguageSwitcher(customContainer);
    } else {
        switcherMod.initLanguageSwitcher();
    }

    const target = cfg.useCustomContainer ? customContainer : headerControls;
    const mounted = target ? target.children.find(c => c.className === 'language-switcher') : null;
    const parsed = mounted ? mounted._parsed() : null;
    const initialShort = parsed ? parsed.currentLangEl.textContent : null;
    const options = parsed ? parsed.options.map(o => ({ code: o.code, label: o.label })) : [];

    let afterClickShort = null;
    if (cfg.clickLang && parsed) {
        const opt = parsed.options.find(o => o.code === cfg.clickLang);
        if (opt) opt.click();
        afterClickShort = parsed.currentLangEl.textContent;
    }

    process.stdout.write(JSON.stringify({
        headerIds: headerControls ? headerControls.children.map(c => c.id || c.className) : null,
        customIds: customContainer ? customContainer.children.map(c => c.id || c.className) : null,
        mountedClass: mounted ? mounted.className : null,
        options,
        initialShort,
        afterClickShort,
        currentLang: i18n.getCurrentLanguage(),
        storedLang: storage['gemini2api_lang'] ?? null,
        htmlLang: globalThis.document.documentElement.lang,
    }));
""")


@_needs_node
def test_language_switcher_order_and_vietnamese_entry(tmp_path):
    out = _run_node_esm(tmp_path, "switcher_order.mjs", _SWITCHER_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "switcherPath": str(_SWITCHER_JS),
        "hasHeaderControls": True,
        "useCustomContainer": False,
        "clickLang": "vi-VN",
    })

    codes = [item["code"] for item in out["options"]]
    assert codes == _SWITCHER_ORDER, f"LANGUAGES 顺序不符: {codes}"

    vi_entry = out["options"][-1]
    assert vi_entry == {"code": "vi-VN", "label": "Tiếng Việt"}, f"vi-VN 条目信息不对: {vi_entry}"
    assert out["initialShort"] == "简"
    assert out["afterClickShort"] == "VI", f"切换到 vi-VN 后缩写不是 VI: {out['afterClickShort']!r}"
    assert out["currentLang"] == "vi-VN"
    assert out["storedLang"] == "vi-VN"
    assert out["htmlLang"] == "vi-VN"


@_needs_node
def test_init_language_switcher_mounts_in_default_header_and_custom_container(tmp_path):
    default_out = _run_node_esm(tmp_path, "switcher_default.mjs", _SWITCHER_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "switcherPath": str(_SWITCHER_JS),
        "hasHeaderControls": True,
        "useCustomContainer": False,
    })
    assert default_out["headerIds"] == ["themeBtn", "switcherNode", "logoutBtn"], (
        f"无参调用应将语言切换器插在 #logoutBtn 前面: {default_out['headerIds']}"
    )
    assert default_out["mountedClass"] == "language-switcher"

    custom_out = _run_node_esm(tmp_path, "switcher_custom.mjs", _SWITCHER_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "switcherPath": str(_SWITCHER_JS),
        "hasHeaderControls": True,
        "useCustomContainer": True,
        "initialStorage": {"gemini2api_lang": "vi-VN"},
    })
    assert custom_out["customIds"] == ["switcherNode"], (
        f"传入自定义容器时应挂载到该容器: {custom_out['customIds']}"
    )
    assert custom_out["headerIds"] == ["themeBtn", "logoutBtn"], "传入自定义容器时不应改动 .header-controls"
    assert custom_out["initialShort"] == "VI"

    missing_out = _run_node_esm(tmp_path, "switcher_missing.mjs", _SWITCHER_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "switcherPath": str(_SWITCHER_JS),
        "hasHeaderControls": False,
        "useCustomContainer": False,
    })
    assert missing_out["mountedClass"] is None


# ---------------------------------------------------------------------------
# 3. i18n.js 默认语言、切换与回退行为（Node 实际 import）
# ---------------------------------------------------------------------------

_I18N_HARNESS = textwrap.dedent("""
    import { pathToFileURL } from 'node:url';

    const cfg = JSON.parse(process.argv[2]);
    const storage = Object.assign({}, cfg.initialStorage || {});
    globalThis.localStorage = {
        getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
        setItem(k, v) { storage[k] = String(v); },
        removeItem(k) { delete storage[k]; },
    };

    function makeEl(attrs) {
        const map = Object.assign({}, attrs);
        return {
            attrs: map,
            textContent: '',
            placeholder: '',
            title: '',
            getAttribute(k) { return Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null; },
            setAttribute(k, v) { map[k] = String(v); },
        };
    }

    const elText = makeEl({ 'data-i18n': 'login.btn' });
    const elPlaceholder = makeEl({ 'data-i18n-placeholder': 'login.placeholder' });
    const elTitle = makeEl({ 'data-i18n-title': 'header.restart' });
    const elAria = makeEl({ 'data-i18n-aria-label': 'login.toggleTheme', 'aria-label': '切换主题' });

    globalThis.document = {
        documentElement: { lang: 'zh-CN' },
        querySelectorAll(sel) {
            if (sel === '[data-i18n]') return [elText];
            if (sel === '[data-i18n-placeholder]') return [elPlaceholder];
            if (sel === '[data-i18n-title]') return [elTitle];
            if (sel === '[data-i18n-aria-label]') return [elAria];
            return [];
        },
    };

    const mod = await import(pathToFileURL(cfg.i18nPath).href);
    const before = {
        lang: mod.getCurrentLanguage(),
        loginBtn: mod.t('login.btn'),
        missingKey: mod.t('nonexistent.definitely.missing'),
    };

    if (cfg.setLang !== undefined) {
        mod.setLanguage(cfg.setLang);
    }

    process.stdout.write(JSON.stringify({
        before,
        after: {
            lang: mod.getCurrentLanguage(),
            storedLang: storage['gemini2api_lang'] ?? null,
            htmlLang: globalThis.document.documentElement.lang,
            loginBtn: mod.t('login.btn'),
            textContent: elText.textContent,
            placeholder: elPlaceholder.placeholder,
            title: elTitle.title,
            ariaLabel: elAria.getAttribute('aria-label'),
            missingKey: mod.t('nonexistent.definitely.missing'),
        },
    }));
""")


@_needs_node
def test_i18n_defaults_to_zh_cn_and_updates_dom_on_switch_to_vi_vn(tmp_path):
    vi_map = {k: _unescape_js_literal(v) for k, v in _parse_i18n_blocks()["vi-VN"]}

    out = _run_node_esm(tmp_path, "i18n_switch.mjs", _I18N_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "initialStorage": {},
        "setLang": "vi-VN",
    })

    assert out["before"]["lang"] == "zh-CN", "localStorage 为空时默认语言必须保持 zh-CN"
    assert out["before"]["loginBtn"] == "登录"

    after = out["after"]
    assert after["lang"] == "vi-VN"
    assert after["storedLang"] == "vi-VN"
    assert after["htmlLang"] == "vi-VN"
    assert after["textContent"] == vi_map["login.btn"]
    assert after["placeholder"] == vi_map["login.placeholder"]
    assert after["title"] == vi_map["header.restart"]
    assert after["ariaLabel"] == vi_map["login.toggleTheme"]
    assert after["textContent"] != "登录"
    assert after["placeholder"] != "请输入您的 API 密钥"
    assert after["ariaLabel"] != "切换主题"


@_needs_node
def test_i18n_falls_back_to_zh_cn_on_unknown_language_and_missing_key(tmp_path):
    # 场景 1：localStorage 中存了未知语言，t() 必须回退到 zh-CN（而非 en-US）
    unknown_out = _run_node_esm(tmp_path, "i18n_unknown_lang.mjs", _I18N_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "initialStorage": {"gemini2api_lang": "fr-FR"},
    })
    assert unknown_out["before"]["loginBtn"] == "登录", (
        f"未知语言回退到了非 zh-CN 文案: {unknown_out['before']['loginBtn']!r}"
    )
    assert unknown_out["before"]["missingKey"] == "nonexistent.definitely.missing"

    # 场景 2：调用 setLanguage(未知语言) 应被忽略，不改变当前语言与存储
    ignored_out = _run_node_esm(tmp_path, "i18n_ignore_unknown.mjs", _I18N_HARNESS, {
        "i18nPath": str(_I18N_JS),
        "initialStorage": {},
        "setLang": "xx-INVALID",
    })
    assert ignored_out["after"]["lang"] == "zh-CN"
    assert ignored_out["after"]["storedLang"] is None
    assert ignored_out["after"]["loginBtn"] == "登录"

    # 场景 3：当前语言（vi-VN）缺少某键时，t() 必须回退到 zh-CN（而非英文）
    src = _I18N_JS.read_text(encoding="utf-8")
    vi_marker = "    'vi-VN': {"
    assert vi_marker in src, "i18n.js 缺少 vi-VN 语言块"
    vi_start = src.index(vi_marker)
    patched_vi, removed = re.subn(
        r"^ {8}'login\.btn': '.*?',?\n",
        "",
        src[vi_start:],
        count=1,
        flags=re.M,
    )
    assert removed == 1, "未能从临时副本的 vi-VN 块移除 login.btn"
    patched_i18n = tmp_path / "i18n_missing_vi_key.mjs"
    patched_i18n.write_text(src[:vi_start] + patched_vi, encoding="utf-8")

    missing_key_out = _run_node_esm(tmp_path, "i18n_missing_key.mjs", _I18N_HARNESS, {
        "i18nPath": str(patched_i18n),
        "initialStorage": {},
        "setLang": "vi-VN",
    })
    assert missing_key_out["after"]["lang"] == "vi-VN"
    assert missing_key_out["after"]["loginBtn"] == "登录", (
        f"缺失键未回退到 zh-CN: {missing_key_out['after']['loginBtn']!r}"
    )


# ---------------------------------------------------------------------------
# 4. static/login.html 守卫与语法校验
# ---------------------------------------------------------------------------

def test_login_html_marks_visible_elements_and_preserves_initial_chinese():
    elements = _parse_html_elements(_LOGIN_HTML)

    html_el = next((e for e in elements if e["tag"] == "html"), None)
    assert html_el is not None and html_el["attrs"].get("lang") == "zh-CN", "login.html 必须保持 <html lang='zh-CN'>"

    title_el = next((e for e in elements if e["tag"] == "title"), None)
    assert title_el is not None
    assert title_el["attrs"].get("data-i18n") == "login.title"
    assert title_el["text"].strip() == _EXPECTED_LOGIN_ZH_CN["login.title"]

    subtitle_el = next((e for e in elements if _has_class(e, "logo-subtitle")), None)
    assert subtitle_el is not None
    assert subtitle_el["attrs"].get("data-i18n") == "login.subtitle"
    assert subtitle_el["text"].strip() == _EXPECTED_LOGIN_ZH_CN["login.subtitle"]

    label_el = next((e for e in elements if e["tag"] == "label" and e["attrs"].get("for") == "apiKey"), None)
    assert label_el is not None
    assert label_el["attrs"].get("data-i18n") == "login.apiKey"
    assert label_el["text"].strip() == _EXPECTED_LOGIN_ZH_CN["login.apiKey"]

    input_el = next((e for e in elements if e["tag"] == "input" and e["attrs"].get("id") == "apiKey"), None)
    assert input_el is not None
    assert input_el["attrs"].get("data-i18n-placeholder") == "login.placeholder"
    assert input_el["attrs"].get("placeholder") == _EXPECTED_LOGIN_ZH_CN["login.placeholder"]

    btn_text_el = next((e for e in elements if e["attrs"].get("id") == "buttonText"), None)
    assert btn_text_el is not None
    assert btn_text_el["attrs"].get("data-i18n") == "login.btn"
    assert btn_text_el["text"].strip() == _EXPECTED_LOGIN_ZH_CN["login.btn"]

    footer_el = next((e for e in elements if _has_class(e, "footer-text")), None)
    assert footer_el is not None
    assert footer_el["attrs"].get("data-i18n") == "login.footer"
    assert footer_el["text"].strip() == _EXPECTED_LOGIN_ZH_CN["login.footer"]

    theme_el = next((e for e in elements if e["attrs"].get("id") == "themeToggle"), None)
    assert theme_el is not None
    assert theme_el["attrs"].get("data-i18n-aria-label") == "login.toggleTheme"
    assert theme_el["attrs"].get("aria-label") == _EXPECTED_LOGIN_ZH_CN["login.toggleTheme"]


def test_login_html_font_awesome_matches_index_and_index_keeps_zh_cn():
    index_raw = _INDEX_HTML.read_text(encoding="utf-8")
    assert '<html lang="zh-CN"' in index_raw, "static/index.html 必须保持 <html lang='zh-CN'"

    def _fa_href(path: Path) -> str | None:
        for el in _parse_html_elements(path):
            if el["tag"] == "link" and el["attrs"].get("rel") == "stylesheet":
                href = el["attrs"].get("href", "")
                if "font-awesome" in href:
                    return href
        return None

    index_fa = _fa_href(_INDEX_HTML)
    login_fa = _fa_href(_LOGIN_HTML)
    assert index_fa and _FA_640_SNIPPET in index_fa, f"index.html 的 Font Awesome 链接异常: {index_fa!r}"
    assert login_fa == index_fa, f"login.html 与 index.html 的 Font Awesome CDN 不一致: {login_fa!r} != {index_fa!r}"


def test_login_module_script_has_no_chinese_no_innerhtml_t_and_all_keys_exist():
    script_body = _extract_login_module_script()

    assert re.search(
        r"import\s*\{[^}]*\bt\b[^}]*\}\s*from\s*['\"]\.\/app\/i18n\.js(?:\?[^'\"]*)?['\"]",
        script_body,
    ), "login.html 模块脚本未从 ./app/i18n.js 导入 t"
    assert re.search(
        r"import\s*\{[^}]*\binitI18n\b[^}]*\}\s*from\s*['\"]\.\/app\/i18n\.js(?:\?[^'\"]*)?['\"]",
        script_body,
    ), "login.html 模块脚本未从 ./app/i18n.js 导入 initI18n"
    assert re.search(
        r"import\s*\{[^}]*\bgetCurrentLanguage\b[^}]*\}\s*from\s*['\"]\.\/app\/i18n\.js(?:\?[^'\"]*)?['\"]",
        script_body,
    ), "login.html 模块脚本未从 ./app/i18n.js 导入 getCurrentLanguage"
    assert re.search(
        r"import\s*\{[^}]*\binitLanguageSwitcher\b[^}]*\}\s*from\s*['\"]\.\/app\/language-switcher\.js(?:\?[^'\"]*)?['\"]",
        script_body,
    ), "login.html 模块脚本未从 ./app/language-switcher.js 导入 initLanguageSwitcher"

    chinese = re.findall(r"[\u4e00-\u9fff]+", script_body)
    assert not chinese, f"login.html 的 <script type='module'> 仍残留硬编码中文: {chinese}"

    inner_html_assigns = re.findall(r"innerHTML\s*\+?=[^;]+", script_body)
    bad_inner_html = [stmt.strip() for stmt in inner_html_assigns if re.search(r"\bt\s*\(", stmt)]
    assert not bad_inner_html, f"login.html 不允许把 t() 拼进 innerHTML: {bad_inner_html}"

    login_html = _LOGIN_HTML.read_text(encoding="utf-8")
    html_refs = set(re.findall(r'data-i18n(?:-[a-z-]+)?="(login\.[^"]+)"', login_html))
    js_refs = set(re.findall(r"['\"](login\.[A-Za-z0-9_.-]+)['\"]", script_body))
    all_refs = html_refs | js_refs

    missing_from_login = sorted(set(_EXPECTED_LOGIN_ZH_CN) - all_refs)
    assert not missing_from_login, f"login.html 漏引用的 login.* 键: {missing_from_login}"

    blocks = _parse_i18n_blocks()
    missing_in_i18n = {
        lang: sorted(all_refs - {k for k, _ in items})
        for lang, items in blocks.items()
        if all_refs - {k for k, _ in items}
    }
    assert not missing_in_i18n, f"这些语言块缺少 login.html 引用的 login.* 键: {missing_in_i18n}"


@_needs_node
def test_language_switcher_and_login_module_script_pass_node_check(tmp_path):
    proc_switcher = subprocess.run(
        [_NODE, "--check", str(_SWITCHER_JS)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc_switcher.returncode == 0, f"language-switcher.js 语法错误:\n{proc_switcher.stderr}"

    script_body = _extract_login_module_script()
    login_mjs = tmp_path / "login_module.mjs"
    login_mjs.write_text(script_body, encoding="utf-8")
    proc_login = subprocess.run(
        [_NODE, "--check", str(login_mjs)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc_login.returncode == 0, f"login.html 模块脚本语法错误:\n{proc_login.stderr}"
