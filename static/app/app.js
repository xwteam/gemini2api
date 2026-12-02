/**
 * Gemini2API 管理面板 - 主应用入口
 */

import { initializeComponents } from './component-loader.js';
import { initThemeSwitcher } from './theme-switcher.js';
import { initAuth, apiCall, logout } from './auth.js';
import { showToast, formatNumber, getStatusBadge, maskString, copyToClipboard, showConfirm, formatDate } from './utils.js';
import { initUsageStats, loadUsageStats } from './usage-chart.js';
import { initLogs } from './logs.js';
import { initSettings, loadSettings } from './settings.js';
import { initApiKeys, loadApiKeys } from './api-keys.js';
import { initGems, loadAccountsThenGems } from './gems.js';
import { initAccessKeys, loadAccessKeys } from './access-keys.js';
import { initI18n, t } from './i18n.js';
import { initLanguageSwitcher } from './language-switcher.js';

let isAppInitialized = false;

const elements = {
    navItems: null,
    sections: null
};

function initElements() {
    elements.navItems = document.querySelectorAll('.nav-item');
    elements.sections = document.querySelectorAll('.section');
}

function initNavigation() {
    if (!elements.navItems || !elements.sections) return;

    elements.navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const sectionId = item.dataset.section;
            activateSection(sectionId);
        });
    });

    window.addEventListener('hashchange', () => {
        const sectionId = window.location.hash.slice(1) || 'dashboard';
        activateSection(sectionId, false);
    });

    const initialSectionId = window.location.hash.slice(1) || 'dashboard';
    activateSection(initialSectionId, false);
}

function activateSection(sectionId, updateHash = true) {
    elements.navItems.forEach(nav => {
        nav.classList.remove('active');
        if (nav.dataset.section === sectionId) {
            nav.classList.add('active');
        }
    });

    elements.sections.forEach(section => {
        section.classList.remove('active');
        if (section.id === sectionId) {
            section.classList.add('active');
        }
    });

    if (updateHash) {
        window.location.hash = sectionId;
    }

    loadSectionData(sectionId);
    window.scrollTo(0, 0);
}

async function loadSectionData(sectionId) {
    try {
        switch (sectionId) {
            case 'dashboard':
                await loadDashboard();
                break;
            case 'accounts':
                await loadAccounts();
                break;
            case 'usage-stats':
                await loadUsageStats();
                break;
            case 'logs':
                break;
            case 'settings':
                await loadSettings();
                break;
            case 'api-keys':
                await loadApiKeys();
                break;
            case 'access-keys':
                await loadAccessKeys();
                break;
            case 'gems':
                await loadAccountsThenGems();
                break;
            case 'playground':
                await ensurePlaygroundModels();
                break;
        }
    } catch (error) {
        console.error(`加载${sectionId}数据失败:`, error);
    }
}

// ============================================================================
// Dashboard
// ============================================================================

async function loadDashboard() {
    try {
        const data = await apiCall('GET', '/admin/status');
        const accounts = data.accounts || [];

        const activeCount = accounts.filter(a => a.status === 'active').length;
        const totalRequests = accounts.reduce((sum, a) => sum + (a.request_count || 0), 0);
        // 池级列表（与 /v1/models 同口径：ACTIVE 账号各自心跳报的网页真实名字的并集，按心跳顺序）。
        // 旧后端没有这个字段时退回各账号列表的并集。
        const modelsSet = new Set();
        const modelLists = Array.isArray(data.models) ? [data.models] : accounts.map(a => a.models);
        modelLists.forEach(list => {
            if (Array.isArray(list)) list.forEach(m => modelsSet.add(m));
        });

        setText('stat-total', formatNumber(accounts.length));
        setText('stat-active', formatNumber(activeCount));
        setText('stat-requests', formatNumber(totalRequests));
        setText('stat-models', formatNumber(modelsSet.size || accounts.reduce((s, a) => s + (a.models_count || 0), 0)));

        const strategyMap = { 'round-robin': t('settings.strategy.roundRobin'), 'least-used': t('settings.strategy.leastUsed'), 'failover': t('settings.strategy.failover') };
        setText('info-strategy', strategyMap[data.strategy] || data.strategy);
        setText('info-concurrent', data.max_concurrent_per_account || '-');
        setText('info-total-accounts', accounts.length);
        setText('info-active-accounts', activeCount);

        renderAccountStatusGrid(accounts);
        renderModelsList(modelsSet);
        updatePlaygroundModels(modelsSet);
        await loadSystemInfo();
        await loadQrCards();

        // Bind and auto-check update button (must be after DOM is loaded)
        const updateBtn = document.getElementById('checkUpdateBtn');
        if (updateBtn && !updateBtn._bound) {
            updateBtn._bound = true;
            updateBtn.addEventListener('click', handleCheckUpdate);
            checkForUpdate();
        }
    } catch (error) {
        console.error('加载仪表盘失败:', error);
    }
}

let uptimeInterval = null;

function startUptimeTimer(initialSeconds) {
    if (uptimeInterval) clearInterval(uptimeInterval);
    let seconds = initialSeconds;
    function update() {
        const d = Math.floor(seconds / 86400);
        const h = Math.floor((seconds % 86400) / 3600);
        const m = Math.floor((seconds % 3600) / 60);
        const s = seconds % 60;
        setText('uptime-display', d + t('time.days') + ' ' + h + t('time.hours') + ' ' + m + t('time.minutes') + ' ' + s + t('time.seconds'));
        seconds++;
    }
    update();
    uptimeInterval = setInterval(update, 1000);
}

async function loadSystemInfo() {
    try {
        const data = await apiCall('GET', '/admin/system-info');
        setText('sys-version', 'v' + data.version);
        setText('sys-ver-detail', 'v' + data.version);
        setText('sys-python', data.python_version);
        setText('sys-time', data.server_time);
        setText('sys-os', data.os);
        setText('sys-memory', data.memory_usage + ' MB / ' + data.memory_total + ' MB');
        setText('sys-cpu', data.cpu_percent + '%');
        setText('sys-mode', data.run_mode);
        setText('sys-pid', data.pid);
        if (data.uptime_seconds !== undefined) {
            startUptimeTimer(data.uptime_seconds);
        }
    } catch (error) {
        console.error('加载系统信息失败:', error);
    }
}

const QR_REMOTE_BASE = 'https://raw.githubusercontent.com/xwteam/gemini2api/main/api';

async function loadQrCards() {
    const container = document.getElementById('qrCardsContainer');
    if (!container) return;
    try {
        const resp = await fetch(`${QR_REMOTE_BASE}/qr-config.json`);
        if (!resp.ok) return;
        const config = await resp.json();
        // 安全：qr-config.json 来自第三方 GitHub 源（可被篡改/MITM），title/description/image
        // 一律转义后再拼入 innerHTML；image 仅取相对路径片段并 encodeURIComponent，
        // 同时对属性值用 escapeAttr 防止双引号逸出注入事件属性。
        container.innerHTML = (config.cards || []).map(card => `
            <div class="qr-card">
                <p class="qr-title">${escapeHtml(card.title)}</p>
                <img src="${QR_REMOTE_BASE}/${encodeURIComponent(String(card.image ?? ''))}" alt="${escapeAttr(card.title)}" class="qr-img" onclick="window.app.openLightbox(this.src)">
                <p class="qr-desc">${escapeHtml(card.description)}</p>
            </div>
        `).join('');
    } catch (e) {
        console.error('加载二维码配置失败:', e);
    }
}

function openLightbox(src) {
    const overlay = document.getElementById('lightboxOverlay');
    const img = document.getElementById('lightboxImage');
    if (overlay && img) {
        img.src = src;
        overlay.classList.add('active');
    }
}

function closeLightbox() {
    const overlay = document.getElementById('lightboxOverlay');
    if (overlay) overlay.classList.remove('active');
}

function initLightbox() {
    const overlay = document.getElementById('lightboxOverlay');
    const closeBtn = document.getElementById('lightboxClose');
    if (overlay) overlay.addEventListener('click', (e) => { if (e.target === overlay) closeLightbox(); });
    if (closeBtn) closeBtn.addEventListener('click', closeLightbox);
}

