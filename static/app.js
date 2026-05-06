const $ = (selector) => document.querySelector(selector);

const state = {
  bootstrap: null,
  token: localStorage.getItem("csm-token") || "",
  theme: localStorage.getItem("csm-theme") === "dark" ? "dark" : "light",
  source: "active",
  candidateId: null,
  status: null,
  nodes: [],
  groups: [],
  bench: new Map(),
  selected: new Set(),
  primary: "",
  backup: "",
  search: "",
  busy: false,
};

const els = {
  authView: $("#authView"),
  authForm: $("#authForm"),
  authError: $("#authError"),
  tokenInput: $("#tokenInput"),
  appShell: $("#appShell"),
  activePath: $("#activePath"),
  controllerChip: $("#controllerChip"),
  nodeChip: $("#nodeChip"),
  sourceBadge: $("#sourceBadge"),
  activeTab: $("#activeTab"),
  candidateTab: $("#candidateTab"),
  uploadForm: $("#uploadForm"),
  fileInput: $("#fileInput"),
  uploadState: $("#uploadState"),
  candidateCount: $("#candidateCount"),
  candidateList: $("#candidateList"),
  groupCount: $("#groupCount"),
  groupList: $("#groupList"),
  primaryName: $("#primaryName"),
  backupName: $("#backupName"),
  clearPrimaryBtn: $("#clearPrimaryBtn"),
  clearBackupBtn: $("#clearBackupBtn"),
  activateBtn: $("#activateBtn"),
  themeToggleBtn: $("#themeToggleBtn"),
  refreshBtn: $("#refreshBtn"),
  logoutBtn: $("#logoutBtn"),
  searchInput: $("#searchInput"),
  benchSelectedBtn: $("#benchSelectedBtn"),
  benchSelectedText: $("#benchSelectedText"),
  benchAllBtn: $("#benchAllBtn"),
  benchState: $("#benchState"),
  selectedState: $("#selectedState"),
  currentNow: $("#currentNow"),
  runtimeSelector: $("#runtimeSelector"),
  runtimeFallback: $("#runtimeFallback"),
  runtimeChain: $("#runtimeChain"),
  selectAllBox: $("#selectAllBox"),
  nodeTable: $("#nodeTable"),
  toast: $("#toast"),
};

function icons() {
  if (window.lucide) window.lucide.createIcons();
}

function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  localStorage.setItem("csm-theme", state.theme);
  if (!els.themeToggleBtn) return;
  const isDark = state.theme === "dark";
  els.themeToggleBtn.innerHTML = `<i data-lucide="${isDark ? "sun" : "moon"}"></i>`;
  els.themeToggleBtn.title = isDark ? "切换亮色主题" : "切换暗色主题";
  els.themeToggleBtn.setAttribute("aria-label", els.themeToggleBtn.title);
}

function toggleTheme() {
  state.theme = state.theme === "dark" ? "light" : "dark";
  applyTheme();
  icons();
}

function showToast(message) {
  els.toast.textContent = message;
  els.toast.classList.remove("hidden");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => els.toast.classList.add("hidden"), 3600);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function authHeaders() {
  return state.token ? { Authorization: `Bearer ${state.token}` } : {};
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}), ...authHeaders() };
  const response = await fetch(path, { ...options, headers });
  let payload = null;
  const text = await response.text();
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    payload = { ok: false, error: text || response.statusText };
  }
  if (response.status === 401) {
    showAuth("访问令牌无效");
    throw new Error("Unauthorized");
  }
  if (!response.ok || payload.ok === false) {
    const message = payload.error || payload.detail || response.statusText;
    throw new Error(typeof message === "string" ? message : JSON.stringify(message));
  }
  return payload;
}

function showAuth(error = "") {
  els.authView.classList.remove("hidden");
  els.appShell.classList.add("hidden");
  els.authError.textContent = error;
  requestAnimationFrame(() => {
    els.tokenInput.value = state.token;
    els.tokenInput.focus();
    icons();
  });
}

function showApp() {
  els.authView.classList.add("hidden");
  els.appShell.classList.remove("hidden");
}

async function bootstrap() {
  applyTheme();
  const response = await fetch("/api/bootstrap");
  state.bootstrap = await response.json();
  if (state.bootstrap.auth_required && !state.token) {
    showAuth();
    return;
  }
  showApp();
  await reloadAll();
}

