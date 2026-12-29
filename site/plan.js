const THEME_KEY = "baofulc2027_theme_v1";
const PROGRESS_KEY = "baofulc2027_plan_progress_v1";

const CATEGORIES = ["全部", "央国企", "央企院所", "事业编", "银行春招"];
const ACTION_OPTIONS = ["", "待投", "已投", "笔试/测评", "面试中", "已offer", "放弃"];

const state = {
  items: [],
  notes: [],
  updatedAt: "",
  autoUpdatedAt: "",
  progress: {}, // { [id]: { status: string, memo: string } }
  view: window.innerWidth <= 860 ? "cards" : "table",
  filters: {
    query: "",
    categories: new Set(),
    stage: "all", // all | live | forecast
    action: "all",
  },
};

const el = {
  title: document.getElementById("plan-title"),
  subtitle: document.getElementById("plan-subtitle"),
  statLive: document.getElementById("pstat-live"),
  statUrgentHint: document.getElementById("pstat-urgent-hint"),
  statForecast: document.getElementById("pstat-forecast"),
  statActive: document.getElementById("pstat-active"),
  statDone: document.getElementById("pstat-done"),
  search: document.getElementById("plan-search"),
  catTabs: document.getElementById("plan-cat-tabs"),
  stageFilter: document.getElementById("plan-stage-filter"),
  actionFilter: document.getElementById("plan-action-filter"),
  resetBtn: document.getElementById("plan-reset-btn"),
  summary: document.getElementById("plan-summary"),
  updated: document.getElementById("plan-updated"),
  content: document.getElementById("plan-content"),
  notes: document.getElementById("plan-notes"),
  autumnBankBar: document.getElementById("autumn-bank-bar"),
  exportCsvBtn: document.getElementById("export-csv-btn"),
  themeToggle: document.getElementById("theme-toggle"),
  backupBtn: document.getElementById("backup-btn"),
  backupModal: document.getElementById("backup-modal"),
  backupTextarea: document.getElementById("backup-textarea"),
  backupCopyBtn: document.getElementById("backup-copy-btn"),
  backupImportBtn: document.getElementById("backup-import-btn"),
  backupClearBtn: document.getElementById("backup-clear-btn"),
  toast: document.getElementById("toast"),
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let toastTimer = null;
function showToast(msg) {
  el.toast.textContent = msg;
  el.toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.add("hidden"), 2500);
}

function initTheme() {
  if (localStorage.getItem(THEME_KEY) === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
  }
  el.themeToggle.addEventListener("click", () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    if (isDark) {
      document.documentElement.removeAttribute("data-theme");
      localStorage.setItem(THEME_KEY, "light");
    } else {
      document.documentElement.setAttribute("data-theme", "dark");
      localStorage.setItem(THEME_KEY, "dark");
    }
  });
}

function loadProgress() {
  try {
    const raw = localStorage.getItem(PROGRESS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        state.progress = parsed;
      }
    }
  } catch {
    state.progress = {};
  }
}

function saveProgress() {
  try {
    localStorage.setItem(PROGRESS_KEY, JSON.stringify(state.progress));
  } catch {
    // ignore quota error
  }
}

function getProgress(id) {
  return state.progress[id] || { status: "", memo: "" };
}

function setProgress(id, patch) {
  const cur = getProgress(id);
  const next = { ...cur, ...patch };
  if (!next.status && !next.memo) {
    delete state.progress[id];
  } else {
    state.progress[id] = next;
  }
  saveProgress();
  updateStats();
}

function evaluateBadge(item) {
  if (item.is_forecast) {
    return { cls: "pill-forecast", text: "往年节奏预测", urgent: false };
  }
  if (!item.deadline_at) {
    return { cls: "pill-live", text: "今年公告", urgent: false };
  }
  const end = new Date(item.deadline_at);
  if (Number.isNaN(end.getTime())) {
    return { cls: "pill-live", text: "今年公告", urgent: false };
  }
  const diffMs = end.getTime() - Date.now();
  if (diffMs < 0) {
    return { cls: "pill-expired", text: "已过截止日", urgent: false };
  }
  const days = Math.ceil(diffMs / (24 * 60 * 60 * 1000));
  if (days <= 2) {
    return {
      cls: "pill-urgent",
      text: days <= 1 ? "即将截止（≤1天）" : `剩 ${days} 天截止`,
      urgent: true,
    };
  }
  if (days <= 7) {
    return { cls: "pill-soon", text: `剩 ${days} 天截止`, urgent: false };
  }
  return { cls: "pill-live", text: `剩 ${days} 天截止`, urgent: false };
}