// 账号卡片上的健康提示（纯函数，无 DOM 依赖，可被 node 直接跑）。
// issue #11 的教训：status 只有连挂 3 次或撞 401/403 才会变 EXPIRED，所以 cookie 已经
// 死透的账号在面板上照样绿着 ACTIVE；Requests/Errors/Models 也都没有鉴别力。
// 这里把后端真正的健康位和连续失败数摆出来，"绿着但已经死了"一眼可见。
// 返回 null 表示没什么好说的（健康且无连续失败），此时卡片不加任何噪音。
function _accountHealthNote(account) {
    if (!account) return null;
    if (account.is_healthy === false) {
        // 后端说会话不健康，但状态还标着 active —— 这正是面板骗人的那一格
        return {
            cls: account.status === 'active' ? 'text-danger' : 'text-muted',
            text: account.status === 'active'
                ? t('accounts.healthMismatch')
                : t('accounts.sessionUnhealthy')
        };
    }
    const streak = Number(account.consecutive_failures) || 0;
    if (streak > 0) {
        return { cls: 'text-warning', text: `${t('accounts.consecutiveFailures')}: ${streak}` };
    }
    return null;
}

// 与后端 app/core/account_pool.EMPTY_STREAK_THRESHOLD 对齐：连续空到这个数才算真的坏了
const EMPTY_STREAK_THRESHOLD = 3;

// 空响应提示（纯函数）。上游 HTTP 200 却一个字都没吐的次数，过去被当成成功，
// 面板上 Errors 纹丝不动 —— "每次都吐空"的账号完全看不出来（issue #11）。
// 从没空过就返回 null，不给正常账号添噪音。
function _accountEmptyNote(account) {
    const total = Number(account?.empty_count) || 0;
    if (total <= 0) return null;
    const streak = Number(account.consecutive_empty) || 0;
    return {
        cls: streak >= EMPTY_STREAK_THRESHOLD ? 'text-danger' : 'text-warning',
        text: streak > 0 ? `${total} (${t('accounts.consecutiveNow')} ${streak})` : String(total)
    };
}

// 空响应渲染成一行 account-detail；无提示时返回空串。
function _accountEmptyRow(account) {
    const note = _accountEmptyNote(account);
    if (!note) return '';
    return `
            <div class="account-detail">
                <span class="label">${t('accounts.emptyResponses')}</span>
                <span class="value ${note.cls}">${escapeHtml(note.text)}</span>
            </div>`;
}

// 最近错误的展示文本：错误摘要 + 发生时间。
// release(success=True) 只清 consecutive_failures / consecutive_empty，从不清 last_error，
// 所以三周前撞过一次 503 的账号今天仍然稳定显示那行字。不带时间的话运维会照着这条陈年旧账
// 去查根因 —— 正是 issue #11 要根治的"面板说了一句没有鉴别力的话"。
// 后端 get_status() 已经导出 last_error_at，这里把它渲染出来。
function _accountLastErrorText(account) {
    const msg = escapeHtml(String(account?.last_error ?? ''));
    if (!account?.last_error_at) return msg;
    return `${msg} (${escapeHtml(formatDate(account.last_error_at))})`;
}

// 健康提示渲染成一行 account-detail；无提示时返回空串（不占位）。
// 注意：note.text 里可能拼进后端来的数字，统一走 escapeHtml。
function _accountHealthRow(account) {
    const note = _accountHealthNote(account);
    if (!note) return '';
    return `
            <div class="account-detail">
                <span class="label">${t('accounts.health')}</span>
                <span class="value ${note.cls}">${escapeHtml(note.text)}</span>
            </div>`;
}

// 「浏览器保活」小标签（纯函数）：cookie 由浏览器保活插件推送的账号，服务端不再主动轮换
// （浏览器和服务端共用同一个谷歌会话，两边各自轮换会互相把对方顶下线）。默认的服务端轮换
// 不加任何东西；老后端没有 keepalive_mode 字段同样不显示。前导空格把它和前面的行内元素隔开。
function _accountKeepaliveTag(account) {
    if (account?.keepalive_mode !== 'browser') return '';
    return ` <span class="badge badge-info keepalive-tag" title="${escapeAttr(t('accounts.keepaliveBrowserHint'))}">${escapeHtml(t('accounts.keepaliveBrowser'))}</span>`;
}

function renderAccountStatusGrid(accounts) {
    const container = document.getElementById('accountStatusGrid');
    if (!container) return;

    if (accounts.length === 0) {
        container.innerHTML = '<div class="empty-state"><i class="fas fa-server"></></div>';
        return;
    }

    // 安全：account.label 来自添加账号表单（后端逐字存储，无过滤），作为文本内容渲染前转义，防止存储型 XSS
    container.innerHTML = accounts.map(account => `
        <div class="provider-card">
            <div class="provider-card-header">
                <h4>${escapeHtml(account.label || account.id)}</h4>
                ${getStatusBadge(account.status)}${_accountKeepaliveTag(account)}
            </div>
            <div class="account-detail">
                <span class="label">${t('accounts.requests')}</span>
                <span class="value">${formatNumber(account.request_count || 0)}</span>
            </div>
            <div class="account-detail">
                <span class="label">${t('accounts.errors')}</span>
                <span class="value">${formatNumber(account.error_count || 0)}</span>
            </div>
            <div class="account-detail">
                <span class="label">${t('accounts.concurrency')}</span>
                <span class="value">${account.active_requests || 0}</span>
            </div>
            <div class="account-detail">
                <span class="label">${t('accounts.models')}</span>
                <span class="value">${account.models_count || 0}</span>
            </div>
            <div class="account-detail">
                <span class="label">${t('accounts.lastSuccess')}</span>
                <span class="value">${escapeHtml(formatDate(account.last_success_at))}</span>
            </div>${_accountHealthRow(account)}${_accountEmptyRow(account)}
        </div>
    `).join('');
}

function renderModelsList(modelsSet) {
    const container = document.getElementById('modelsList');
    if (!container) return;

    // 不排序：按心跳顺序（与网页上的模型菜单一致）
    const models = Array.from(modelsSet);
    if (models.length === 0) {
        container.innerHTML = `<span class="text-muted">${t('accounts.noModels')}</span>`;
        return;
    }

    // 安全：不再把 model 拼进 onclick 单引号 JS 字符串（escapeHtml 不转义单引号，无法防逸出），
    // 改用 data-model 属性 + addEventListener，model 经 escapeAttr/escapeHtml 转义后写入
    container.innerHTML = models.map(model => `
        <span class="model-tag" data-model="${escapeAttr(model)}">
            <i class="fas fa-cube"></i> ${escapeHtml(model)}
        </span>
    `).join('');
    container.querySelectorAll('.model-tag').forEach(tag => {
        tag.addEventListener('click', () => copyModel(tag.dataset.model));
    });
}

function updatePlaygroundModels(modelsSet) {
    const select = document.getElementById('pg-model');
    if (!select) return;

    const models = Array.from(modelsSet);
    if (models.length === 0) {
        select.innerHTML = `<option value="">${t('accounts.noModels')}</option>`;
        return;
    }

    // 仪表盘每次刷新都会重填列表：记住当前选中的模型，还在列表里就选回去（否则回到第一个）
    const previous = select.value;
    // 安全：model 转义后再拼入 option 的 value 属性与文本内容，防止属性逸出/标签注入
    select.innerHTML = models.map(model =>
        `<option value="${escapeAttr(model)}">${escapeHtml(model)}</option>`
    ).join('');
    if (previous && models.includes(previous)) select.value = previous;
}

// 直接打开 / 刷新「模型测试」页（#playground）时仪表盘没加载过，下拉框会一直停在「加载中...」。
// 只在下拉框还没有真实选项时拉一次 /admin/status（与仪表盘同口径：池级 models，旧后端退回各账号
// 列表的并集）；已经有列表就不动，切回来不会把选中的模型重置掉。
async function ensurePlaygroundModels() {
    const select = document.getElementById('pg-model');
    if (!select || select.querySelector('option[value]:not([value=""])')) return;
    let data;
    try {
        data = await apiCall('GET', '/admin/status');
    } catch (error) {
        // 拉取失败别让下拉框永远停在「加载中...」：换成「无可用模型」，下次切回本页会再试
        updatePlaygroundModels(new Set());
        throw error;
    }
    const modelsSet = new Set();
    const modelLists = Array.isArray(data.models) ? [data.models] : (data.accounts || []).map(a => a.models);
    modelLists.forEach(list => {
        if (Array.isArray(list)) list.forEach(m => modelsSet.add(m));
    });
    updatePlaygroundModels(modelsSet);
}