async function reloadAll(options = {}) {
  if (state.busy && !options.force) return false;
  try {
    state.status = await api("/api/status");
    renderStatus();
    if (state.source === "candidate" && !state.candidateId) {
      state.candidateId = state.status.candidates[0]?.id || null;
    }
    await loadConfig();
    return true;
  } catch (error) {
    if (String(error.message) !== "Unauthorized") showToast(error.message);
    return false;
  }
}

async function loadConfig() {
  const source = state.source;
  let path = `/api/config/${source}`;
  if (source === "candidate") {
    if (!state.candidateId) {
      state.nodes = [];
      state.groups = [];
      renderConfig();
      return;
    }
    path += `?candidate_id=${encodeURIComponent(state.candidateId)}`;
  }
  const config = await api(path);
  state.nodes = config.nodes || [];
  state.groups = config.groups || [];
  const names = new Set(state.nodes.map((node) => node.name));
  if (!names.has(state.primary)) state.primary = "";
  if (!names.has(state.backup)) state.backup = "";
  state.selected = new Set([...state.selected].filter((name) => names.has(name)));
  renderConfig();
}

function renderStatus() {
  const status = state.status;
  els.activePath.textContent = status.active_config || "-";
  const controllerOnline = status.controller?.online;
  els.controllerChip.textContent = controllerOnline ? "Controller 在线" : "Controller 离线";
  els.controllerChip.className = `chip ${controllerOnline ? "ok" : "bad"}`;

  const activeCount = status.active?.node_count || 0;
  els.nodeChip.textContent = `${activeCount} Nodes`;
  els.nodeChip.className = "chip muted";
  renderCandidates();
  renderCurrentNow();
  renderRuntimeScheme();
}

function renderCurrentNow() {
  const groups = state.status?.controller?.groups || {};
  const selectorName = state.bootstrap?.selector_group || "SELECT";
  const fallbackName = state.bootstrap?.failover_group || "故障转移";
  const selector = groups[selectorName];
  const fallback = groups[fallbackName];
  const parts = [];
  if (selector) parts.push(`${selectorName}: ${selector.now || "-"}`);
  if (fallback) parts.push(`${fallbackName}: ${fallback.now || "-"}`);
  els.currentNow.textContent = parts.join("  /  ") || "-";
}

function compactChain(values = []) {
  const chain = values.filter(Boolean);
  if (!chain.length) return "-";
  if (chain.length <= 4) return chain.join(" / ");
  return `${chain.slice(0, 4).join(" / ")} / ... 共 ${chain.length} 个`;
}

function renderRuntimeScheme() {
  const groups = state.status?.controller?.groups || {};
  const selectorName = state.bootstrap?.selector_group || "SELECT";
  const fallbackName = state.bootstrap?.failover_group || "故障转移";
  const selector = groups[selectorName];
  const fallback = groups[fallbackName];
  const selectorNow = selector?.now || "-";
  const fallbackNow = fallback?.now || "-";
  const outlet = selectorNow === fallbackName && fallbackNow !== "-" ? `${fallbackName} -> ${fallbackNow}` : selectorNow;
  els.runtimeSelector.textContent = outlet;
  els.runtimeSelector.title = outlet;
  els.runtimeFallback.textContent = fallback ? fallbackNow : "-";
  els.runtimeFallback.title = fallback ? fallbackNow : "-";
  const chain = fallback ? compactChain(fallback.all || []) : "-";
  els.runtimeChain.textContent = chain;
  els.runtimeChain.title = (fallback?.all || []).join(" / ") || "-";
}

function currentRuntimeNames() {
  const groups = state.status?.controller?.groups || {};
  const selectorName = state.bootstrap?.selector_group || "SELECT";
  const fallbackName = state.bootstrap?.failover_group || "故障转移";
  const selectorNow = groups[selectorName]?.now;
  const fallbackNow = groups[fallbackName]?.now;
  const names = new Set();
  if (selectorNow && selectorNow !== fallbackName) names.add(selectorNow);
  if (fallbackNow) names.add(fallbackNow);
  return names;
}

function runtimeMatches(primary, backup) {
  const groups = state.status?.controller?.groups || {};
  const selectorName = state.bootstrap?.selector_group || "SELECT";
  const fallbackName = state.bootstrap?.failover_group || "故障转移";
  const selector = groups[selectorName];
  const fallback = groups[fallbackName];
  if (!selector) return false;
  if (backup) {
    const chain = fallback?.all || [];
    return selector.now === fallbackName && chain[0] === primary && chain.includes(backup);
  }
  return selector.now === primary;
}