function renderStatusNoteChips(item) {
  const raw = String(item.status_note || "").trim();
  const chips = [];
  if (item.auto_discovered) {
    const dt = item.discovered_at ? ` · ${item.discovered_at.slice(5)}` : "";
    chips.push(`<span class="note-chip chip-auto">✨ 自动检索${escapeHtml(dt)}</span>`);
  }
  if (raw && raw !== "今年" && raw !== "往年" && raw !== "往年链接") {
    const parts = raw
      .split(/[；;·]+/)
      .map((s) => s.trim())
      .filter((s) => s && s !== "今年" && s !== "往年" && s !== "往年链接" && s !== "自动检索");
    for (const part of parts) {
      let cls = "";
      if (part.includes("已offer")) cls = "chip-offer";
      else if (part.includes("终面")) cls = "chip-final";
      else if (part.includes("待核") || part.includes("未定") || part.includes("待确认")) cls = "chip-warn";
      chips.push(`<span class="note-chip ${cls}">${escapeHtml(part)}</span>`);
    }
  }
  let html = chips.length ? `<div class="note-chips">${chips.join("")}</div>` : "";
  if (item.live_2027_alert && item.live_2027_alert.url) {
    html += `<a class="live-alert-link" href="${escapeHtml(item.live_2027_alert.url)}" target="_blank" rel="noopener">🆕 检测到2027新公告 ↗</a>`;
  }
  return html;
}

function isHttpUrl(val) {
  return /^https?:\/\//i.test(String(val || "").trim());
}

function renderLinkCell(item) {
  const parts = [];
  if (isHttpUrl(item.link)) {
    const label = item.is_forecast ? "往年参考 ↗" : "官网/公告 ↗";
    parts.push(
      `<a class="link-btn" href="${escapeHtml(item.link)}" target="_blank" rel="noopener">${label}</a>`
    );
  } else if (item.link) {
    parts.push(`<span class="link-fallback">${escapeHtml(item.link)}</span>`);
  }
  if (item.apply_email) {
    parts.push(
      `<button type="button" class="link-btn link-secondary" data-copy-email="${escapeHtml(item.apply_email)}">复制邮箱</button>`
    );
  }
  return `<div class="link-stack">${parts.join("")}</div>`;
}

function renderActionCell(item) {
  const p = getProgress(item.id);
  const stClass = p.status ? `st-${p.status}` : "";
  const opts = ACTION_OPTIONS.map((opt) => {
    const label = opt || "未设置";
    return `<option value="${escapeHtml(opt)}" ${p.status === opt ? "selected" : ""}>${escapeHtml(label)}</option>`;
  }).join("");
  return `
    <div class="action-box">
      <select class="action-select ${escapeHtml(stClass)}" data-action-id="${escapeHtml(item.id)}" aria-label="${escapeHtml(item.name)} 处理状态">
        ${opts}
      </select>
      <input
        type="text"
        class="action-memo"
        data-memo-id="${escapeHtml(item.id)}"
        value="${escapeHtml(p.memo)}"
        placeholder="填写个人备注..."
      />
    </div>
  `;
}

function updateStats() {
  let liveCount = 0;
  let urgentCount = 0;
  let forecastCount = 0;
  let activeCount = 0;
  let doneCount = 0;

  for (const item of state.items) {
    if (item.is_forecast) {
      forecastCount += 1;
    } else {
      liveCount += 1;
      if (evaluateBadge(item).urgent) urgentCount += 1;
    }
    const st = getProgress(item.id).status;
    if (["待投", "已投", "笔试/测评", "面试中"].includes(st)) activeCount += 1;
    if (["已offer", "放弃"].includes(st)) doneCount += 1;
  }

  el.statLive.textContent = String(liveCount);
  el.statUrgentHint.textContent =
    urgentCount > 0 ? `其中 ${urgentCount} 项 2 天内截止` : "实时比对截止倒计时";
  el.statForecast.textContent = String(forecastCount);
  el.statActive.textContent = String(activeCount);
  el.statDone.textContent = String(doneCount);
}

function renderCategoryTabs() {
  const counts = {};
  for (const item of state.items) {
    counts[item.category] = (counts[item.category] || 0) + 1;
  }
  const selected = state.filters.categories;
  el.catTabs.innerHTML = CATEGORIES.map((cat) => {
    const isAll = cat === "全部";
    const count = isAll ? state.items.length : counts[cat] || 0;
    const active = isAll ? selected.size === 0 : selected.has(cat);
    return `
      <button type="button" class="emp-tab ${active ? "active" : ""}" data-cat="${escapeHtml(cat)}" aria-pressed="${active}">
        <span>${escapeHtml(cat)}</span>
        <span class="tab-num">${count}</span>
      </button>
    `;
  }).join("");
}