// ============================================================================
// Accounts
// ============================================================================

// 模型熔断横幅（v1.6.46 规格 C.7 / I.14）：任一模型族 open / half_open、且熔断开关开着时，
// 在账号页顶部提示一行。open 显示绝对时间（loadAccounts 不轮询，倒计时只是打开页面那一刻的
// 快照）；half_open 单独一句（此时没有剩余时间可说）；MODEL_BREAKER_ENABLED=false 时谷歌照常调、
// 不绕开，所以不显示。族名、last_reason 都来自后端，照样转义。
function _modelBreakerBanner(breakers) {
    if (!breakers || typeof breakers !== 'object') return '';
    const lines = [];
    for (const [family, b] of Object.entries(breakers)) {
        if (!b || b.enabled === false) continue;
        let text;
        if (b.state === 'open') {
            text = t('accounts.breakerOpen')
                .replace('{family}', () => family)
                .replace('{time}', () => formatDate(b.retry_at));
        } else if (b.state === 'half_open') {
            text = t('accounts.breakerHalfOpen').replace('{family}', () => family);
            if (b.probe_in_flight) text += ` (${t('accounts.breakerProbing')})`;
        } else {
            continue;
        }
        const reason = b.last_reason
            ? `<div class="breaker-reason">${escapeHtml(t('accounts.breakerLastReason'))}: ${escapeHtml(String(b.last_reason))}</div>`
            : '';
        lines.push(`<div class="breaker-line"><div>${escapeHtml(text)}</div>${reason}</div>`);
    }
    if (!lines.length) return '';
    return `<div class="breaker-banner" role="status"><i class="fas fa-exclamation-triangle"></i><div>${lines.join('')}</div></div>`;
}