async function waitForRuntime(primary, backup) {
  for (let index = 0; index < 10; index += 1) {
    await reloadAll({ force: true });
    if (runtimeMatches(primary, backup)) return true;
    await sleep(700);
  }
  return false;
}

function renderConfig() {
  const label = state.source === "active" ? "Active" : "Candidate";
  els.sourceBadge.textContent = label;
  els.activeTab.classList.toggle("active", state.source === "active");
  els.candidateTab.classList.toggle("active", state.source === "candidate");
  els.nodeChip.textContent = `${state.nodes.length} Nodes`;
  els.groupCount.textContent = String(state.groups.length);
  renderGroups();
  renderSlots();
  renderTable();
  updateSelectionUi();
  icons();
}

function renderCandidates() {
  const candidates = state.status?.candidates || [];
  els.candidateCount.textContent = String(candidates.length);
  if (!candidates.length) {
    els.candidateList.innerHTML = `<div class="candidate-item"><div class="candidate-meta">暂无候选配置</div></div>`;
    return;
  }
  els.candidateList.innerHTML = candidates
    .map((item) => {
      const active = item.id === state.candidateId ? "active" : "";
      const ok = item.test?.ok;
      const cls = ok ? "ok" : "bad";
      const tag = ok ? "通过" : "失败";
      return `
        <button class="candidate-item ${active}" type="button" data-candidate="${escapeHtml(item.id)}">
          <div class="candidate-title">
            <strong title="${escapeHtml(item.filename || item.id)}">${escapeHtml(item.filename || item.id)}</strong>
            <span class="chip ${cls}">${tag}</span>
          </div>
          <div class="candidate-meta">${escapeHtml(item.node_count)} nodes · ${escapeHtml(formatTime(item.created_at))}</div>
        </button>
      `;
    })
    .join("");
}

function renderGroups() {
  if (!state.groups.length) {
    els.groupList.innerHTML = `<div class="group-item"><div class="group-meta">暂无分组</div></div>`;
    return;
  }
  els.groupList.innerHTML = state.groups
    .slice(0, 12)
    .map(
      (group) => `
      <div class="group-item">
        <div class="group-title">
          <strong title="${escapeHtml(group.name)}">${escapeHtml(group.name)}</strong>
          <span class="count-pill">${escapeHtml(group.count)}</span>
        </div>
        <div class="group-meta">${escapeHtml(group.type || "-")}</div>
      </div>
    `,
    )
    .join("");
}

function renderSlots() {
  els.primaryName.textContent = state.primary || "未选择";
  els.backupName.textContent = state.backup || "未选择";
}

function latencyClass(result) {
  if (!result) return "";
  if (!result.ok) return "bad";
  const delay = Number(result.delay);
  if (delay <= 500) return "good";
  if (delay <= 1200) return "mid";
  return "bad";
}

function latencyText(result) {
  if (!result) return "-";
  if (!result.ok) return "失败";
  return `${result.delay} ms`;
}

function visibleNodes() {
  const keyword = state.search.trim().toLowerCase();
  let nodes = state.nodes;
  if (keyword) {
    nodes = nodes.filter((node) => {
      return [node.name, node.type, node.server].some((value) => String(value || "").toLowerCase().includes(keyword));
    });
  }
  return [...nodes].sort((a, b) => {
    const ar = state.bench.get(a.name);
    const br = state.bench.get(b.name);
    const av = ar ? (ar.ok ? Number(ar.delay) : 999999) : 500000;
    const bv = br ? (br.ok ? Number(br.delay) : 999999) : 500000;
    if (av !== bv) return av - bv;
    return a.name.localeCompare(b.name, "zh-CN");
  });
}