function getFilteredItems() {
  const { query, categories, stage, action } = state.filters;
  const q = query.trim().toLowerCase();

  return state.items.filter((item) => {
    if (categories.size > 0 && !categories.has(item.category)) return false;
    if (stage === "live" && (item.is_forecast || item.auto_discovered)) return false;
    if (stage === "auto" && !item.auto_discovered) return false;
    if (stage === "forecast" && !item.is_forecast) return false;

    const p = getProgress(item.id);
    if (action === "__empty__" && p.status) return false;
    if (action !== "all" && action !== "__empty__" && p.status !== action) return false;

    if (q) {
      const hay = [
        item.time_node,
        item.name,
        item.category,
        item.location,
        item.roles_scale,
        item.apply_window,
        item.exam_time,
        item.exam_content,
        item.status_note,
        p.status,
        p.memo,
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderExamLine(item) {
  const examParts = [item.exam_time, item.exam_content].filter(
    (x) => x && x !== "待核"
  );
  const examText = examParts.length ? examParts.join(" · ") : "待核";
  return `
    <div class="schedule-lines">
      <div class="sch-row"><span class="sch-tag">报名</span><span>${escapeHtml(item.apply_window)}</span></div>
      <div class="sch-row"><span class="sch-tag">考试</span><span>${escapeHtml(examText)}</span></div>
    </div>
  `;
}

function renderTableBlock(list) {
  const rows = list
    .map((item) => {
      const badge = evaluateBadge(item);
      const p = getProgress(item.id);
      const rowCls = [
        badge.urgent ? "row-urgent" : "",
        p.status === "放弃" ? "row-dropped" : "",
      ]
        .filter(Boolean)
        .join(" ");

      return `
        <tr class="${rowCls}" data-row-id="${escapeHtml(item.id)}">
          <td>
            <span class="time-main">${escapeHtml(item.time_node)}</span>
            <span class="plan-pill ${badge.cls}">${escapeHtml(badge.text)}</span>
          </td>
          <td>
            <div class="name-head">
              <span class="name-title">${escapeHtml(item.name)}</span>
              <span class="cat-badge cat-${escapeHtml(item.category)}">${escapeHtml(item.category)}</span>
            </div>
            <div class="loc-line">📍 ${escapeHtml(item.location)}</div>
            ${renderStatusNoteChips(item)}
          </td>
          <td>${escapeHtml(item.roles_scale)}</td>
          <td>${renderExamLine(item)}</td>
          <td>${renderLinkCell(item)}</td>
          <td>${renderActionCell(item)}</td>
        </tr>
      `;
    })
    .join("");

  return `
    <div class="plan-table-wrap">
      <table class="plan-table">
        <thead>
          <tr>
            <th class="col-time">时间节点</th>
            <th class="col-name">项目名称 · 地点 · 备注</th>
            <th class="col-role">岗位 / 规模</th>
            <th class="col-exam">报名与考试安排</th>
            <th class="col-link">官方入口</th>
            <th class="col-action">我的处理</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

function renderCardsBlock(list) {
  const cards = list
    .map((item) => {
      const badge = evaluateBadge(item);
      const p = getProgress(item.id);
      const cardCls = [
        "plan-card",
        badge.urgent ? "row-urgent" : "",
        p.status === "放弃" ? "row-dropped" : "",
      ]
        .filter(Boolean)
        .join(" ");
      const longExam = String(item.exam_content || "").length > 14;

      return `
        <article class="${cardCls}" data-row-id="${escapeHtml(item.id)}">
          <div class="plan-card-head">
            <div>
              <div class="name-head">
                <span class="name-title">${escapeHtml(item.name)}</span>
                <span class="cat-badge cat-${escapeHtml(item.category)}">${escapeHtml(item.category)}</span>
              </div>
              <div class="loc-line">📍 ${escapeHtml(item.location)}</div>
              ${renderStatusNoteChips(item)}
            </div>
            <div class="plan-card-right">
              <span class="time-main">${escapeHtml(item.time_node)}</span>
              <span class="plan-pill ${badge.cls}">${escapeHtml(badge.text)}</span>
            </div>
          </div>

          <div class="plan-card-body">
            <div class="card-role-text">${escapeHtml(item.roles_scale)}</div>
            <div class="card-exam-grid">
              <div class="sch-row"><span class="sch-tag">报名</span><span>${escapeHtml(item.apply_window)}</span></div>
              <div class="sch-row"><span class="sch-tag">考试</span><span>${escapeHtml(item.exam_time)}</span></div>
              <div class="sch-row ${longExam ? "full" : ""}"><span class="sch-tag">内容</span><span>${escapeHtml(item.exam_content)}</span></div>
            </div>
          </div>

          <div class="plan-card-foot">
            ${renderLinkCell(item)}
            ${renderActionCell(item)}
          </div>
        </article>
      `;
    })
    .join("");

  return `<div class="plan-cards">${cards}</div>`;
}

function renderList() {
  const list = getFilteredItems();
  el.summary.textContent = `显示 ${list.length} / ${state.items.length} 条`;
  if (!list.length) {
    el.content.innerHTML = `<div class="empty-state"><p>当前筛选条件下没有匹配的日程项。</p></div>`;
    return;
  }

  const liveItems = list.filter((x) => !x.is_forecast && !x.auto_discovered);
  const autoItems = list.filter((x) => x.auto_discovered);
  const forecastItems = list.filter((x) => x.is_forecast);
  const renderBlock = state.view === "table" ? renderTableBlock : renderCardsBlock;

  const sections = [];
  if (liveItems.length) {
    sections.push(`
      <div class="plan-group">
        <div class="plan-group-header">
          <h2 class="plan-group-title">🔥 今年已发公告 · 个人整理 <span class="group-count-badge">${liveItems.length} 项</span></h2>
          <span class="muted">按截止时间从近到远排序</span>
        </div>
        ${renderBlock(liveItems)}
      </div>
    `);
  }
  if (autoItems.length) {
    sections.push(`
      <div class="plan-group">
        <div class="plan-group-header">
          <h2 class="plan-group-title">✨ 每日自动检索 · 类似高匹配机会 <span class="group-count-badge">${autoItems.length} 项</span></h2>
          <span class="muted">每天 08:30 / 20:30 自动同步央行系、部委/省市事业编、核心央企院所与目标银行</span>
        </div>
        ${renderBlock(autoItems)}
      </div>
    `);
  }
  if (forecastItems.length) {
    sections.push(`
      <div class="plan-group">
        <div class="plan-group-header">
          <h2 class="plan-group-title">📅 2027 往年节奏预测 · 提前关注 <span class="group-count-badge">${forecastItems.length} 项</span></h2>
          <span class="muted">带 * 为按 2026 年节奏预测，具体以 2027 当年公告为准</span>
        </div>
        ${renderBlock(forecastItems)}
      </div>
    `);
  }
  el.content.innerHTML = sections.join("");
}

function renderNotesSection() {
  const bankLine = state.notes.find((n) => n.startsWith("银行秋招："));
  const otherNotes = state.notes.filter((n) => n !== bankLine);

  if (bankLine) {
    const segments = bankLine
      .replace(/^银行秋招：/, "")
      .split("；")
      .map((s) => s.trim())
      .filter(Boolean);
    el.autumnBankBar.innerHTML = segments
      .map((seg) => {
        let cls = "";
        if (seg.includes("已offer")) cls = "stage-offer";
        else if (seg.includes("终面")) cls = "stage-final";
        return `<span class="bank-stage-pill ${cls}"><b>秋招进度</b>${escapeHtml(seg)}</span>`;
      })
      .join("");
  } else {
    el.autumnBankBar.innerHTML = "";
  }

  el.notes.innerHTML = otherNotes.map((n) => `<li>${escapeHtml(n)}</li>`).join("");
}

function syncViewButtons() {
  document.querySelectorAll(".view-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.view);
  });
}

function exportCsv() {
  const headers = [
    "时间节点",
    "名称",
    "类别",
    "地点",
    "岗位/规模",
    "链接",
    "报名时间",
    "考试时间",
    "考试内容",
    "状态/备注",
    "我的处理",
  ];
  const esc = (v) => {
    const s = String(v ?? "");
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [headers.map(esc).join(",")];
  for (const item of state.items) {
    const p = getProgress(item.id);
    const myAction = [p.status, p.memo].filter(Boolean).join("｜");
    lines.push(
      [
        item.time_node,
        item.name,
        item.category,
        item.location,
        item.roles_scale,
        item.link,
        item.apply_window,
        item.exam_time,
        item.exam_content,
        item.status_note,
        myAction,
      ]
        .map(esc)
        .join(",")
    );
  }
  const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `2027重点日程表_${state.updatedAt || "export"}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
  showToast("已导出含“我的处理”列的 CSV 文件");
}

function openBackupModal() {
  el.backupTextarea.value = JSON.stringify(state.progress, null, 2);
  el.backupModal.classList.remove("hidden");
}

function closeBackupModal() {
  el.backupModal.classList.add("hidden");
}

function bindEvents() {
  el.search.addEventListener("input", () => {
    state.filters.query = el.search.value;
    renderList();
  });

  el.stageFilter.addEventListener("change", () => {
    state.filters.stage = el.stageFilter.value;
    renderList();
  });

  el.actionFilter.addEventListener("change", () => {
    state.filters.action = el.actionFilter.value;
    renderList();
  });

  el.resetBtn.addEventListener("click", () => {
    state.filters.query = "";
    state.filters.categories.clear();
    state.filters.stage = "all";
    state.filters.action = "all";
    el.search.value = "";
    el.stageFilter.value = "all";
    el.actionFilter.value = "all";
    renderCategoryTabs();
    renderList();
  });

  el.catTabs.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cat]");
    if (!btn) return;
    const cat = btn.dataset.cat;
    if (cat === "全部") {
      state.filters.categories.clear();
    } else if (state.filters.categories.has(cat)) {
      state.filters.categories.delete(cat);
    } else {
      state.filters.categories.add(cat);
    }
    renderCategoryTabs();
    renderList();
  });

  document.querySelectorAll(".view-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.view = btn.dataset.view;
      syncViewButtons();
      renderList();
    });
  });

  el.content.addEventListener("change", (e) => {
    const sel = e.target.closest("[data-action-id]");
    if (!sel) return;
    const id = sel.dataset.actionId;
    const val = sel.value;
    setProgress(id, { status: val });
    sel.className = `action-select ${val ? `st-${val}` : ""}`;
    const row = sel.closest("[data-row-id]");
    if (row) {
      row.classList.toggle("row-dropped", val === "放弃");
    }
    if (state.filters.action !== "all") {
      renderList();
    }
  });

  el.content.addEventListener("input", (e) => {
    const inp = e.target.closest("[data-memo-id]");
    if (!inp) return;
    setProgress(inp.dataset.memoId, { memo: inp.value });
  });

  el.content.addEventListener("click", async (e) => {
    const copyBtn = e.target.closest("[data-copy-email]");
    if (!copyBtn) return;
    const email = copyBtn.dataset.copyEmail;
    try {
      await navigator.clipboard.writeText(email);
      showToast(`已复制邮箱：${email}`);
    } catch {
      showToast(`投递邮箱：${email}`);
    }
  });

  el.exportCsvBtn.addEventListener("click", exportCsv);
  el.backupBtn.addEventListener("click", openBackupModal);

  el.backupCopyBtn.addEventListener("click", async () => {
    el.backupTextarea.value = JSON.stringify(state.progress, null, 2);
    try {
      await navigator.clipboard.writeText(el.backupTextarea.value);
      showToast("已复制进度备份 JSON");
    } catch {
      el.backupTextarea.select();
      showToast("请按 Ctrl+C 复制选中内容");
    }
  });

  el.backupImportBtn.addEventListener("click", () => {
    try {
      const parsed = JSON.parse(el.backupTextarea.value || "{}");
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("格式无效");
      }
      state.progress = parsed;
      saveProgress();
      updateStats();
      renderList();
      closeBackupModal();
      showToast("已成功导入进度");
    } catch {
      showToast("导入失败：请粘贴有效的进度 JSON");
    }
  });

  el.backupClearBtn.addEventListener("click", () => {
    state.progress = {};
    saveProgress();
    el.backupTextarea.value = "{}";
    updateStats();
    renderList();
    showToast("已清空本地标记");
  });

  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-close-backup='true']")) {
      closeBackupModal();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeBackupModal();
  });
}

async function bootstrap() {
  initTheme();
  loadProgress();
  syncViewButtons();
  bindEvents();

  try {
    const resp = await fetch("./data/plan.json", { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    state.items = data.items || [];
    state.notes = data.notes || [];
    state.updatedAt = data.updated_at || "";
    state.autoUpdatedAt = data.auto_updated_at || "";

    if (data.title) el.title.textContent = data.title;
    if (data.subtitle) el.subtitle.textContent = data.subtitle;
    if (state.autoUpdatedAt) {
      el.updated.textContent = `自动检索于 ${state.autoUpdatedAt.slice(0, 16).replace("T", " ")}`;
    } else if (state.updatedAt) {
      el.updated.textContent = `整理于 ${state.updatedAt}`;
    }

    renderNotesSection();
    updateStats();
    renderCategoryTabs();
    renderList();
  } catch (err) {
    el.summary.textContent = "加载失败";
    el.content.innerHTML = `<div class="empty-state"><p>未能读取 <code>data/plan.json</code>（${escapeHtml(err.message)}）</p></div>`;
  }
}

bootstrap();