async function loadAccounts() {
    try {
        const data = await apiCall('GET', '/admin/accounts');
        const accounts = data.accounts || [];

        // 熔断横幅读的就是这个端点的 model_breakers（/admin/status 与 /admin/accounts 共用同一份）
        const breakerBanner = document.getElementById('modelBreakerBanner');
        if (breakerBanner) breakerBanner.innerHTML = _modelBreakerBanner(data.model_breakers);

        const container = document.getElementById('accountsList');
        if (!container) return;

        if (accounts.length === 0) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-users"></i>
                    <p>暂无账号</p>
                    <button class="btn btn-primary" onclick="window.app.openAddAccountModal()">
                        <i class="fas fa-plus"></i> ${t('accounts.noAccounts')}
                    </button>
                </div>`;
            return;
        }

        // 安全：account.label 用户可控且持久化；id/label 既作为文本（escapeHtml）也进入按钮的
        // data-* 属性（escapeAttr）。关键修复：原 onclick 把 label 拼进单引号 JS 字符串，
        // escapeHtml 不转义单引号无法防逸出，故改为 data-account-id/data-account-label +
        // addEventListener，使用户数据不再出现在属性内的 JS 字符串字面量里。
        container.innerHTML = accounts.map(account => {
            const idEsc = escapeAttr(account.id);
            const labelEsc = escapeAttr(account.label || '');
            return `
            <div class="account-card">
                <div class="account-card-header">
                    <div>
                        <h4>${escapeHtml(account.label || t('accounts.unnamed'))}</h4>
                        <span class="text-muted">ID: ${escapeHtml(String(account.id ?? ''))}</span>${_accountKeepaliveTag(account)}
                    </div>
                    ${getStatusBadge(account.status)}
                </div>
                <div class="account-detail">
                    <span class="label">PSID</span>
                    <span class="value">${escapeHtml(maskString(account.psid || '', 12))}</span>
                </div>
                <div class="account-detail">
                    <span class="label">${t('accounts.requests')}</span>
                    <span class="value">${formatNumber(account.request_count || 0)}</span>
                </div>
                <div class="account-detail">
                    <span class="label">${t('accounts.errors')}</span>
                    <span class="value">${formatNumber(account.error_count || 0)}</span>
                </div>
                <div class="account-detail">
                    <span class="label">${t('accounts.models')}</span>
                    <span class="value">${Array.isArray(account.models) && account.models.length
                        ? escapeHtml(account.models.join(', '))
                        : (account.models_count || 0)}</span>
                </div>
                <div class="account-detail">
                    <span class="label">${t('accounts.lastSuccess')}</span>
                    <span class="value">${escapeHtml(formatDate(account.last_success_at))}</span>
                </div>
    ${_accountHealthRow(account)}${_accountEmptyRow(account)}
                ${account.last_error ? `
                <div class="account-detail">
                    <span class="label">${t('accounts.lastError')}</span>
                    <span class="value text-muted">${_accountLastErrorText(account)}</span>
                </div>` : ''}
                <div class="account-actions">
                    <button class="btn btn-sm btn-outline acc-check-btn" data-account-id="${idEsc}">
                        <i class="fas fa-heartbeat"></i> ${t('accounts.check')}
                    </button>
                    <button class="btn btn-sm btn-outline acc-cookie-btn" data-account-id="${idEsc}" data-account-label="${labelEsc}">
                        <i class="fas fa-cookie-bite"></i> ${t('accounts.updateCookie')}
                    </button>
                    <button class="btn btn-sm btn-outline acc-edit-label-btn" data-account-id="${idEsc}" data-account-label="${labelEsc}">
                        <i class="fas fa-pen"></i> ${escapeHtml(t('accounts.editLabel'))}
                    </button>
                    <button class="btn btn-sm btn-danger acc-remove-btn" data-account-id="${idEsc}">
                        <i class="fas fa-trash"></i> ${t('accounts.delete')}
                    </button>
                </div>
            </div>
        `;
        }).join('');

        // 通过 dataset 取回原始（已解码）值绑定事件，避免用户数据出现在 inline JS 字符串里
        container.querySelectorAll('.acc-check-btn').forEach(btn => {
            btn.addEventListener('click', () => checkAccount(btn.dataset.accountId));
        });
        container.querySelectorAll('.acc-cookie-btn').forEach(btn => {
            btn.addEventListener('click', () => openUpdateCookieModal(btn.dataset.accountId, btn.dataset.accountLabel || ''));
        });
        container.querySelectorAll('.acc-edit-label-btn').forEach(btn => {
            btn.addEventListener('click', () => openEditLabelModal(btn.dataset.accountId, btn.dataset.accountLabel || ''));
        });
        container.querySelectorAll('.acc-remove-btn').forEach(btn => {
            btn.addEventListener('click', () => removeAccount(btn.dataset.accountId));
        });
    } catch (error) {
        console.error('加载账号列表失败:', error);
    }
}

async function checkAccount(accountId) {
    try {
        showToast(t('accounts.checking'), 'info');
        const result = await apiCall('GET', `/admin/accounts/${accountId}/check`);
        const msg = result.valid ? '账号有效' : '账号无效';
        showToast(`${msg} | 模型: ${result.models_count || 0}`, result.valid ? 'success' : 'error');
        await loadAccounts();
        await loadDashboard();
    } catch (error) {
        showToast(`${t('accounts.checkFailed')}: ${error.message}`, 'error');
    }
}

async function removeAccount(accountId) {
    const confirmed = await showConfirm({
        title: t('confirm.delete.title'),
        message: t('confirm.delete.message'),
        confirmText: t('confirm.delete.btn'),
        cancelText: t('confirm.cancel'),
        type: 'danger'
    });
    if (!confirmed) return;

    try {
        showToast(t('accounts.deleting'), 'info');
        await apiCall('DELETE', `/admin/accounts/${accountId}`);
        showToast(t('accounts.deleted'), 'success');
        await loadAccounts();
        await loadDashboard();
    } catch (error) {
        showToast(`${t('accounts.deleteFailed')}: ${error.message}`, 'error');
    }
}

function openAddAccountModal() {
    const modal = document.getElementById('addAccountModal');
    if (modal) modal.classList.add('active');
}

function closeAddAccountModal() {
    const modal = document.getElementById('addAccountModal');
    if (modal) {
        modal.classList.remove('active');
        const inputs = modal.querySelectorAll('input, textarea');
        inputs.forEach(input => { input.value = ''; });
    }
}

async function submitAddAccount() {
    const header = document.getElementById('add-cookie-header')?.value.trim() || '';
    const psid = document.getElementById('add-psid')?.value.trim() || '';
    const psidts = document.getElementById('add-psidts')?.value.trim() || '';
    const label = document.getElementById('add-label')?.value.trim() || '';

    let payload;
    if (header) {
        if (!_cookieFromHeader(header, '__Secure-1PSID')) {
            showToast(t('accounts.fullCookieNoPsid'), 'warning');
            return;
        }
        payload = { cookie_header: header, label };
        if (psid) payload.psid = psid;
        if (psidts) payload.psidts = psidts;
    } else {
        if (!psid) {
            showToast(t('accounts.needPsid'), 'warning');
            return;
        }
        payload = { psid, psidts, label };
    }

    try {
        showToast(t('accounts.adding'), 'info');
        await apiCall('POST', '/admin/accounts', payload);
        showToast(t('accounts.added'), 'success');
        closeAddAccountModal();
        await loadAccounts();
        await loadDashboard();
    } catch (error) {
        showToast(`${t('accounts.addFailed')}: ${error.message}`, 'error');
    }
}

// ============================================================================
// Update Cookie Modal
// ============================================================================

let updateCookieAccountId = null;

function openUpdateCookieModal(accountId, label) {
    updateCookieAccountId = accountId;
    const modal = document.getElementById('updateCookieModal');
    const title = document.getElementById('updateCookieTitle');
    if (title) title.textContent = `更新 Cookie - ${label || accountId}`;
    if (modal) modal.classList.add('active');
}

function closeUpdateCookieModal() {
    const modal = document.getElementById('updateCookieModal');
    if (modal) {
        modal.classList.remove('active');
        const inputs = modal.querySelectorAll('input, textarea');
        inputs.forEach(input => { input.value = ''; });
    }
    updateCookieAccountId = null;
}

// 从粘贴的整段 Cookie 请求头里取某个名字的值（同名取第一个）。服务端会按同一口径再解析一遍整段、
// 并核对 psid / psidts 与其中的 __Secure-1PSID / __Secure-1PSIDTS 一致。
function _cookieFromHeader(header, name) {
    const text = header.replace(/^\s*cookie:\s*/i, '');
    for (const part of text.split(/[;\r\n]+/)) {
        const idx = part.indexOf('=');
        if (idx <= 0) continue;
        if (part.slice(0, idx).trim() === name) return part.slice(idx + 1).trim();
    }
    return '';
}

async function submitUpdateCookie() {
    const header = document.getElementById('update-cookie-header')?.value.trim() || '';
    let psid = document.getElementById('update-psid')?.value.trim() || '';
    let psidts = document.getElementById('update-psidts')?.value.trim() || '';
    const extra = {};

    if (header) {
        // 谷歌 11-20 改版后要整段 Cookie（含 OSID）：psid / psidts 一律以整段里的为准
        psid = _cookieFromHeader(header, '__Secure-1PSID');
        psidts = _cookieFromHeader(header, '__Secure-1PSIDTS');
        if (!psid) {
            showToast(t('accounts.fullCookieNoPsid'), 'warning');
            return;
        }
        extra.cookie_header = header;
    }

    if (!psid) {
        showToast(t('accounts.needPsid'), 'warning');
        return;
    }

    if (!updateCookieAccountId) {
        showToast('未选择账号', 'error');
        return;
    }

    try {
        showToast('正在更新 Cookie...', 'info');
        await apiCall('PUT', `/admin/accounts/${updateCookieAccountId}/cookies`, { psid, psidts, ...extra });
        showToast('Cookie 更新成功', 'success');
        closeUpdateCookieModal();
        await loadAccounts();
        await loadDashboard();
    } catch (error) {
        showToast(`更新失败: ${error.message}`, 'error');
    }
}

// ============================================================================
// Edit Label Modal
// ============================================================================

let editLabelAccountId = null;

function openEditLabelModal(accountId, label) {
    editLabelAccountId = accountId;
    const modal = document.getElementById('editLabelModal');
    const title = document.getElementById('editLabelTitle');
    const input = document.getElementById('edit-label-input');
    if (title) title.textContent = `${t('accounts.editLabel')} - ${label || accountId}`;
    if (input) input.value = label || '';
    if (modal) modal.classList.add('active');
    if (input) {
        input.focus();
        input.select();
    }
}

function closeEditLabelModal() {
    const modal = document.getElementById('editLabelModal');
    if (modal) {
        modal.classList.remove('active');
        const inputs = modal.querySelectorAll('input');
        inputs.forEach(input => { input.value = ''; });
    }
    editLabelAccountId = null;
}

async function submitEditLabel() {
    if (!editLabelAccountId) return;
    const raw = document.getElementById('edit-label-input')?.value ?? '';
    const trimmed = raw.trim();

    if (trimmed.length < 1) {
        showToast(t('accounts.labelRequired'), 'warning');
        return;
    }
    if ([...trimmed].length > 64) {
        showToast(t('accounts.labelTooLong'), 'warning');
        return;
    }
    if (/[\x00-\x1f\x7f]/.test(trimmed)) {
        showToast(t('accounts.labelInvalidChars'), 'warning');
        return;
    }

    try {
        showToast(t('accounts.updatingLabel'), 'info');
        await apiCall('PATCH', `/admin/accounts/${editLabelAccountId}`, { label: trimmed });
        showToast(t('accounts.labelUpdated'), 'success');
        closeEditLabelModal();
        await loadAccounts();
        await loadDashboard();
    } catch (error) {
        showToast(`${t('accounts.labelUpdateFailed')}: ${error.message}`, 'error');
    }
}

// ============================================================================
// Playground
// ============================================================================

let _pgConversationId = '';
let _pgMessages = [];
let _pgImages = [];  // 待发送的图片 [{dataUrl, name}]

// 与后端 app/utils/tools.py 对齐，用于生图等待态 UI
const _PG_IMAGE_INTENT_PATTERNS = [
    '画一', '画个', '画张', '画幅', '画副', '帮我画', '给我画', '画图', '画一张', '画一幅',
    '画个图', '画张图', '画幅图', '画一只', '画只', '画头', '画条',
    '生成图片', '生成一张图', '生成图像', '生成一幅', '生成一张照片', '生成张图', '生成个图',
    '生成海报', '生成插画', '生成一张海报',
    '做一张图', '做个图', '做张图', '做一张海报', '做个海报', '做张海报', '做一张照片',
    '设计一张海报', '设计海报', '设计一张图', '设计张海报', '设计个海报', '设计一幅',
    '画一张海报', '画张海报', '画个海报', '画海报',
    '绘制', '绘一', '画出', '出一张图', '出张图', 'p一张', 'p个图', '做幅',
    '一张海报', '张海报', '幅海报', '来张图', '来一张图', '来个图',
    'draw a', 'draw an', 'draw me', 'generate an image', 'generate a picture',
    'generate an picture', 'generate a poster', 'create an image', 'create a picture',
    'create a photo', 'create a poster', 'design a poster', 'make an image',
    'make a picture', 'make a poster', 'an image of', 'a picture of', 'a photo of',
    'a poster of', 'image of a', 'picture of a', 'poster of',
];
const _PG_IMG_NOUNS = ['图', '图片', '图像', '海报', '插画', '照片', '壁纸', 'logo', '头像', '封面',
    'image', 'picture', 'poster', 'photo', 'drawing', 'illustration', 'wallpaper', 'avatar'];
const _PG_IMG_VERBS = ['画', '生成', '绘', '做', '设计', '出', '整', '来', '搞', '弄', '制作', '帮我', '给我',
    '想要', '要', '想', '需要', '求', '来一', '来个', '来张',
    'draw', 'generate', 'create', 'make', 'design', 'render', 'want', 'need'];

function _pgIsImageGenerationIntent(text) {
    if (!text) return false;
    const low = text.toLowerCase();
    return _PG_IMAGE_INTENT_PATTERNS.some((p) => low.includes(p));
}

function _pgMaybeImageGenerationIntent(text) {
    if (!text) return false;
    if (_pgIsImageGenerationIntent(text)) return true;
    const low = text.toLowerCase();
    return _PG_IMG_NOUNS.some((n) => low.includes(n)) && _PG_IMG_VERBS.some((v) => low.includes(v));
}

function _pgShowGeneratingWait(aiMsg, aiBubble, chatContainer) {
    aiMsg.classList.add('pg-generating');
    aiBubble.setAttribute('role', 'status');
    aiBubble.setAttribute('aria-live', 'polite');
    aiBubble.setAttribute('aria-busy', 'true');
    aiBubble.innerHTML = `
        <span class="pg-wait-text">${escapeHtml(t('playground.generatingImage'))}</span>
        <span class="pg-wait-hint">${escapeHtml(t('playground.generatingHint'))}</span>
        <span class="pg-wait-pulse" aria-hidden="true"></span>
    `;
    chatContainer.scrollTop = chatContainer.scrollHeight;
}

function _pgClearGeneratingState(aiMsg, aiBubble) {
    aiMsg.classList.remove('pg-generating');
    aiBubble.removeAttribute('aria-busy');
    aiBubble.removeAttribute('aria-live');
    aiBubble.removeAttribute('role');
}

function _pgShowStillWorking(aiBubble) {
    const textEl = aiBubble.querySelector('.pg-wait-text');
    if (textEl) textEl.textContent = t('playground.stillWorking');
}

function _pgFormatPlaygroundError(error, status) {
    const raw = (error?.message || '').toLowerCase();
    const statusHint = status ? String(status) : '';
    if (raw.includes('network') || raw.includes('failed to fetch') ||
        raw.includes('520') || raw.includes('502') || raw.includes('504') ||
        statusHint === '520' || statusHint === '502' || statusHint === '504') {
        return t('playground.networkError');
    }
    if (error?.message) {
        return `${t('playground.requestFailed')}: ${error.message}`;
    }
    return `${t('playground.requestFailed')} (${status || 'unknown'})`;
}

// SSE 帧分类（纯函数，无 DOM 依赖，可被 node 直接跑）。
// 后端出错时发的是顶层 {"error":{message,type,code}} 帧（app/routers/openai.py::_err_chunk），
// 它没有 choices —— 旧代码只读 chunk.choices[0].delta，于是 503/529/500/400 全部被静默吃掉，
// 最后一律渲染成"无响应内容"，真实原因彻底丢失（issue #11）。
function _pgClassifyChunk(chunk) {
    if (chunk && typeof chunk === 'object' && chunk.error && typeof chunk.error === 'object') {
        return {
            kind: 'error',
            message: chunk.error.message == null ? '' : String(chunk.error.message),
            // responses/gemini/claude 路由的 error 帧没有 code，必须容忍 undefined/null
            code: chunk.error.code == null ? null : chunk.error.code
        };
    }
    const delta = chunk?.choices?.[0]?.delta;
    return {
        kind: 'delta',
        role: delta?.role || '',
        content: delta?.content || '',
        reasoning: delta?.reasoning_content || '',
        toolCalls: delta?.tool_calls || null
    };
}

// error 帧 → 给用户看的一行文本（纯函数）。
// message 是上游 str(exc) 原文，完全不可信：这里只做长度钳制与空白折叠，
// 转义由调用方用 textContent 承担（绝不进 innerHTML，更不能进 _pgRenderContent —— 后者会把
// 文本里的图片 URL 还原成 <img>）。
const _PG_ERR_MAX = 500;
function _pgFormatStreamError(err) {
    const raw = String(err?.message ?? '').replace(/\s+/g, ' ').trim();
    const msg = raw.length > _PG_ERR_MAX ? `${raw.slice(0, _PG_ERR_MAX)}…` : raw;
    const head = err?.code == null
        ? t('playground.gatewayError')
        : `${t('playground.gatewayError')} (${err.code})`;
    return msg ? `${head}: ${msg}` : head;
}

// 流收尾后决定气泡最终呈现（纯函数）。四种结果：
//   'error'         —— 出错且一个字都没流出来：整条替换成错误文本
//   'partial-error' —— 已经流出内容后才出错：保留已收到的内容，错误追加在末尾（绝不抹掉）
//   'empty'         —— 无内容也无错误：合法空响应（只有思考链 / 占位被过滤 / 上游 200 空体），
//                      沿用"无响应内容"，不伪造错误
//   'content'       —— 正常
function _pgStreamOutcome(content, streamError) {
    if (streamError) {
        return {
            mode: content ? 'partial-error' : 'error',
            content: content || '',
            errorText: _pgFormatStreamError(streamError)
        };
    }
    if (!content) return { mode: 'empty', content: '', errorText: '' };
    return { mode: 'content', content, errorText: '' };
}

// 上游错误文本一律走 textContent 构建 DOM，天然免疫注入；不用 innerHTML 模板串，
// 免得日后有人顺手把 message 挪进属性上下文（escapeHtml 不转义引号）。
function _pgErrorSpan(text) {
    const span = document.createElement('span');
    span.className = 'text-danger';
    span.textContent = text;
    return span;
}

function _pgSetSendBusy(busy) {
    const pgSend = document.getElementById('pg-send');
    if (!pgSend) return;
    pgSend.disabled = busy;
    if (busy) pgSend.setAttribute('aria-busy', 'true');
    else pgSend.removeAttribute('aria-busy');
}

// 模型测试页的思考档位：none / low / medium / high 原样发出；'default' = 不传档位参数（返回 null），
// 其余（含空值）回出厂默认档 low。
function _pgThinkingEffort(value) {
    const levels = ['none', 'low', 'medium', 'high'];
    const v = String(value ?? '').trim().toLowerCase();
    if (v === 'default') return null;
    return levels.includes(v) ? v : 'low';
}

// 模型测试页发给 /v1/chat/completions 的请求体。选了低 / 中 / 高时 reasoning_effort 显式带上：
// 服务端只有客户端明确要了思考才回传思考内容（按默认档替客户端开的思考不回传），
// 不带的话测试页就看不到思考过程，也和下拉框里选的档位对不上。
// 选「按默认档」时**不带** reasoning_effort：与普通不传参的客户端走同一条路，测出的就是
// 设置页「默认思考档位」（含 off）在生产上的真实速度，思考内容按规定不回传。
function _pgBuildChatRequest(model, messages, conversationId, thinkingLevel) {
    const body = {
        model: model || 'gemini-flash',
        messages: [...messages],
        stream: true
    };
    if (conversationId) {
        body.conversation_id = conversationId;
    }
    const effort = _pgThinkingEffort(thinkingLevel);
    if (effort) {
        body.reasoning_effort = effort;
    }
    return body;
}

async function sendPlaygroundRequest() {
    const pgSend = document.getElementById('pg-send');
    if (pgSend?.disabled) return;

    const message = document.getElementById('pg-message')?.value.trim();
    const model = document.getElementById('pg-model')?.value;
    const chatContainer = document.getElementById('pg-chat');

    if (!message && _pgImages.length === 0) {
        showToast(t('playground.emptyMessage'), 'warning');
        return;
    }

    const placeholder = chatContainer?.querySelector('.chat-placeholder');
    if (placeholder) placeholder.remove();

    const isImageGen = _pgMaybeImageGenerationIntent(message);

    // 组装多模态 content：有图片时用数组格式，纯文本保持字符串
    let userContent;
    if (_pgImages.length > 0) {
        userContent = [];
        if (message) userContent.push({ type: 'text', text: message });
        for (const img of _pgImages) {
            userContent.push({ type: 'image_url', image_url: { url: img.dataUrl } });
        }
    } else {
        userContent = message;
    }
    _pgMessages.push({ role: 'user', content: userContent });

    const imgHtml = _pgImages.map(img => `<img src="${img.dataUrl}" class="chat-img" alt="${escapeHtml(img.name)}">`).join('');
    const userMsg = document.createElement('div');
    userMsg.className = 'chat-message user';
    userMsg.innerHTML = `
        <div class="chat-avatar"><i class="fas fa-user"></i></div>
        <div class="chat-bubble">${escapeHtml(message)}${imgHtml}</div>
    `;
    chatContainer.appendChild(userMsg);

    const aiMsg = document.createElement('div');
    aiMsg.className = 'chat-message assistant';
    aiMsg.innerHTML = `
        <div class="chat-avatar"><i class="fas fa-microchip"></i></div>
        <div class="chat-content"><div class="chat-bubble"><span class="typing-cursor"></span></div></div>
    `;
    chatContainer.appendChild(aiMsg);
    const aiBubble = aiMsg.querySelector('.chat-bubble');
    chatContainer.scrollTop = chatContainer.scrollHeight;

    if (isImageGen) {
        _pgShowGeneratingWait(aiMsg, aiBubble, chatContainer);
    }

    document.getElementById('pg-message').value = '';
    _pgImages = [];
    _renderPgImagePreview();
    _pgSetSendBusy(true);

    const token = localStorage.getItem('gemini2api_token');
    const thinkingLevel = document.getElementById('pg-thinking-level')?.value;
    const reqBody = _pgBuildChatRequest(
        model, _pgMessages, _pgConversationId,
        thinkingLevel
    );

    const formatPgDuration = (ms) => (
        ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(Math.max(0, ms))}ms`
    );
    const isNoThinking = _pgThinkingEffort(thinkingLevel) === 'none';
    const t0 = performance.now();
    let firstVisibleAt = null;
    let firstTextAt = null;
    let hadReasoning = false;
    let lastContent = '';
    let waitTimerId = null;

    const stopWaitTimer = () => {
        if (waitTimerId !== null) {
            clearInterval(waitTimerId);
            waitTimerId = null;
        }
    };

    if (!isImageGen) {
        const waitKey = isNoThinking ? 'playground.waitingReply' : 'playground.thinkingWait';
        const waitSpan = document.createElement('span');
        waitSpan.className = 'pg-wait-timer';
        const cursorSpan = document.createElement('span');
        cursorSpan.className = 'typing-cursor';
        let lastSec = -1;
        const updateWaitText = () => {
            const sec = Math.floor(Math.max(0, (performance.now() - t0) / 1000));
            if (sec === lastSec) return;
            lastSec = sec;
            waitSpan.textContent = t(waitKey).replace('{sec}', () => String(sec));
        };
        updateWaitText();
        aiBubble.textContent = '';
        aiBubble.appendChild(waitSpan);
        aiBubble.appendChild(cursorSpan);
        waitTimerId = setInterval(() => {
            if (!waitSpan.isConnected) {
                stopWaitTimer();
                return;
            }
            updateWaitText();
        }, 250);
    }

    aiMsg._pgTiming = {
        onReasoning() {
            hadReasoning = true;
            if (firstVisibleAt === null) {
                firstVisibleAt = performance.now();
            }
        },
        onText(curContent) {
            const now = performance.now();
            if (firstVisibleAt === null) firstVisibleAt = now;
            if (firstTextAt === null) {
                firstTextAt = now;
                stopWaitTimer();
            }
            if (curContent) lastContent = curContent;
        },
        stopTimer: stopWaitTimer,
        renderMetrics() {
            stopWaitTimer();
            if (aiMsg.isConnected === false) return;
            const tEnd = performance.now();
            const parts = [];
            if (!isImageGen && (hadReasoning || !isNoThinking) && firstTextAt !== null) {
                parts.push(t('playground.metrics.thinking').replace('{time}', () => formatPgDuration(firstTextAt - t0)));
            }
            if (firstVisibleAt !== null) {
                parts.push(t('playground.metrics.ttft').replace('{time}', () => formatPgDuration(firstVisibleAt - t0)));
            }
            if (firstTextAt !== null) {
                const genSec = (tEnd - firstTextAt) / 1000;
                if (genSec >= 0.05 && lastContent) {
                    const chars = Array.from(lastContent).length;
                    if (chars > 0) {
                        const rate = (chars / genSec).toFixed(1);
                        parts.push(t('playground.metrics.speed').replace('{rate}', () => rate));
                    }
                }
            }
            parts.push(t('playground.metrics.total').replace('{time}', () => formatPgDuration(tEnd - t0)));

            const metricsEl = document.createElement('div');
            metricsEl.className = 'pg-metrics';
            metricsEl.title = t('playground.metrics.tooltip');
            metricsEl.textContent = parts.join(' · ');
            aiBubble.parentNode?.appendChild(metricsEl);
            if (chatContainer) chatContainer.scrollTop = chatContainer.scrollHeight;
        }
    };

    try {
        const resp = await fetch('/admin/playground/chat/completions', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${token}`
            },
            body: JSON.stringify(reqBody)
        });

        if (!resp.ok) {
            _pgMessages.pop();
            const err = await resp.json().catch(() => null);
            const msg = err?.error?.message || _pgFormatPlaygroundError(null, resp.status);
            _pgClearGeneratingState(aiMsg, aiBubble);
            aiBubble.innerHTML = `<span class="text-danger">${escapeHtml(msg)}</span>`;
            return;
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let content = '';
        let gotContent = false;
        let streamError = null;
        let reasoningBody = null;
        const ensureReasoningBlock = () => {
            aiMsg._pgTiming?.onReasoning();
            if (reasoningBody) return reasoningBody;
            const det = document.createElement('details');
            det.className = 'pg-reasoning';
            det.open = true;
            const summary = document.createElement('summary');
            summary.textContent = t('playground.reasoningTitle');
            const body = document.createElement('div');
            body.className = 'pg-reasoning-body';
            det.appendChild(summary);
            det.appendChild(body);
            aiBubble.parentNode.insertBefore(det, aiBubble);   // .chat-content column: reasoning ABOVE the answer bubble
            reasoningBody = body;
            return reasoningBody;
        };

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();

            for (const rawLine of lines) {
                const line = rawLine.replace(/\r$/, '');
                if (line.startsWith(':')) {
                    if (isImageGen && !gotContent) _pgShowStillWorking(aiBubble);
                    continue;
                }
                if (!line.startsWith('data: ')) continue;
                const data = line.slice(6).trim();
                if (data === '[DONE]') break;
                try {
                    const chunk = JSON.parse(data);
                    const info = _pgClassifyChunk(chunk);
                    if (info.kind === 'error') {
                        // 记下来，但不中断循环：错误帧后面紧跟 [DONE]，收尾时统一渲染，
                        // 这样已经流出的内容也能原样保住。
                        streamError = info;
                        continue;
                    }
                    if (info.role && !info.content && isImageGen && !gotContent) {
                        _pgShowStillWorking(aiBubble);
                        continue;
                    }
                    const piece = info.content;
                    if (piece) {
                        gotContent = true;
                        _pgClearGeneratingState(aiMsg, aiBubble);
                        content += piece;
                        aiBubble.textContent = content;
                        aiMsg._pgTiming?.onText(content);
                        chatContainer.scrollTop = chatContainer.scrollHeight;
                    }
                    const rPiece = info.reasoning;
                    if (rPiece) {
                        const rb = ensureReasoningBlock();
                        rb.textContent += rPiece;
                        chatContainer.scrollTop = chatContainer.scrollHeight;
                    }
                } catch {}
            }
        }

        const outcome = _pgStreamOutcome(content, streamError);
        _pgClearGeneratingState(aiMsg, aiBubble);
        if (outcome.mode === 'error') {
            // 一个字都没收到：这一轮没有助手回复，把用户消息弹回去（与 !resp.ok / catch 分支一致），
            // 否则下一轮会重复发送一条没有应答的孤儿消息。
            _pgMessages.pop();
            aiBubble.textContent = '';
            aiBubble.appendChild(_pgErrorSpan(outcome.errorText));
        } else if (outcome.mode === 'partial-error') {
            // 已收到的内容照常渲染，错误只做追加 —— 绝不把用户已经看到的正文抹掉
            aiBubble.innerHTML = _pgRenderContent(outcome.content);
            aiBubble.appendChild(document.createElement('br'));
            aiBubble.appendChild(_pgErrorSpan(outcome.errorText));
            chatContainer.scrollTop = chatContainer.scrollHeight;
            _pgMessages.push({ role: 'assistant', content: outcome.content });
        } else if (outcome.mode === 'empty') {
            aiBubble.textContent = t('playground.noContent');
        } else {
            aiBubble.innerHTML = _pgRenderContent(outcome.content);
            chatContainer.scrollTop = chatContainer.scrollHeight;
            _pgMessages.push({ role: 'assistant', content: outcome.content });
        }
    } catch (error) {
        _pgMessages.pop();
        _pgClearGeneratingState(aiMsg, aiBubble);
        aiBubble.innerHTML = `<span class="text-danger">${escapeHtml(_pgFormatPlaygroundError(error))}</span>`;
    } finally {
        aiMsg._pgTiming?.stopTimer();
        aiMsg._pgTiming?.renderMetrics();
        _pgSetSendBusy(false);
    }
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : text;
    return div.innerHTML;
}

// 双引号属性上下文专用转义：escapeHtml(textContent 实现) 不转义 ASCII 双引号，
// 直接拼入 src="..."/alt="..." 仍可被 `"` 逸出注入事件属性，故额外转义双引号。
function escapeAttr(text) {
    return escapeHtml(text).replace(/"/g, '&quot;');
}

// 把 AI 回复渲染成 HTML：markdown 图片 ![](url)、裸图片 URL/data URI → <img>，其余文本转义
function _pgRenderContent(text) {
    if (!text) return '';
    const imgs = [];
    let s = text;
    // 1) markdown 图片 ![alt](url)
    s = s.replace(/!\[[^\]]*\]\((data:image\/[^)]+|https?:\/\/[^)\s]+)\)/g, (m, url) => {
        const i = imgs.push(url) - 1;
        return ` IMG${i} `;
    });
    // 2) 裸的 data:image 或 /images/ 图片 URL
    s = s.replace(/(data:image\/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=]+)/g, (m, url) => {
        const i = imgs.push(url) - 1;
        return ` IMG${i} `;
    });
    s = s.replace(/(https?:\/\/[^\s)]+\/images\/[^\s)]+\.(?:png|jpg|jpeg|webp|gif))/gi, (m, url) => {
        const i = imgs.push(url) - 1;
        return ` IMG${i} `;
    });
    // 转义剩余文本，再把占位符还原成 <img>
    let html = escapeHtml(s);
    imgs.forEach((url, i) => {
        // 安全：url 来自模型输出（不可信），且捕获正则允许出现双引号，直接拼进 src="..."
        // 会被 `"` 逸出注入 onerror 等事件属性。仅允许 http(s)/data:image 协议，
        // 并用 escapeAttr 转义属性值，杜绝属性逸出型 XSS。
        const safeUrl = /^(https?:|data:image\/)/i.test(url) ? escapeAttr(url) : '';
        html = html.replace(` IMG${i} `,
            `<img src="${safeUrl}" class="chat-img" alt="generated image">`);
    });
    return html;
}