function renderTable() {
  const nodes = visibleNodes();
  const runtimeNames = currentRuntimeNames();
  if (!nodes.length) {
    els.nodeTable.innerHTML = `<tr><td colspan="6" class="server-cell">没有匹配节点</td></tr>`;
    updateSelectionUi();
    return;
  }
  els.nodeTable.innerHTML = nodes
    .map((node) => {
      const result = state.bench.get(node.name);
      const selected = state.selected.has(node.name);
      const running = runtimeNames.has(node.name);
      const primaryClass = state.primary === node.name ? "selected" : "";
      const backupClass = state.backup === node.name ? "selected" : "";
      const rowClass = [selected ? "queued" : "", running ? "running" : ""].filter(Boolean).join(" ");
      const queueIcon = selected ? "check-square" : "square";
      const queueLabel = selected ? "移出测速队列" : "加入测速队列";
      const runningBadge = running ? `<span class="node-badge">运行中</span>` : "";
      return `
        <tr class="${rowClass}" data-row-node="${escapeHtml(node.name)}">
          <td class="check-col">
            <button class="queue-toggle ${rowClass}" type="button" data-queue="${escapeHtml(node.name)}" aria-label="${queueLabel}" title="${queueLabel}">
              <i data-lucide="${queueIcon}"></i>
            </button>
          </td>
          <td><div class="node-name" title="${escapeHtml(node.name)}"><span class="node-title">${escapeHtml(node.name)}</span>${runningBadge}</div></td>
          <td>${escapeHtml(node.type || "-")}</td>
          <td><div class="server-cell" title="${escapeHtml(node.server || "")}">${escapeHtml(node.server || "-")}</div></td>
          <td><span class="latency ${latencyClass(result)}">${escapeHtml(latencyText(result))}</span></td>
          <td class="action-col">
            <div class="row-actions">
              <button class="icon-btn ${primaryClass}" type="button" data-primary="${escapeHtml(node.name)}" aria-label="设为主节点" title="设为主节点">
                <i data-lucide="badge-check"></i>
              </button>
              <button class="icon-btn ${backupClass}" type="button" data-backup="${escapeHtml(node.name)}" aria-label="设为备用节点" title="设为备用节点">
                <i data-lucide="shield-check"></i>
              </button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
  updateSelectionUi();
}

function updateSelectionUi() {
  const nodes = visibleNodes();
  const visibleSelected = nodes.filter((node) => state.selected.has(node.name)).length;
  els.selectedState.textContent = `已选 ${state.selected.size}`;
  els.benchSelectedText.textContent = `测速已选 ${state.selected.size}`;
  const allVisibleSelected = nodes.length > 0 && visibleSelected === nodes.length;
  const partlySelected = visibleSelected > 0 && visibleSelected < nodes.length;
  els.selectAllBox.classList.toggle("queued", allVisibleSelected);
  els.selectAllBox.classList.toggle("partial", partlySelected);
  els.selectAllBox.disabled = state.busy || nodes.length === 0;
  els.selectAllBox.innerHTML = `<i data-lucide="${allVisibleSelected ? "check-square" : partlySelected ? "minus-square" : "square"}"></i>`;
  els.benchSelectedBtn.disabled = state.busy || state.selected.size === 0;
  els.benchAllBtn.disabled = state.busy || nodes.length === 0;
  els.activateBtn.disabled = state.busy || !state.primary;
  els.refreshBtn.disabled = state.busy;
}

function formatTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

async function uploadSelectedFile() {
  const file = els.fileInput.files?.[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  state.busy = true;
  updateSelectionUi();
  els.uploadState.textContent = "上传中";
  try {
    const payload = await api("/api/upload", { method: "POST", body: form });
    state.candidateId = payload.candidate.id;
    state.source = "candidate";
    state.bench.clear();
    showToast(payload.candidate.test?.ok ? "候选配置已上传" : "候选配置测试失败");
    await reloadAll({ force: true });
  } catch (error) {
    showToast(error.message);
  } finally {
    state.busy = false;
    els.uploadState.textContent = "待上传";
    els.fileInput.value = "";
    updateSelectionUi();
  }
}

async function runBenchmark(all = false) {
  if (state.busy) return;
  const names = all ? visibleNodes().map((node) => node.name) : [...state.selected];
  if (!all && !names.length) {
    showToast("先勾选一个或多个节点");
    return;
  }
  if (!names.length) {
    showToast("没有可测速节点");
    return;
  }
  state.busy = true;
  updateSelectionUi();
  els.benchState.textContent = `测速中 · ${names.length}`;
  try {
    const payload = await api("/api/benchmark", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source: state.source,
        candidate_id: state.candidateId,
        names,
        limit: names.length,
      }),
    });
    for (const result of payload.results || []) {
      state.bench.set(result.name, result);
    }
    const okCount = (payload.results || []).filter((item) => item.ok).length;
    els.benchState.textContent = `完成 · ${okCount}/${names.length} · ${payload.duration_ms} ms`;
    renderTable();
    icons();
  } catch (error) {
    els.benchState.textContent = "测速失败";
    showToast(error.message);
  } finally {
    state.busy = false;
    updateSelectionUi();
  }
}

async function activateSelection() {
  if (state.busy) return;
  if (!state.primary) {
    showToast("请选择主节点");
    return;
  }
  const sourceLabel = state.source === "active" ? "当前配置" : "候选配置";
  const backupText = state.backup ? `，备用：${state.backup}` : "";
  const ok = window.confirm(`启用 ${sourceLabel} 的主节点：${state.primary}${backupText}`);
  if (!ok) return;
  state.busy = true;
  updateSelectionUi();
  els.benchState.textContent = "启用中";
  try {
    const payload = await api("/api/activate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source: state.source,
        candidate_id: state.candidateId,
        primary: state.primary,
        backup: state.backup || null,
      }),
    });
    state.source = "active";
    state.candidateId = null;
    els.benchState.textContent = "确认运行方案";
    await reloadAll({ force: true });
    const synced = await waitForRuntime(payload.primary, payload.backup);
    if (synced) {
      showToast(`运行方案已同步：${payload.selector_target}`);
      els.benchState.textContent = "运行方案已同步";
    } else {
      showToast("已启用，Controller 状态仍在同步");
      els.benchState.textContent = "已启用，等待同步";
    }
    state.primary = "";
    state.backup = "";
    renderSlots();
    renderTable();
    icons();
  } catch (error) {
    showToast(error.message);
  } finally {
    state.busy = false;
    updateSelectionUi();
    setTimeout(() => {
      if (!state.busy) els.benchState.textContent = "就绪";
    }, 2200);
  }
}

function bindEvents() {
  els.authForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    state.token = els.tokenInput.value.trim();
    localStorage.setItem("csm-token", state.token);
    showApp();
    await reloadAll();
  });

  els.logoutBtn.addEventListener("click", () => {
    state.token = "";
    localStorage.removeItem("csm-token");
    if (state.bootstrap?.auth_required) showAuth();
  });

  els.themeToggleBtn.addEventListener("click", toggleTheme);
  els.refreshBtn.addEventListener("click", reloadAll);
  els.fileInput.addEventListener("change", uploadSelectedFile);

  els.activeTab.addEventListener("click", async () => {
    state.source = "active";
    state.candidateId = null;
    state.bench.clear();
    await loadConfig();
  });

  els.candidateTab.addEventListener("click", async () => {
    state.source = "candidate";
    state.candidateId = state.candidateId || state.status?.candidates?.[0]?.id || null;
    state.bench.clear();
    await loadConfig();
  });

  els.candidateList.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-candidate]");
    if (!button) return;
    state.source = "candidate";
    state.candidateId = button.dataset.candidate;
    state.bench.clear();
    await loadConfig();
  });

  els.searchInput.addEventListener("input", () => {
    state.search = els.searchInput.value;
    renderTable();
    icons();
  });

  els.selectAllBox.addEventListener("click", () => {
    const nodes = visibleNodes();
    const allVisibleSelected = nodes.length > 0 && nodes.every((node) => state.selected.has(node.name));
    for (const node of visibleNodes()) {
      if (!allVisibleSelected) state.selected.add(node.name);
      else state.selected.delete(node.name);
    }
    renderTable();
    icons();
  });

  els.nodeTable.addEventListener("click", (event) => {
    const queueButton = event.target.closest("[data-queue]");
    const primary = event.target.closest("[data-primary]");
    const backup = event.target.closest("[data-backup]");
    const row = event.target.closest("[data-row-node]");
    if (queueButton || (!primary && !backup && row)) {
      const name = queueButton?.dataset.queue || row.dataset.rowNode;
      if (state.selected.has(name)) state.selected.delete(name);
      else state.selected.add(name);
      renderTable();
      icons();
      return;
    }
    if (primary) {
      state.primary = primary.dataset.primary;
      if (state.backup === state.primary) state.backup = "";
    }
    if (backup) {
      state.backup = backup.dataset.backup;
      if (state.primary === state.backup) state.primary = "";
    }
    renderSlots();
    renderTable();
    icons();
  });

  els.clearPrimaryBtn.addEventListener("click", () => {
    state.primary = "";
    renderSlots();
    renderTable();
    icons();
  });

  els.clearBackupBtn.addEventListener("click", () => {
    state.backup = "";
    renderSlots();
    renderTable();
    icons();
  });

  els.benchSelectedBtn.addEventListener("click", () => runBenchmark(false));
  els.benchAllBtn.addEventListener("click", () => runBenchmark(true));
  els.activateBtn.addEventListener("click", activateSelection);
}

bindEvents();
bootstrap().finally(icons);
