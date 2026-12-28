const EMPLOYER_TYPES = [
  { key: "all", label: "全部单位" },
  { key: "central_soe", label: "央企" },
  { key: "local_soe", label: "国企" },
  { key: "public_institution", label: "事业单位" },
  { key: "private", label: "私企/民企" },
  { key: "foreign", label: "外企" },
];

const EMPLOYER_LABEL_MAP = Object.fromEntries(EMPLOYER_TYPES.map((t) => [t.key, t.label]));

const THEME_KEY = "baofulc2027_theme_v1";
const CLOSING_SOON_MS = 7 * 24 * 60 * 60 * 1000;

const CITY_ALIAS_MAP = {
  beijing: "北京",
  shanghai: "上海",
  shenzhen: "深圳",
  guangzhou: "广州",
  hangzhou: "杭州",
  chengdu: "成都",
  wuhan: "武汉",
  nanjing: "南京",
  suzhou: "苏州",
  xian: "西安",
  "xi'an": "西安",
  chongqing: "重庆",
  hefei: "合肥",
  tianjin: "天津",
  changsha: "长沙",
  wuxi: "无锡",
  xiamen: "厦门",
  qingdao: "青岛",
  zhuhai: "珠海",
  "hong kong": "香港",
  hong: "",
  kong: "香港",
  singapore: "新加坡",
  china: "",
};

function normalizeLocationLabel(raw) {
  const s = String(raw || "").trim().replace(/市$/, "");
  if (!s) return "";
  const low = s.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(CITY_ALIAS_MAP, low)) {
    return CITY_ALIAS_MAP[low];
  }
  return s;
}

const EDUCATION_LABELS = {
  bachelor: "本科+",
  master: "硕士+",
  phd: "博士+",
};

function inferClientEducation(job) {
  if (job.education && EDUCATION_LABELS[job.education]) {
    return job.education;
  }
  const t = `${job.title || ""} ${job.cs_eligible_note || ""} ${job.summary || ""}`.toLowerCase();
  if (["本科", "本硕", "学士", "bachelor", "undergraduate"].some((k) => t.includes(k))) return "bachelor";
  if (["硕士", "硕博", "研究生", "master"].some((k) => t.includes(k))) return "master";
  if (["博士", "博士后", "phd", "ph.d"].some((k) => t.includes(k))) return "phd";
  return "bachelor";
}

const state = {
  jobs: [],
  generatedAt: "",
  siteUrl: "",
  filters: {
    query: "",
    onlyOpen: true,
    employerType: "all",
    batch: "all",
    direction: "all",
    location: "all",
    education: "all",
    status: "all",
    sort: "deadline_asc",
  },
};

const el = {
  siteTitle: document.getElementById("site-title"),
  footerDomain: document.getElementById("footer-domain"),
  rssBtn: document.getElementById("rss-btn"),
  rssModal: document.getElementById("rss-modal"),
  rssUrlInput: document.getElementById("rss-url-input"),
  rssCopyBtn: document.getElementById("rss-copy-btn"),
  themeToggle: document.getElementById("theme-toggle"),
  statOpen: document.getElementById("stat-open"),
  statSoon: document.getElementById("stat-soon"),
  statPublic: document.getElementById("stat-public"),
  statPrivate: document.getElementById("stat-private"),
  searchInput: document.getElementById("search-input"),
  onlyOpenToggle: document.getElementById("only-open-toggle"),
  employerTabs: document.getElementById("employer-tabs"),
  batchFilter: document.getElementById("batch-filter"),
  directionFilter: document.getElementById("direction-filter"),
  locationFilter: document.getElementById("location-filter"),
  educationFilter: document.getElementById("education-filter"),
  statusFilter: document.getElementById("status-filter"),
  sortSelect: document.getElementById("sort-select"),
  resetFilters: document.getElementById("reset-filters"),
  resultSummary: document.getElementById("result-summary"),
  lastUpdated: document.getElementById("last-updated"),
  jobsContainer: document.getElementById("jobs-container"),
  modal: document.getElementById("detail-modal"),
  modalBadges: document.getElementById("modal-badges"),
  modalTitle: document.getElementById("modal-title"),
  modalCompany: document.getElementById("modal-company"),
  modalBody: document.getElementById("modal-body"),
  modalFooter: document.getElementById("modal-footer"),
  toast: document.getElementById("toast"),
};