function clearPlayground() {
    const chatContainer = document.getElementById('pg-chat');
    if (chatContainer) {
        chatContainer.innerHTML = `<div class="chat-placeholder"><i class="fas fa-comment-dots"></i><p>${escapeHtml(t('playground.startChat'))}</p></div>`;
    }
    const message = document.getElementById('pg-message');
    if (message) message.value = '';
    _pgConversationId = '';
    _pgMessages = [];
    _pgImages = [];
    _renderPgImagePreview();
}

function _renderPgImagePreview() {
    const box = document.getElementById('pg-image-preview');
    if (!box) return;
    box.innerHTML = _pgImages.map((img, i) =>
        `<span class="pg-img-thumb"><img src="${img.dataUrl}" alt="${escapeHtml(img.name)}"><button type="button" class="pg-img-del" data-idx="${i}">&times;</button></span>`
    ).join('');
    box.querySelectorAll('.pg-img-del').forEach(btn => {
        btn.addEventListener('click', () => {
            _pgImages.splice(parseInt(btn.dataset.idx), 1);
            _renderPgImagePreview();
        });
    });
}

function _handlePgImageSelect(files) {
    for (const file of files) {
        if (!file.type.startsWith('image/')) continue;
        const reader = new FileReader();
        reader.onload = (e) => {
            _pgImages.push({ dataUrl: e.target.result, name: file.name });
            _renderPgImagePreview();
        };
        reader.readAsDataURL(file);
    }
}

// ============================================================================
// Utilities
// ====================================================================================

function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

async function copyModel(model) {
    const ok = await copyToClipboard(model);
    showToast(ok ? `已复制: ${model}` : '复制失败', ok ? 'success' : 'error');
}

// ============================================================================
// Update Check
// ============================================================================

let updateInfo = null;

async function checkForUpdate() {
    try {
        const data = await apiCall('GET', '/admin/check-update');
        updateInfo = data;
        updateCheckButton(data);
    } catch (error) {
        console.error('检查更新失败:', error);
    }
}

function updateCheckButton(data) {
    const btn = document.getElementById('checkUpdateBtn');
    if (!btn) return;

    const text = btn.querySelector('span');

    if (data.has_update) {
        btn.classList.remove('btn-outline');
        btn.classList.add('btn-success');
        if (text) text.textContent = t('dashboard.updateAvailable') + ' v' + data.latest;
    } else {
        if (text) text.textContent = t('dashboard.upToDate');
    }
}

function extractLocalizedNotes(body) {
    if (!body) return '';
    const lang = localStorage.getItem('gemini2api_lang') || 'zh-CN';
    const marker = `<!-- ${lang} -->`;
    const idx = body.indexOf(marker);
    if (idx === -1) {
        const enIdx = body.indexOf('<!-- en-US -->');
        if (enIdx !== -1) {
            const start = enIdx + '<!-- en-US -->'.length;
            const nextMarker = body.indexOf('<!--', start);
            return (nextMarker === -1 ? body.slice(start) : body.slice(start, nextMarker)).trim();
        }
        return body.replace(/<!--.*?-->/g, '').trim().split('\n').slice(0, 10).join('\n');
    }
    const start = idx + marker.length;
    const nextMarker = body.indexOf('<!--', start);
    return (nextMarker === -1 ? body.slice(start) : body.slice(start, nextMarker)).trim();
}