function initTheme() {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved === "dark") {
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

let toastTimer = null;
function showToast(msg) {
  el.toast.textContent = msg;
  el.toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.add("hidden"), 2600);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function parseDate(isoStr) {
  if (!isoStr) return null;
  const dt = new Date(isoStr);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

function formatDateTime(isoStr) {
  const dt = parseDate(isoStr);
  if (!dt) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

/** 浏览器端实时重算岗位状态与倒计时，避免静态页面时间过期 */
function evaluateLiveStatus(job) {
  const now = Date.now();
  if (job.closed_reason) {
    return { status: "closed", badge: "已截止", countdown: job.closed_reason, canApply: false };
  }
  const startDt = parseDate(job.apply_start_at);
  const endDt = parseDate(job.deadline_at);

  if (startDt && now < startDt.getTime()) {
    const diffDays = Math.ceil((startDt.getTime() - now) / (24 * 3600 * 1000));
    return {
      status: "upcoming",
      badge: `${diffDays}天后开启`,
      countdown: `开投：${formatDateTime(job.apply_start_at)}`,
      canApply: false,
    };
  }

  if (endDt) {
    const diffMs = endDt.getTime() - now;
    if (diffMs <= 0) {
      return { status: "closed", badge: "已截止", countdown: "已过截止时间", canApply: false };
    }
    const days = Math.floor(diffMs / (24 * 3600 * 1000));
    const hours = Math.floor((diffMs % (24 * 3600 * 1000)) / (3600 * 1000));
    if (diffMs <= CLOSING_SOON_MS) {
      const badge = days === 0 ? `剩 ${Math.max(1, hours)} 小时` : `剩 ${days} 天截止`;
      return {
        status: "closing_soon",
        badge,
        countdown: days === 0 ? `今日截止（剩 ${Math.max(1, hours)} 小时）` : `距截止剩 ${days} 天 ${hours} 小时`,
        canApply: true,
      };
    }
    return {
      status: "open",
      badge: "可投递",
      countdown: `距截止剩 ${days} 天`,
      canApply: true,
    };
  }

  if (job.apply_status === "closed") {
    return { status: "closed", badge: "已截止", countdown: "已关闭", canApply: false };
  }
  if (job.deadline_type === "rolling" || job.deadline_type === "batch") {
    return { status: "open", badge: "可投递", countdown: "招满即止 / 滚动录用", canApply: true };
  }
  return { status: "unknown", badge: "待核实", countdown: "请以官网公告为准", canApply: true };
}

function hydrateJobs(rawJobs) {
  return rawJobs.map((job) => {
    const normalizedType = job.employer_type === "other" ? "private" : job.employer_type;
    const normalizedLocations = [
      ...new Set((job.locations || []).map(normalizeLocationLabel).filter(Boolean)),
    ];
    const education = inferClientEducation(job);
    return {
      ...job,
      employer_type: normalizedType,
      employer_type_label: EMPLOYER_LABEL_MAP[normalizedType] || "私企/民企",
      normalizedLocations,
      education,
      educationLabel: EDUCATION_LABELS[education] || "",
      live: evaluateLiveStatus(job),
    };
  });
}

function populateDynamicFilters() {
  const batches = [...new Set(state.jobs.map((j) => j.batch).filter(Boolean))];
  const directions = [...new Set(state.jobs.flatMap((j) => j.directions || []))];

  const locCounts = new Map();
  for (const j of state.jobs) {
    for (const loc of j.normalizedLocations || []) {
      locCounts.set(loc, (locCounts.get(loc) || 0) + 1);
    }
  }
  const locations = [...locCounts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "zh-CN"));

  el.batchFilter.innerHTML =
    '<option value="all">全部批次</option>' +
    batches.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join("");

  el.directionFilter.innerHTML =
    '<option value="all">全部方向</option>' +
    directions.map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`).join("");

  el.locationFilter.innerHTML =
    '<option value="all">全部地点</option>' +
    locations
      .map(([loc, cnt]) => `<option value="${escapeHtml(loc)}">${escapeHtml(loc)} (${cnt})</option>`)
      .join("");

  const eduCounts = { bachelor: 0, master: 0, phd: 0 };
  for (const j of state.jobs) {
    if (eduCounts[j.education] !== undefined) eduCounts[j.education] += 1;
  }
  el.educationFilter.innerHTML = `
    <option value="all">全部学历</option>
    <option value="bachelor">本科+ (${eduCounts.bachelor})</option>
    <option value="master">硕士+ (${eduCounts.master})</option>
    <option value="phd">博士+ (${eduCounts.phd})</option>
  `;
}

function updateTopStats() {
  const openList = state.jobs.filter((j) => j.live.canApply);
  const soonList = state.jobs.filter((j) => j.live.status === "closing_soon");
  const publicList = openList.filter((j) =>
    ["central_soe", "local_soe", "public_institution"].includes(j.employer_type)
  );
  const privateList = openList.filter((j) => ["private", "foreign"].includes(j.employer_type));

  el.statOpen.textContent = String(openList.length);
  el.statSoon.textContent = String(soonList.length);
  el.statPublic.textContent = String(publicList.length);
  el.statPrivate.textContent = String(privateList.length);
}

function renderEmployerTabs() {
  const basePool = state.filters.onlyOpen ? state.jobs.filter((j) => j.live.canApply) : state.jobs;
  el.employerTabs.innerHTML = EMPLOYER_TYPES.map((t) => {
    const count =
      t.key === "all" ? basePool.length : basePool.filter((j) => j.employer_type === t.key).length;
    const active = state.filters.employerType === t.key ? "active" : "";
    return `
      <button type="button" class="emp-tab ${active}" data-emp-type="${t.key}">
        <span>${t.label}</span>
        <span class="tab-num">${count}</span>
      </button>
    `;
  }).join("");
}

function getFilteredJobs() {
  const f = state.filters;
  const q = f.query.trim().toLowerCase();

  let list = state.jobs.filter((job) => {
    if (f.onlyOpen && !job.live.canApply) return false;
    if (f.employerType !== "all" && job.employer_type !== f.employerType) return false;
    if (f.batch !== "all" && job.batch !== f.batch) return false;
    if (f.direction !== "all" && !(job.directions || []).includes(f.direction)) return false;
    if (f.location !== "all" && !(job.normalizedLocations || []).includes(f.location)) return false;
    if (f.education !== "all" && job.education !== f.education) return false;
    if (f.status !== "all" && job.live.status !== f.status) return false;
    if (q) {
      const haystack = [
        job.company_name,
        job.employer_type_label,
        ...(job.employer_tags || []),
        job.title,
        job.batch,
        ...(job.directions || []),
        ...(job.locations || []),
        job.cs_eligible_note,
        job.summary,
      ]
        .join(" ")
        .toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    return true;
  });

  const empOrder = {
    central_soe: 1,
    local_soe: 2,
    public_institution: 3,
    private: 4,
    foreign: 5,
    other: 6,
  };

  list.sort((a, b) => {
    if (a.live.status === "closed" && b.live.status !== "closed") return 1;
    if (a.live.status !== "closed" && b.live.status === "closed") return -1;

    if (f.sort === "deadline_asc") {
      const da = parseDate(a.deadline_at)?.getTime() ?? Number.MAX_SAFE_INTEGER;
      const db = parseDate(b.deadline_at)?.getTime() ?? Number.MAX_SAFE_INTEGER;
      if (da !== db) return da - db;
      return (parseDate(b.published_at)?.getTime() ?? 0) - (parseDate(a.published_at)?.getTime() ?? 0);
    }
    if (f.sort === "employer_type") {
      const ea = empOrder[a.employer_type] ?? 99;
      const eb = empOrder[b.employer_type] ?? 99;
      if (ea !== eb) return ea - eb;
      return (parseDate(b.published_at)?.getTime() ?? 0) - (parseDate(a.published_at)?.getTime() ?? 0);
    }
    return (parseDate(b.published_at)?.getTime() ?? 0) - (parseDate(a.published_at)?.getTime() ?? 0);
  });

  return list;
}

function renderPrimaryAction(job) {
  if (!job.live.canApply) {
    const label = job.live.status === "upcoming" ? "尚未开启" : "已截止";
    return `<span class="btn-disabled">${label}</span>`;
  }
  if (job.apply_method === "email" && job.apply_email) {
    return `<button type="button" class="btn-primary" data-copy-email="${escapeHtml(job.dedup_key)}">复制投递邮箱</button>`;
  }
  if (job.apply_method === "notice_only") {
    const url = job.apply_url || job.source_url;
    return `<a class="btn-primary" href="${escapeHtml(url)}" target="_blank" rel="noopener">查看公告报名 ↗</a>`;
  }
  const url = job.apply_url || job.source_url;
  return `<a class="btn-primary" href="${escapeHtml(url)}" target="_blank" rel="noopener">立即投递 ↗</a>`;
}

function renderJobCard(job) {
  const empLabel = EMPLOYER_LABEL_MAP[job.employer_type] || job.employer_type_label || "私企/民企";
  const deadlineText = job.deadline_at
    ? formatDateTime(job.deadline_at)
    : job.deadline_type === "rolling"
    ? "招满即止"
    : "详见官方公告";

  const urgentCls = job.live.status === "closing_soon" ? "deadline-urgent" : "";
  const closedCls = job.live.status === "closed" ? "is-closed" : "";
  const displayLocs = job.normalizedLocations?.length ? job.normalizedLocations : job.locations || [];
  const cities = displayLocs.slice(0, 4);
  const dirs = (job.directions || []).slice(0, 4);

  return `
    <article class="job-card ${closedCls}" data-job-key="${escapeHtml(job.dedup_key)}">
      <div class="status-col">
        <span class="status-badge status-${escapeHtml(job.live.status)}">${escapeHtml(job.live.badge)}</span>
        <span class="batch-pill">${escapeHtml(job.batch)}</span>
      </div>

      <div class="info-col">
        <div class="company-row">
          <span class="company-name">${escapeHtml(job.company_name)}</span>
          <span class="emp-badge emp-${escapeHtml(job.employer_type)}">${escapeHtml(empLabel)}</span>
          ${(job.employer_tags || [])
            .filter((t) => t !== empLabel)
            .slice(0, 2)
            .map((t) => `<span class="tag">${escapeHtml(t)}</span>`)
            .join("")}
        </div>
        <h3 class="job-title" data-open-detail="${escapeHtml(job.dedup_key)}">${escapeHtml(job.title)}</h3>
        <div class="tags-row">
          ${job.educationLabel ? `<span class="tag tag-edu">🎓 ${escapeHtml(job.educationLabel)}</span>` : ""}
          ${dirs.map((d) => `<span class="tag">${escapeHtml(d)}</span>`).join("")}
          ${cities.map((c) => `<span class="tag tag-city">📍 ${escapeHtml(c)}</span>`).join("")}
          ${displayLocs.length > 4 ? `<span class="tag">+${displayLocs.length - 4}城</span>` : ""}
        </div>
        <p class="cs-note" title="${escapeHtml(job.cs_eligible_note)}">
          CS专业要求：${escapeHtml(job.cs_eligible_note || "计算机及相关专业可投")}
        </p>
      </div>

      <div class="deadline-col">
        <span class="deadline-main ${urgentCls}">截止：${escapeHtml(deadlineText)}</span>
        <span class="deadline-sub">${escapeHtml(job.live.countdown)}</span>
        <span class="deadline-sub">核验：${escapeHtml(formatDateTime(job.last_verified_at) || "今日")}</span>
      </div>

      <div class="action-col">
        ${renderPrimaryAction(job)}
        <div class="action-subrow">
          <button type="button" class="btn-secondary" data-open-detail="${escapeHtml(job.dedup_key)}">详情</button>
          <a class="btn-secondary" href="${escapeHtml(job.source_url)}" target="_blank" rel="noopener">原公告 ↗</a>
        </div>
      </div>
    </article>
  `;
}

function renderBoard() {
  renderEmployerTabs();
  const list = getFilteredJobs();
  el.resultSummary.textContent = `共筛选出 ${list.length} 个计算机可投递校招项目（总库 ${state.jobs.length} 条）`;

  if (list.length === 0) {
    el.jobsContainer.innerHTML = `
      <div class="empty-state">
        <p>当前筛选条件下暂无匹配岗位。</p>
        <p class="muted">可以尝试取消勾选「仅看当前可投递」或切换其他单位性质。</p>
      </div>
    `;
    return;
  }
  el.jobsContainer.innerHTML = list.map(renderJobCard).join("");
}

function openDetailModal(dedupKey) {
  const job = state.jobs.find((j) => j.dedup_key === dedupKey);
  if (!job) return;
  const empLabel = EMPLOYER_LABEL_MAP[job.employer_type] || job.employer_type_label || "私企/民企";

  el.modalBadges.innerHTML = `
    <span class="status-badge status-${escapeHtml(job.live.status)}">${escapeHtml(job.live.badge)}</span>
    <span class="emp-badge emp-${escapeHtml(job.employer_type)}">${escapeHtml(empLabel)}</span>
    <span class="batch-pill">${escapeHtml(job.batch)}</span>
  `;
  el.modalTitle.textContent = job.title;
  el.modalCompany.textContent = `${job.company_name} · 来源：${job.source_name}`;

  const deadlineText = job.deadline_at
    ? formatDateTime(job.deadline_at)
    : job.deadline_type === "rolling"
    ? "招满即止"
    : "详见官网";

  const emailBlock = job.apply_email
    ? `<div class="email-box">
        <div><strong>投递邮箱：</strong>${escapeHtml(job.apply_email)}</div>
        ${job.email_subject_tpl ? `<div><strong>建议邮件主题：</strong>${escapeHtml(job.email_subject_tpl)}</div>` : ""}
      </div>`
    : "";

  el.modalBody.innerHTML = `
    <div class="detail-grid">
      <div class="detail-block">
        <h4>当前是否可投递</h4>
        <p><strong>${escapeHtml(job.live.badge)}</strong>（${escapeHtml(job.live.countdown)}）</p>
      </div>
      <div class="detail-block">
        <h4>截止时间（北京时间）</h4>
        <p>${escapeHtml(deadlineText)}</p>
      </div>
      <div class="detail-block">
        <h4>工作城市</h4>
        <p>${escapeHtml((job.locations || []).join(" / ") || "全国多地 / 详见官网")}</p>
      </div>
      <div class="detail-block">
        <h4>岗位方向与学历要求</h4>
        <p>${escapeHtml((job.directions || []).join(" / ") || "通用科技")}${job.educationLabel ? ` · ${escapeHtml(job.educationLabel)}` : ""}</p>
      </div>
    </div>

    <div class="detail-block">
      <h4>计算机专业可投说明</h4>
      <p>${escapeHtml(job.cs_eligible_note || "计算机及相关专业可投")}</p>
    </div>

    <div class="detail-block">
      <h4>核心要点摘要</h4>
      <p>${escapeHtml(job.summary || "暂无额外摘要，请点击下方原公告链接查看详情。")}</p>
    </div>

    ${emailBlock}
  `;

  el.modalFooter.innerHTML = `
    <a class="btn-secondary" href="${escapeHtml(job.source_url)}" target="_blank" rel="noopener">查看原始公告 ↗</a>
    ${renderPrimaryAction(job)}
  `;

  el.modal.classList.remove("hidden");
}

function closeDetailModal() {
  el.modal.classList.add("hidden");
}

function getRssUrl() {
  if (state.siteUrl && state.siteUrl.startsWith("http")) {
    return `${state.siteUrl.replace(/\/$/, "")}/rss.xml`;
  }
  return new URL("./rss.xml", window.location.href).href;
}

function openRssModal() {
  el.rssUrlInput.value = getRssUrl();
  el.rssModal.classList.remove("hidden");
}

function closeRssModal() {
  el.rssModal.classList.add("hidden");
}

async function copyRssUrl() {
  const url = getRssUrl();
  try {
    await navigator.clipboard.writeText(url);
    showToast("已复制 RSS 订阅地址，可粘贴到阅读器或机器人");
  } catch {
    el.rssUrlInput.select();
    showToast(`请手动复制：${url}`);
  }
}

async function copyEmailForJob(dedupKey) {
  const job = state.jobs.find((j) => j.dedup_key === dedupKey);
  if (!job || !job.apply_email) return;
  try {
    await navigator.clipboard.writeText(job.apply_email);
    const tip = job.email_subject_tpl
      ? `已复制邮箱 ${job.apply_email}（主题建议：${job.email_subject_tpl}）`
      : `已复制投递邮箱：${job.apply_email}`;
    showToast(tip);
  } catch {
    showToast(`投递邮箱：${job.apply_email}`);
  }
}

function bindEvents() {
  el.rssBtn.addEventListener("click", openRssModal);
  el.rssCopyBtn.addEventListener("click", copyRssUrl);

  el.searchInput.addEventListener("input", (e) => {
    state.filters.query = e.target.value;
    renderBoard();
  });

  el.onlyOpenToggle.addEventListener("change", (e) => {
    state.filters.onlyOpen = e.target.checked;
    if (state.filters.onlyOpen && state.filters.status === "closed") {
      state.filters.status = "all";
      el.statusFilter.value = "all";
    }
    renderBoard();
  });

  el.employerTabs.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-emp-type]");
    if (!btn) return;
    state.filters.employerType = btn.dataset.empType;
    renderBoard();
  });

  el.batchFilter.addEventListener("change", (e) => {
    state.filters.batch = e.target.value;
    renderBoard();
  });

  el.directionFilter.addEventListener("change", (e) => {
    state.filters.direction = e.target.value;
    renderBoard();
  });

  el.locationFilter.addEventListener("change", (e) => {
    state.filters.location = e.target.value;
    renderBoard();
  });

  el.educationFilter.addEventListener("change", (e) => {
    state.filters.education = e.target.value;
    renderBoard();
  });

  el.statusFilter.addEventListener("change", (e) => {
    state.filters.status = e.target.value;
    if (["closed", "upcoming"].includes(state.filters.status) && state.filters.onlyOpen) {
      state.filters.onlyOpen = false;
      el.onlyOpenToggle.checked = false;
    }
    renderBoard();
  });

  el.sortSelect.addEventListener("change", (e) => {
    state.filters.sort = e.target.value;
    renderBoard();
  });

  el.resetFilters.addEventListener("click", () => {
    state.filters = {
      query: "",
      onlyOpen: true,
      employerType: "all",
      batch: "all",
      direction: "all",
      location: "all",
      education: "all",
      status: "all",
      sort: "deadline_asc",
    };
    el.searchInput.value = "";
    el.onlyOpenToggle.checked = true;
    el.batchFilter.value = "all";
    el.directionFilter.value = "all";
    el.locationFilter.value = "all";
    el.educationFilter.value = "all";
    el.statusFilter.value = "all";
    el.sortSelect.value = "deadline_asc";
    renderBoard();
  });

  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-close-modal='true']")) {
      closeDetailModal();
      return;
    }
    if (e.target.closest("[data-close-rss='true']")) {
      closeRssModal();
      return;
    }
    const detailTrigger = e.target.closest("[data-open-detail]");
    if (detailTrigger) {
      openDetailModal(detailTrigger.dataset.openDetail);
      return;
    }
    const emailTrigger = e.target.closest("[data-copy-email]");
    if (emailTrigger) {
      copyEmailForJob(emailTrigger.dataset.copyEmail);
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDetailModal();
      closeRssModal();
    }
  });
}

async function bootstrap() {
  initTheme();
  bindEvents();

  try {
    const resp = await fetch("./data/jobs.json", { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    state.jobs = hydrateJobs(data.jobs || []);
    state.generatedAt = data.generated_at || "";
    state.siteUrl = data.site_url || "";

    if (data.site_title) {
      el.siteTitle.textContent = data.site_title;
      document.title = `${data.site_title} | 央国企·事业单位·私企·外企自动更新`;
    }
    if (state.siteUrl) {
      try {
        el.footerDomain.textContent = new URL(state.siteUrl).host;
      } catch {
        el.footerDomain.textContent = state.siteUrl;
      }
    }
    el.lastUpdated.textContent = state.generatedAt
      ? `最近自动更新：${formatDateTime(state.generatedAt)}`
      : "";

    populateDynamicFilters();
    updateTopStats();
    renderBoard();
  } catch (err) {
    el.resultSummary.textContent = "加载数据失败";
    el.jobsContainer.innerHTML = `
      <div class="empty-state">
        <p>未能读取 <code>site/data/jobs.json</code>（${escapeHtml(err.message)}）</p>
        <p class="muted">请先运行 <code>python crawler/run_pipeline.py --seed-demo</code> 生成数据，再通过 <code>python server.py</code> 预览。</p>
      </div>
    `;
  }
}

bootstrap();