async function handleCheckUpdate() {
    const btn = document.getElementById('checkUpdateBtn');
    if (!btn) return;

    if (updateInfo && updateInfo.has_update) {
        const updateCmd = 'docker compose pull && docker compose up -d';
        const releaseNotes = extractLocalizedNotes(updateInfo.release_notes || '');

        const overlay = document.createElement('div');
        overlay.className = 'modal-overlay active';
        overlay.style.bottom = '0';
        overlay.innerHTML = `
            <div style="background:var(--bg-primary);border-radius:var(--radius-xl,16px);width:90%;max-width:460px;box-shadow:0 20px 60px rgba(0,0,0,0.3);animation:modalIn 0.2s ease">
                <div style="padding:1.5rem 2rem;text-align:center">
                    <div style="width:56px;height:56px;border-radius:50%;background:var(--primary-color)15;display:inline-flex;align-items:center;justify-content:center;margin-bottom:1rem">
                        <i class="fas fa-cloud-download-alt" style="font-size:1.5rem;color:var(--primary-color)"></i>
                    </div>
                    <h3 style="margin:0 0 0.5rem;font-size:1.125rem;color:var(--text-primary)">${t('confirm.update.title')} v${updateInfo.latest}</h3>
                    ${releaseNotes ? `<div style="max-height:120px;overflow-y:auto;text-align:left;padding:0.75rem;margin:0.75rem 0;background:var(--bg-tertiary);border-radius:var(--radius-lg,10px);border:1px solid var(--border-color);font-size:0.8rem;color:var(--text-secondary);line-height:1.5;white-space:pre-wrap">${escapeHtml(releaseNotes)}</div>` : ''}
                    <p style="margin:0.75rem 0 0.5rem;color:var(--text-secondary);font-size:0.85rem">${t('confirm.update.message')}</p>
                    <div style="display:flex;align-items:center;background:var(--bg-tertiary);border-radius:var(--radius-lg,10px);padding:0.6rem 1rem;margin:0.5rem 0;border:1px solid var(--border-color)">
                        <code style="flex:1;font-size:0.8rem;color:var(--text-primary);font-family:monospace;word-break:break-all">${updateCmd}</code>
                        <button class="update-copy-btn" style="flex-shrink:0;margin-left:0.5rem;background:none;border:none;color:var(--text-secondary);cursor:pointer;padding:0.25rem;border-radius:4px;transition:all 0.2s" title="${t('toast.copied')}">
                            <i class="fas fa-copy" style="font-size:0.9rem"></i>
                        </button>
                    </div>
                </div>
                <div style="display:flex;gap:0.75rem;padding:0 2rem 1.5rem;justify-content:center">
                    <button class="update-close-btn" style="flex:1;padding:0.625rem 1.25rem;border-radius:var(--radius-lg,10px);border:1px solid var(--border-color);background:var(--bg-tertiary);color:var(--text-primary);cursor:pointer;font-size:0.875rem;font-weight:500;transition:all 0.2s">${t('confirm.cancel')}</button>
                </div>
            </div>
        `;

        const close = () => {
            overlay.style.opacity = '0';
            setTimeout(() => overlay.remove(), 200);
        };

        overlay.querySelector('.update-copy-btn').onclick = async () => {
            try {
                await navigator.clipboard.writeText(updateCmd);
            } catch (e) {
                const ta = document.createElement('textarea');
                ta.value = updateCmd;
                document.body.appendChild(ta);
                ta.select();
                document.execCommand('copy');
                document.body.removeChild(ta);
            }
            const icon = overlay.querySelector('.update-copy-btn i');
            icon.className = 'fas fa-check';
            setTimeout(() => { icon.className = 'fas fa-copy'; }, 1500);
            showToast(t('toast.copied'), 'success');
        };

        overlay.querySelector('.update-close-btn').onclick = close;
        overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });

        document.body.appendChild(overlay);
    } else {
        // Check for update
        btn.disabled = true;
        await checkForUpdate();
        btn.disabled = false;
    }
}

// ============================================================================
// Event Listeners
// ============================================================================

function initEventListeners() {
    // Add account button
    const addAccountBtn = document.getElementById('addAccountBtn');
    if (addAccountBtn) {
        addAccountBtn.addEventListener('click', openAddAccountModal);
    }

    // Confirm add account
    const confirmBtn = document.getElementById('confirmAddAccount');
    if (confirmBtn) {
        confirmBtn.addEventListener('click', submitAddAccount);
    }

    // Add account modal close buttons
    const addModal = document.getElementById('addAccountModal');
    if (addModal) {
        addModal.querySelectorAll('.modal-close, .modal-cancel').forEach(btn => {
            btn.addEventListener('click', closeAddAccountModal);
        });
        addModal.addEventListener('click', (e) => {
            if (e.target === addModal) closeAddAccountModal();
        });
    }

    // Update cookie modal
    const updateModal = document.getElementById('updateCookieModal');
    if (updateModal) {
        updateModal.querySelectorAll('.modal-close, .modal-cancel').forEach(btn => {
            btn.addEventListener('click', closeUpdateCookieModal);
        });
        updateModal.addEventListener('click', (e) => {
            if (e.target === updateModal) closeUpdateCookieModal();
        });
        const confirmUpdateBtn = document.getElementById('confirmUpdateCookie');
        if (confirmUpdateBtn) {
            confirmUpdateBtn.addEventListener('click', submitUpdateCookie);
        }
    }

    // Edit label modal
    const editLabelModal = document.getElementById('editLabelModal');
    if (editLabelModal) {
        editLabelModal.querySelectorAll('.modal-close, .modal-cancel').forEach(btn => {
            btn.addEventListener('click', closeEditLabelModal);
        });
        editLabelModal.addEventListener('click', (e) => {
            if (e.target === editLabelModal) closeEditLabelModal();
        });
        const confirmEditLabelBtn = document.getElementById('confirmEditLabel');
        if (confirmEditLabelBtn) {
            confirmEditLabelBtn.addEventListener('click', submitEditLabel);
        }
        const editLabelInput = document.getElementById('edit-label-input');
        if (editLabelInput) {
            editLabelInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    submitEditLabel();
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    closeEditLabelModal();
                }
            });
        }
    }

    // Playground send
    const pgSend = document.getElementById('pg-send');
    if (pgSend) {
        pgSend.addEventListener('click', sendPlaygroundRequest);
    }

    // Playground textarea: Enter to send, Shift+Enter for newline
    const pgMessage = document.getElementById('pg-message');
    if (pgMessage) {
        pgMessage.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendPlaygroundRequest();
            }
        });
    }

    // Playground clear
    const pgClear = document.getElementById('pg-clear-btn');
    if (pgClear) {
        pgClear.addEventListener('click', clearPlayground);
    }

    // Playground image upload
    const pgImageBtn = document.getElementById('pg-image-btn');
    const pgImageInput = document.getElementById('pg-image-input');
    if (pgImageBtn && pgImageInput) {
        pgImageBtn.addEventListener('click', () => pgImageInput.click());
        pgImageInput.addEventListener('change', (e) => {
            _handlePgImageSelect(e.target.files);
            e.target.value = '';
        });
    }

    // Restart
    const restartBtn = document.getElementById('restartBtn');
    if (restartBtn) {
        restartBtn.addEventListener('click', async () => {
            const confirmed = await showConfirm({
                title: t('confirm.restart.title'),
                message: t('confirm.restart.message'),
                confirmText: t('confirm.restart.btn'),
                cancelText: t('confirm.cancel'),
                type: 'warning'
            });
            if (!confirmed) return;
            restartBtn.classList.add('restarting');
            showToast(t('toast.restarting'), 'success');
            try {
                await apiCall('POST', '/admin/restart');
            } catch (e) {}
            setTimeout(() => {
                const check = setInterval(async () => {
                    try {
                        const resp = await fetch('/health');
                        if (resp.ok) {
                            clearInterval(check);
                            window.location.reload();
                        }
                    } catch (e) {}
                }, 1500);
                setTimeout(() => {
                    clearInterval(check);
                    window.location.reload();
                }, 15000);
            }, 2000);
        });
    }

    // Logout
    const logoutBtn = document.getElementById('logoutBtn');
    if (logoutBtn) {
        logoutBtn.addEventListener('click', async () => {
            const confirmed = await showConfirm({
                title: t('confirm.logout.title'),
                message: t('confirm.logout.message'),
                confirmText: t('confirm.logout.btn'),
                cancelText: t('confirm.cancel'),
                type: 'info'
            });
            if (confirmed) logout();
        });
    }

    // Refresh account status
    const refreshBtn = document.getElementById('refreshAccountStatusBtn');
    if (refreshBtn) {
        refreshBtn.addEventListener('click', loadDashboard);
    }

    // Check update button
    const checkUpdateBtn = document.getElementById('checkUpdateBtn');
    if (checkUpdateBtn) {
        checkUpdateBtn.addEventListener('click', handleCheckUpdate);
    }

    // Mobile menu toggle
    const mobileToggle = document.getElementById('mobileMenuToggle');
    if (mobileToggle) {
        mobileToggle.addEventListener('click', () => {
            const sidebar = document.querySelector('.sidebar');
            if (sidebar) sidebar.classList.toggle('active');
        });
    }
}

// ============================================================================
// Initialization
// ============================================================================

async function initApp() {
    if (isAppInitialized) return;
    isAppInitialized = true;

    initElements();
    initThemeSwitcher();
    initI18n();
    initLanguageSwitcher();
    initNavigation();
    initEventListeners();
    initLogs();
    initUsageStats();
    initSettings();
    initApiKeys();
    initAccessKeys();
    initGems();
    initLightbox();

    console.log('Gemini2API 管理控制台已加载');
}

// Expose functions for onclick handlers
window.app = {
    checkAccount,
    removeAccount,
    openAddAccountModal,
    closeAddAccountModal,
    openUpdateCookieModal,
    closeUpdateCookieModal,
    openEditLabelModal,
    closeEditLabelModal,
    sendPlaygroundRequest,
    clearPlayground,
    copyModel,
    openLightbox,
    reloadCurrentSection() {
        const activeSection = document.querySelector('.section.active');
        if (activeSection) {
            loadSectionData(activeSection.id);
        }
    }
};

// Wait for components to load, then initialize
window.addEventListener('componentsLoaded', async () => {
    const authSuccess = await initAuth();
    if (authSuccess) {
        await initApp();
    }
});

// Fallback: if components are already in DOM (static HTML)
document.addEventListener('DOMContentLoaded', () => {
    setTimeout(async () => {
        if (!isAppInitialized) {
            const sidebar = document.querySelector('.sidebar');
            if (sidebar) {
                const authSuccess = await initAuth();
                if (authSuccess) await initApp();
            }
        }
    }, 500);
});
