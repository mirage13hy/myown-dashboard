const DEAL_CATEGORIES = ["AI·구독", "게임·콘솔", "디지털·가전", "상품권·이용권", "항공·여행"];
const LOCAL_SCRAP_KEY = "myown_dash_scraps_v1";
const GIST_SYNC_KEY = "myown_dash_gist_sync_v1";
const PIN_AUTH_KEY = "myown_dash_pin_exp_v1";
const PIN_HASH = "d2c3f2c1"; // lightweight gate for static Pages hosting

function simplePinCheck(val) {
  let h = 2166136261;
  for (let i = 0; i < val.length; i++) {
    h ^= val.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16) === PIN_HASH;
}

function initPinGate() {
  const gate = document.getElementById("pinGate");
  const form = document.getElementById("pinForm");
  const input = document.getElementById("pinInput");
  const err = document.getElementById("pinError");
  if (!gate || !form) return true;

  const isLocal = ["localhost", "127.0.0.1", ""].includes(window.location.hostname);
  const exp = Number(localStorage.getItem(PIN_AUTH_KEY) || "0");
  if (isLocal || exp > Date.now()) {
    gate.classList.add("hidden");
    return true;
  }

  gate.classList.remove("hidden");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (simplePinCheck(input.value.trim())) {
      localStorage.setItem(PIN_AUTH_KEY, String(Date.now() + 30 * 24 * 60 * 60 * 1000));
      gate.classList.add("hidden");
      if (initPinGate()) {
  loadAllData();
}
    } else {
      err.classList.remove("hidden");
      input.value = "";
      input.focus();
    }
  });
  return false;
}

const TRADING_CONFIG_KEY = "myown_dash_trading_cfg_v1";
const TRADING_GH_TOKEN_KEY = "myown_dash_trading_gh_token_v1";
const TRADING_REPO = "mirage13hy/myown-dashboard";
const SEEN_IDS_KEY = "myown_dash_seen_ids_v1";
const TRACKED_TABS = ["hot", "ai", "deals", "games", "reddit", "economy"];

const state = {
  tab: "hot",
  filter: "all",
  dealToggles: new Set(),
  hotData: { updated_at: "", cross_topics: [], posts: [], source_status: {} },
  aiData: { updated_at: "", posts: [], source_status: {} },
  dealsData: { updated_at: "", posts: [], source_status: {} },
  gamesData: { updated_at: "", posts: [], source_status: {} },
  redditData: { updated_at: "", posts: [], source_status: {} },
  economyData: { updated_at: "", markets: [], market_brief: "", videos: [] },
  healthData: null,
  tradingData: { updated_at: "", env_label: "키움 모의투자", active_config: null, market: {}, account: {}, holdings: [], intraday_status: {}, intraday_replay: {}, benchmarks: {}, equity_history: [], recent_trades: [], daily_journal: [] },
  tradingConfig: { mode: "hybrid", total_budget_krw: 5000000, etf_ratio_pct: 60, intraday_ratio_pct: 40, auto_execute: false, monitor_start_kst: "08:55", trade_start_kst: "09:00", eod_etf_time_kst: "15:10", eod_flatten_kst: "15:15", updated_at: "" },
  scraps: [],
  seenIds: {},
  newIdsByTab: {},
  scrollY: 0,
  currentPostId: null,
};

const els = {
  updatedAt: document.getElementById("updatedAt"),
  mainTabs: document.getElementById("mainTabs"),
  listView: document.getElementById("listView"),
  detailView: document.getElementById("detailView"),
  filterBar: document.getElementById("filterBar"),
  crossTopicSection: document.getElementById("crossTopicSection"),
  marketSection: document.getElementById("marketSection"),
  tradingSection: document.getElementById("tradingSection"),
  postList: document.getElementById("postList"),
  backBtn: document.getElementById("backBtn"),
  detailStarBtn: document.getElementById("detailStarBtn"),
  originalLink: document.getElementById("originalLink"),
  detailContent: document.getElementById("detailContent"),
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function fetchJson(path, fallback) {
  try {
    const res = await fetch(`${path}?t=${Date.now()}`);
    if (!res.ok) return fallback;
    return await res.json();
  } catch {
    return fallback;
  }
}

function getGistConfig() {
  try {
    return JSON.parse(localStorage.getItem(GIST_SYNC_KEY) || "null");
  } catch {
    return null;
  }
}

async function syncScrapsToGist(items) {
  const cfg = getGistConfig();
  if (!cfg || !cfg.token) return;
  try {
    const body = {
      description: "MyOwn Dashboard Scraps Sync",
      public: false,
      files: { "scraps.json": { content: JSON.stringify(items, null, 2) } },
    };
    const url = cfg.gistId
      ? `https://api.github.com/gists/${cfg.gistId}`
      : "https://api.github.com/gists";
    const res = await fetch(url, {
      method: cfg.gistId ? "PATCH" : "POST",
      headers: {
        Authorization: `Bearer ${cfg.token}`,
        Accept: "application/vnd.github+json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
    if (res.ok) {
      const data = await res.json();
      if (data.id && data.id !== cfg.gistId) {
        localStorage.setItem(GIST_SYNC_KEY, JSON.stringify({ ...cfg, gistId: data.id }));
      }
    }
  } catch {}
}

async function loadScrapsFromGist() {
  const cfg = getGistConfig();
  if (!cfg || !cfg.token) return null;
  try {
    if (cfg.gistId) {
      const res = await fetch(`https://api.github.com/gists/${cfg.gistId}`, {
        headers: { Authorization: `Bearer ${cfg.token}`, Accept: "application/vnd.github+json" },
      });
      if (res.ok) {
        const data = await res.json();
        const raw = data.files?.["scraps.json"]?.content;
        if (raw) return JSON.parse(raw);
      }
    } else {
      const res = await fetch("https://api.github.com/gists?per_page=30", {
        headers: { Authorization: `Bearer ${cfg.token}`, Accept: "application/vnd.github+json" },
      });
      if (res.ok) {
        const list = await res.json();
        const found = list.find((g) => g.files && g.files["scraps.json"]);
        if (found) {
          localStorage.setItem(GIST_SYNC_KEY, JSON.stringify({ ...cfg, gistId: found.id }));
          const detail = await fetch(`https://api.github.com/gists/${found.id}`, {
            headers: { Authorization: `Bearer ${cfg.token}`, Accept: "application/vnd.github+json" },
          });
          if (detail.ok) {
            const d = await detail.json();
            const raw = d.files?.["scraps.json"]?.content;
            if (raw) return JSON.parse(raw);
          }
        }
      }
    }
  } catch {}
  return null;
}

async function loadScraps() {
  const gistItems = await loadScrapsFromGist();
  if (Array.isArray(gistItems)) {
    state.scraps = gistItems;
    localStorage.setItem(LOCAL_SCRAP_KEY, JSON.stringify(state.scraps));
    return;
  }
  try {
    const res = await fetch("/.netlify/functions/scraps");
    if (res.ok) {
      const data = await res.json();
      state.scraps = data.items || [];
      localStorage.setItem(LOCAL_SCRAP_KEY, JSON.stringify(state.scraps));
      return;
    }
  } catch {}
  try {
    state.scraps = JSON.parse(localStorage.getItem(LOCAL_SCRAP_KEY) || "[]");
  } catch {
    state.scraps = [];
  }
}

function isScrapped(post) {
  return state.scraps.some((s) => s.id === post.id || s.url === post.url);
}

async function toggleScrap(post, starBtnEl = null) {
  const payload = {
    id: post.id,
    title: post.title,
    url: post.url,
    source: post.source || "슈카월드",
    category: post.category || "",
    time: post.time || "",
    content: post.content || "",
    images: post.images || [],
  };

  const exists = isScrapped(post);
  state.scraps = exists
    ? state.scraps.filter((s) => s.id !== post.id && s.url !== post.url)
    : [{ ...payload, saved_at: new Date().toISOString() }, ...state.scraps];
  localStorage.setItem(LOCAL_SCRAP_KEY, JSON.stringify(state.scraps));

  // 스크롤 위치가 맨 위로 튀지 않도록 해당 버튼만 즉시 갱신
  const nowSaved = !exists;
  if (starBtnEl) {
    starBtnEl.classList.toggle("saved", nowSaved);
    starBtnEl.textContent = nowSaved ? "★" : "☆";
  }
  if (state.currentPostId === post.id) {
    updateDetailStarButton(post);
  }
  if (state.tab === "scraps") {
    const keepY = window.scrollY;
    updateTimestamp();
    renderPostList();
    window.scrollTo({ top: keepY, behavior: "instant" });
  }

  // 비동기 클라우드 동기화 (GitHub Gist 설정 시 또는 Netlify 환경)
  syncScrapsToGist(state.scraps);
  fetch("/.netlify/functions/scraps", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).catch(() => {});
}

async function fetchDataset(name, fallback) {
  try {
    const res = await fetch(`/.netlify/functions/data?name=${encodeURIComponent(name)}&t=${Date.now()}`);
    if (res.ok) return await res.json();
  } catch {}
  return fetchJson(`data/${name}.json`, fallback);
}

function getItemsForTab(tab) {
  if (tab === "hot") return state.hotData.posts || [];
  if (tab === "ai") return state.aiData.posts || [];
  if (tab === "deals") return state.dealsData.posts || [];
  if (tab === "games") return state.gamesData.posts || [];
  if (tab === "reddit") return state.redditData.posts || [];
  if (tab === "scraps") return state.scraps || [];
  if (tab === "economy") return state.economyData.videos || [];
  return [];
}

function loadSeenIds() {
  try {
    const raw = JSON.parse(localStorage.getItem(SEEN_IDS_KEY) || "null");
    if (raw && typeof raw === "object") return raw;
  } catch {}
  return null;
}

function saveSeenIds() {
  try {
    const trimmed = {};
    for (const tab of TRACKED_TABS) {
      const arr = Array.isArray(state.seenIds[tab]) ? state.seenIds[tab] : [];
      trimmed[tab] = arr.slice(0, 600);
    }
    localStorage.setItem(SEEN_IDS_KEY, JSON.stringify(trimmed));
  } catch {}
}

function computeNewPostCounts() {
  const saved = loadSeenIds();
  const isFirstVisit = !saved;
  state.seenIds = saved || {};
  state.newIdsByTab = {};

  for (const tab of TRACKED_TABS) {
    const items = getItemsForTab(tab);
    const currentIds = items.map((p) => p.id).filter(Boolean);
    if (isFirstVisit || !Array.isArray(state.seenIds[tab])) {
      // 최초 방문 시에는 현재 글을 기준선(baseline)으로 저장해 과도한 (N) 도배를 방지
      state.seenIds[tab] = currentIds;
      state.newIdsByTab[tab] = new Set();
    } else {
      const seenSet = new Set(state.seenIds[tab]);
      const newSet = new Set(currentIds.filter((id) => !seenSet.has(id)));
      state.newIdsByTab[tab] = newSet;
    }
  }
  if (isFirstVisit) saveSeenIds();
}

function markTabAsRead(tab) {
  if (!TRACKED_TABS.includes(tab)) return;
  const items = getItemsForTab(tab);
  const currentIds = items.map((p) => p.id).filter(Boolean);
  const merged = new Set([...(state.seenIds[tab] || []), ...currentIds]);
  state.seenIds[tab] = Array.from(merged);
  state.newIdsByTab[tab] = new Set();
  saveSeenIds();
}

function isNewPost(post) {
  if (!post || !post.id) return false;
  const set = state.newIdsByTab[state.tab];
  return Boolean(set && set.has(post.id));
}

function renderTabBadges() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const tab = btn.dataset.tab;
    const oldBadge = btn.querySelector(".tab-new-badge");
    if (oldBadge) oldBadge.remove();
    const count = state.newIdsByTab[tab]?.size || 0;
    if (count > 0 && TRACKED_TABS.includes(tab)) {
      const badge = document.createElement("span");
      badge.className = "tab-new-badge";
      badge.textContent = `+${count}`;
      btn.appendChild(badge);
    }
  });
}

async function loadAllData() {
  const [hot, ai, deals, games, reddit, econ, trading, tradingCfg, health] = await Promise.all([
    fetchDataset("community_hot", state.hotData),
    fetchDataset("community_ai", state.aiData),
    fetchDataset("deals", state.dealsData),
    fetchDataset("games", state.gamesData),
    fetchDataset("reddit", state.redditData),
    fetchDataset("economy_briefing", state.economyData),
    fetchDataset("trading", state.tradingData),
    fetchDataset("trading_config", state.tradingConfig),
    fetchDataset("collector_health", null),
    loadScraps(),
  ]);
  state.hotData = hot;
  state.aiData = ai;
  state.dealsData = deals;
  state.gamesData = games;
  state.redditData = reddit;
  state.economyData = econ;
  state.tradingData = trading;
  state.healthData = health;
  try {
    const localCfg = JSON.parse(localStorage.getItem(TRADING_CONFIG_KEY) || "null");
    state.tradingConfig = { ...state.tradingConfig, ...(tradingCfg || {}), ...(localCfg || {}) };
  } catch {
    state.tradingConfig = { ...state.tradingConfig, ...(tradingCfg || {}) };
  }
  computeNewPostCounts();
  render();
}

function getAllPostsForCurrentTab() {
  return getItemsForTab(state.tab);
}

function findPostById(id) {
  const all = [
    ...(state.hotData.posts || []),
    ...(state.aiData.posts || []),
    ...(state.dealsData.posts || []),
    ...(state.gamesData.posts || []),
    ...(state.redditData.posts || []),
    ...(state.economyData.videos || []),
  ];
  const found = all.find((p) => p.id === id);
  if (found) return found;
  const scrapped = (state.scraps || []).find((s) => s.id === id && s.content);
  return scrapped || null;
}

function renderFilters() {
  if (state.tab === "trading") {
    els.filterBar.classList.add("hidden");
    els.filterBar.innerHTML = "";
    return;
  }
  if (state.tab === "scraps") {
    els.filterBar.classList.remove("hidden");
    const synced = Boolean(getGistConfig()?.token);
    els.filterBar.innerHTML = `
      <button class="chip ${synced ? "active" : ""}" data-scrap-sync="1">${synced ? "☁️ Gist 동기화 켜짐" : "☁️ 기기간 동기화 설정"}</button>
      <button class="chip" data-scrap-export="1">📥 백업(JSON)</button>
      <button class="chip" data-scrap-import="1">📤 복원(JSON)</button>
    `;
    return;
  }

  els.filterBar.classList.remove("hidden");

  const newCount = state.newIdsByTab[state.tab]?.size || 0;
  const markReadChip =
    newCount > 0 && TRACKED_TABS.includes(state.tab)
      ? `<button class="chip chip-action" data-mark-read="1">✓ 새 글 ${newCount}개 읽음 처리</button>`
      : "";

  if (state.tab === "deals") {
    const resetActive = state.dealToggles.size === 0 ? "active" : "";
    const chips = [
      `<button class="chip ${resetActive}" data-deal-reset="1">전체 보기</button>`,
      ...DEAL_CATEGORIES.map((cat) => {
        const on = state.dealToggles.has(cat) ? "active" : "";
        return `<button class="chip chip-toggle ${on}" data-deal-toggle="${esc(cat)}"><span class="dot"></span>${esc(cat)}</button>`;
      }),
    ];
    if (markReadChip) chips.push(markReadChip);
    els.filterBar.innerHTML = chips.join("");
    return;
  }

  const posts = getAllPostsForCurrentTab();
  const sources = ["all", ...new Set(posts.map((p) => p.source))];

  const chips = sources.map((src) => {
    const label = src === "all" ? "전체" : src;
    const active = state.filter === src ? "active" : "";
    return `<button class="chip ${active}" data-filter="${esc(src)}">${esc(label)}</button>`;
  });

  if (state.tab === "hot" && (state.hotData.cross_topics || []).length > 0) {
    const active = state.filter === "__cross__" ? "active" : "";
    chips.splice(
      1,
      0,
      `<button class="chip ${active}" data-filter="__cross__">공동 화제</button>`
    );
  }

  if (markReadChip) chips.push(markReadChip);
  els.filterBar.innerHTML = chips.join("");
}

function renderCrossTopics() {
  const topics = state.hotData.cross_topics || [];
  if (state.tab !== "hot" || topics.length === 0) {
    els.crossTopicSection.classList.add("hidden");
    els.crossTopicSection.innerHTML = "";
    return;
  }

  els.crossTopicSection.classList.remove("hidden");
  const itemsHtml = topics
    .slice(0, 5)
    .map((t) => {
      const pills = (t.posts || [])
        .map(
          (p) =>
            `<button class="cross-pill" data-post-id="${esc(p.id)}">[${esc(
              p.source
            )}] ${esc(p.title)}</button>`
        )
        .join("");
      return `
        <div class="cross-item">
          <div class="cross-keyword">🔥 ${esc(t.topic)} (${(t.sources || []).join(" · ")})</div>
          <div class="cross-links">${pills}</div>
        </div>
      `;
    })
    .join("");

  els.crossTopicSection.innerHTML = `
    <div class="section-title">여러 커뮤니티 동시 화제</div>
    ${itemsHtml}
  `;
}

function renderMarkets() {
  if (state.tab !== "economy") {
    els.marketSection.classList.add("hidden");
    els.marketSection.innerHTML = "";
    return;
  }

  els.marketSection.classList.remove("hidden");
  const markets = state.economyData.markets || [];
  const cards = markets
    .map((m) => {
      const cls = m.change_pct > 0 ? "up" : m.change_pct < 0 ? "down" : "flat";
      const sign = m.change_pct > 0 ? "+" : "";
      const dateBadge = m.date ? ` (${esc(m.date)})` : "";
      return `
        <div class="market-card">
          <div class="market-name">${esc(m.name)}${dateBadge}</div>
          <div class="market-price">${esc(m.price)}</div>
          <div class="market-chg ${cls}">${sign}${esc(m.change_pct)}%</div>
        </div>
      `;
    })
    .join("");

  const brief = state.economyData.market_brief
    ? `<div class="brief-box">${esc(state.economyData.market_brief)}</div>`
    : "";

  els.marketSection.innerHTML = `
    <div class="market-grid">${cards}</div>
    ${brief}
  `;
}

function fmtKrw(v) {
  const n = Math.round(Number(v || 0));
  return n.toLocaleString("ko-KR") + "원";
}

function fmtSignedPct(v) {
  const n = Number(v || 0);
  return (n > 0 ? "+" : "") + n.toFixed(2) + "%";
}

async function syncTradingConfigToCloud(cfg) {
  localStorage.setItem(TRADING_CONFIG_KEY, JSON.stringify(cfg));
  let token = localStorage.getItem(TRADING_GH_TOKEN_KEY) || getGistConfig()?.token || "";
  if (!token) {
    const input = window.prompt(
      "클라우드 자동매매 설정을 GitHub에 반영할 Personal Access Token(repo 권한)을 입력하세요.\n(취소/빈값이면 이 기기 브라우저에만 임시 저장됩니다)",
      ""
    );
    if (input && input.trim()) {
      token = input.trim();
      localStorage.setItem(TRADING_GH_TOKEN_KEY, token);
    }
  }
  if (!token) {
    return { synced: false, msg: "이 브라우저에 저장됨 (GitHub 토큰 입력 시 클라우드 즉시 반영)" };
  }

  try {
    const apiUrl = `https://api.github.com/repos/${TRADING_REPO}/contents/public/data/trading_config.json`;
    const headers = {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "Content-Type": "application/json",
    };
    let sha = undefined;
    const getRes = await fetch(apiUrl, { headers });
    if (getRes.ok) {
      const meta = await getRes.json();
      sha = meta.sha;
    }
    const jsonStr = JSON.stringify(cfg, null, 2);
    const bytes = new TextEncoder().encode(jsonStr);
    let bin = "";
    bytes.forEach((b) => { bin += String.fromCharCode(b); });
    const body = {
      message: `chore(trading): switch mode to ${cfg.mode} (${cfg.etf_ratio_pct}/${cfg.intraday_ratio_pct})`,
      content: btoa(bin),
      branch: "main",
      ...(sha ? { sha } : {}),
    };
    const putRes = await fetch(apiUrl, { method: "PUT", headers, body: JSON.stringify(body) });
    if (!putRes.ok) {
      return { synced: false, msg: `GitHub 반영 실패 (HTTP ${putRes.status}) — 토큰의 repo 쓰기 권한을 확인하세요.` };
    }
    return { synced: true, msg: "✓ GitHub 클라우드에 저장 완료! 다음 자동실행(08:55~15:20)부터 즉시 반영됩니다." };
  } catch (err) {
    return { synced: false, msg: `클라우드 저장 오류: ${err.message}` };
  }
}

function renderTrading() {
  if (!els.tradingSection) return;
  if (state.tab !== "trading") {
    els.tradingSection.classList.add("hidden");
    els.tradingSection.innerHTML = "";
    return;
  }
  els.tradingSection.classList.remove("hidden");

  const cfg = state.tradingConfig;
  const td = state.tradingData || {};
  const acc = td.account || {};
  const mkt = td.market || {};
  const intra = td.intraday_status || {};
  const replay = td.intraday_replay || {};
  const holdings = td.holdings || [];
  const journal = td.daily_journal || [];
  const trades = td.recent_trades || [];

  const totalBudget = Number(cfg.total_budget_krw || 5000000);
  const etfPct = cfg.mode === "etf_stable" ? 100 : cfg.mode === "intraday_alpha" ? 0 : Number(cfg.etf_ratio_pct || 60);
  const intraPct = 100 - etfPct;
  const etfAmt = Math.round((totalBudget * etfPct) / 100);
  const intraAmt = Math.round((totalBudget * intraPct) / 100);

  const regimeCls = mkt.regime === "BULL" ? "ok" : mkt.regime === "BEAR" ? "danger" : "warn";
  const riskCls = intra.mode === "HOUSE_MONEY" ? "ok" : intra.mode === "LOCKED" ? "danger" : intra.mode === "CAUTIOUS" ? "warn" : "info";
  const hasToken = Boolean(localStorage.getItem(TRADING_GH_TOKEN_KEY) || getGistConfig()?.token);

  const holdingsRows = holdings.length
    ? holdings
        .map((h) => {
          const pnlCls = Number(h.pnl_pct) > 0 ? "tr-up" : Number(h.pnl_pct) < 0 ? "tr-down" : "";
          return `
            <tr>
              <td><strong>${esc(h.name)}</strong> <span style="color:var(--text-muted)">${esc(h.symbol)}</span></td>
              <td class="num">${esc(h.quantity)}주</td>
              <td class="num">${fmtKrw(h.avg_price)}</td>
              <td class="num">${fmtKrw(h.value_krw)}</td>
              <td class="num ${pnlCls}">${fmtSignedPct(h.pnl_pct)}</td>
            </tr>`;
        })
        .join("")
    : `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:16px">보유 종목 없음 (현금 대기 중)</td></tr>`;

  const replayTrades = replay.recent_replay_trades || [];
  const replayRows = replayTrades.length
    ? replayTrades
        .map((t) => {
          const cls = Number(t.pnl_krw) >= 0 ? "tr-up" : "tr-down";
          return `
            <tr>
              <td>${esc(t.date)} ${esc(t.entry_time)}→${esc(t.exit_time)}</td>
              <td>${esc(t.name)}</td>
              <td><span class="tr-badge ${t.pattern === "U_SHAPE" ? "ok" : "info"}">${esc(t.pattern)}</span></td>
              <td><span class="tr-badge">${esc(t.risk_mode)}</span></td>
              <td class="num ${cls}">${fmtSignedPct(t.pnl_pct)} (${Number(t.pnl_krw) >= 0 ? "+" : ""}${fmtKrw(t.pnl_krw)})</td>
            </tr>`;
        })
        .join("")
    : `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:14px">리플레이 데이터 대기 중</td></tr>`;

  const journalHtml = journal.length
    ? journal
        .map(
          (j) => `
          <div class="tr-journal-item">
            <div class="tr-journal-top">
              <span><strong>${esc(j.date)} ${esc(j.time || "")}</strong> · ${esc(j.mode_label || j.mode)}</span>
              <span>KOSPI <strong>${esc(j.regime)}</strong> · 리스크 <strong>${esc(j.risk_mode || "NORMAL")}</strong> · 총액 ${fmtKrw(j.total_krw)}</span>
            </div>
            <div class="tr-journal-body">${esc(j.summary)}</div>
          </div>`
        )
        .join("")
    : `<div class="empty-state">누적된 일일 매매일지가 아직 없습니다.</div>`;

  const liveTradeRows = trades.length
    ? trades
        .slice(0, 15)
        .map(
          (t) => `
          <tr>
            <td>${esc(t.date)} ${esc(t.time || "")}</td>
            <td><span class="tr-badge ${t.side === "BUY" ? "danger" : "info"}">${esc(t.side)}</span></td>
            <td>${esc(t.name)}</td>
            <td class="num">${esc(t.quantity)}주</td>
            <td class="num">${fmtKrw(t.price)}</td>
            <td style="color:var(--text-muted)">${esc(t.reason)}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:14px">최근 자동 실행 체결 내역 없음 (장중 09:00~15:15 자동 기록)</td></tr>`;

  els.tradingSection.innerHTML = `
    <!-- 1. 운용 모드 선택 & 클라우드 컨트롤 패널 -->
    <div class="tr-card">
      <div class="tr-card-head">
        <div>
          <h2 class="tr-title">⚙️ 모의투자 자동화 모드 선택 (08:55 모니터링 → 09:00~15:15 매매)</h2>
          <p class="tr-sub">모드를 선택하고 저장하면 클라우드 자동매매(GitHub Actions / VM)가 다음 주기부터 해당 모드로 자동 운용합니다.</p>
        </div>
        <span class="tr-badge info">${esc(td.env_label || "키움 모의투자")}</span>
      </div>

      <div class="mode-grid">
        <button type="button" class="mode-card ${cfg.mode === "etf_stable" ? "active" : ""}" data-tr-mode="etf_stable">
          <div class="mode-card-title">🛡️ ETF 안정형</div>
          <div class="mode-card-desc">장 마감 전(15:10) 1회 국내 ETF(매도세 0%) 원칙매매·하락장 방어 로테이션만 실행 (5년 백테스트 +69.7%, MDD -15.0%)</div>
        </button>
        <button type="button" class="mode-card ${cfg.mode === "intraday_alpha" ? "active" : ""}" data-tr-mode="intraday_alpha">
          <div class="mode-card-title">⚡ 수익형 (장중 돌파 · 쇼크 자동대응)</div>
          <div class="mode-card-desc">08:55 감시 → 평시 U자형·ORB+VWAP 돌파, 급락쇼크(-1.5%/-2.5%) 시 인버스·방산 U자돌파+투매 VWAP반등 &amp; 50% 분할익절·트레일링 자동 전환</div>
        </button>
        <button type="button" class="mode-card ${cfg.mode === "hybrid" ? "active" : ""}" data-tr-mode="hybrid">
          <div class="mode-card-title">⚖️ 혼합형 (ETF + 돌파)</div>
          <div class="mode-card-desc">총 예산을 아래 비율로 자동 분리해 장중에는 돌파매매로 소규모 수익 누적 + 15:10에는 본진 ETF 원칙매매 동시 실행</div>
        </button>
      </div>

      <div class="tr-controls-row">
        <label class="tr-field">
          <span>총 운용 예산 (원)</span>
          <input id="trBudgetInput" type="number" step="500000" min="500000" max="30000000" value="${totalBudget}" />
        </label>
        <label class="tr-field">
          <span>배분 비중: ETF ${etfPct}% (${Math.round(etfAmt / 10000).toLocaleString()}만) / 돌파 ${intraPct}% (${Math.round(intraAmt / 10000).toLocaleString()}만)</span>
          <input id="trRatioRange" type="range" min="10" max="90" step="5" value="${cfg.etf_ratio_pct || 60}" ${cfg.mode !== "hybrid" ? "disabled" : ""} />
        </label>
        <label class="tr-field" style="justify-content:center">
          <span>모의계좌 자동 주문 전송</span>
          <label style="display:flex;align-items:center;gap:8px;color:var(--text);font-size:0.86rem;cursor:pointer;margin-top:4px">
            <input id="trAutoExec" type="checkbox" ${cfg.auto_execute ? "checked" : ""} />
            <span>${cfg.auto_execute ? "실제 모의주문 ON (자동 체결)" : "모니터링 전용 (DRY-RUN 알림만)"}</span>
          </label>
        </label>
      </div>

      <div class="tr-actions">
        <span id="trSyncStatus" style="font-size:0.78rem;color:var(--text-muted)">
          ${cfg.updated_at ? `마지막 저장: ${esc(cfg.updated_at)}` : "원하는 모드를 선택한 뒤 저장 버튼을 누르세요."}
        </span>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="tr-btn" data-tr-token="1">${hasToken ? "🔑 GitHub 토큰 재설정" : "🔑 GitHub 토큰 연결"}</button>
          <button type="button" class="tr-btn primary" data-tr-save="1">☁️ 설정 저장 &amp; 클라우드 반영</button>
        </div>
      </div>
    </div>

    <!-- 2. 모의계좌 현황 & 장중 동적 리스크 KPI -->
    <div class="tr-card">
      <div class="tr-card-head">
        <h2 class="tr-title">📊 모의계좌 현황 &amp; 시장·리스크 상태</h2>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <span class="tr-badge ${regimeCls}">KOSPI ${esc(mkt.regime || "-")} (${fmtSignedPct(mkt.kospi_dd_pct)})</span>
          <span class="tr-badge ${intra.shock_state === "SHOCK_CRASH" ? "danger" : intra.shock_state === "SHOCK_CAUTION" ? "warn" : "ok"}">장중장세: ${intra.shock_state === "SHOCK_CRASH" ? "폭락쇼크(인버스·투매반등)" : intra.shock_state === "SHOCK_CAUTION" ? "하락경계(인버스·방산)" : "평시(정방향 돌파)"}</span>
          <span class="tr-badge ${riskCls}">장중 리스크: ${esc(intra.mode || "NORMAL")}</span>
        </div>
      </div>
      <div class="tr-kpi-grid">
        <div class="tr-kpi">
          <div class="tr-kpi-label">모의계좌 총평가</div>
          <div class="tr-kpi-val">${fmtKrw(acc.total_krw)}</div>
          <div class="tr-kpi-sub">주문가능현금 ${fmtKrw(acc.cash_krw)}</div>
        </div>
        <div class="tr-kpi">
          <div class="tr-kpi-label">보유주식 평가</div>
          <div class="tr-kpi-val">${fmtKrw(acc.holdings_krw)}</div>
          <div class="tr-kpi-sub">보유 ${esc(acc.holdings_count || 0)}종목</div>
        </div>
        <div class="tr-kpi">
          <div class="tr-kpi-label">장중 동적 손절 / 익절 (${esc(intra.fast_monitor_sec ?? 4)}초 감시)</div>
          <div class="tr-kpi-val">${esc(intra.stop_loss_pct ?? -2.0)}% / +${esc(intra.take_profit_pct ?? 3.5)}%</div>
          <div class="tr-kpi-sub">${intra.hybrid_resting_tp_enabled !== false ? `1차 지정가 선대기(${esc(intra.resting_tp_orders ?? 0)}건) + 시장가 손절·트레일링` : `수익쿠션(50%): ${fmtKrw(intra.profit_cushion_krw || 0)}`}</div>
        </div>
        <div class="tr-kpi">
          <div class="tr-kpi-label">장중 돌파 튜닝 리플레이 (${esc(replay.days_tested || 12)}일)</div>
          <div class="tr-kpi-val tr-pos">${fmtSignedPct(replay.total_return_pct || 0)}</div>
          <div class="tr-kpi-sub">승률 ${esc(replay.win_rate_pct || 0)}% · PF ${esc(replay.profit_factor || 0)}</div>
        </div>
      </div>
      ${intra.shock_summary ? `<p class="tr-sub" style="margin-top:10px">• <strong>쇼크 대응:</strong> ${esc(intra.shock_summary)}</p>` : ""}
      ${intra.reason ? `<p class="tr-sub" style="margin-top:4px">• <strong>리스크 상태:</strong> ${esc(intra.reason)}</p>` : ""}
    </div>

    <!-- 3. 현재 키움 모의계좌 보유 종목 -->
    <div class="tr-card">
      <div class="tr-card-head">
        <h2 class="tr-title">💼 현재 보유 종목 (키움 모의계좌 실잔고)</h2>
        <span class="tr-sub">본진 ETF와 장중 돌파 포지션이 분리 관리됩니다.</span>
      </div>
      <div class="tr-table-wrap">
        <table class="tr-table">
          <thead>
            <tr><th>종목</th><th class="num">수량</th><th class="num">평단가</th><th class="num">평가금액</th><th class="num">수익률</th></tr>
          </thead>
          <tbody>${holdingsRows}</tbody>
        </table>
      </div>
    </div>

    <!-- 4. 누적 매매일지 게시판 -->
    <div class="tr-card">
      <div class="tr-card-head">
        <h2 class="tr-title">🗒️ 누적 일일 매매일지 (게시판)</h2>
        <span class="tr-sub">장전 08:55 · 장중 · 마감 15:20 자동 누적</span>
      </div>
      <div class="tr-journal-list">${journalHtml}</div>
    </div>

    <!-- 5. 최근 자동 실행 체결 & 키움 실분봉 튜닝 검증 기록 -->
    <div class="tr-card">
      <div class="tr-card-head">
        <h2 class="tr-title">⚡ 최근 자동매매 실행 기록</h2>
      </div>
      <div class="tr-table-wrap">
        <table class="tr-table">
          <thead>
            <tr><th>시각</th><th>구분</th><th>종목</th><th class="num">수량</th><th class="num">가격</th><th>사유</th></tr>
          </thead>
          <tbody>${liveTradeRows}</tbody>
        </table>
      </div>
    </div>

    <div class="tr-card">
      <div class="tr-card-head">
        <h2 class="tr-title">🔬 장중 U자형·ORB+VWAP 튜닝 검증 로그 (키움 실 5분봉)</h2>
        <span class="tr-badge ok">U자형 승률 ${esc(replay.by_pattern?.U_SHAPE?.win_rate_pct ?? 75)}%</span>
      </div>
      <div class="tr-table-wrap">
        <table class="tr-table">
          <thead>
            <tr><th>일시</th><th>종목</th><th>패턴</th><th>리스크모드</th><th class="num">순손익</th></tr>
          </thead>
          <tbody>${replayRows}</tbody>
        </table>
      </div>
    </div>
  `;
}

function parsePostSortKey(p) {
  const candidates = [p.time, p.collected_at];
  for (const raw of candidates) {
    if (!raw) continue;
    const m = String(raw).match(/(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?:[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?)?/);
    if (m) {
      return Date.UTC(
        Number(m[1]),
        Number(m[2]) - 1,
        Number(m[3]),
        Number(m[4] || 0),
        Number(m[5] || 0),
        Number(m[6] || 0)
      );
    }
  }
  return 0;
}

function renderPostList() {
  if (state.tab === "trading") {
    els.postList.innerHTML = "";
    return;
  }
  let posts = [...getAllPostsForCurrentTab()];

  if (state.tab === "deals") {
    if (state.dealToggles.size > 0) {
      posts = posts.filter((p) => state.dealToggles.has(p.category));
    }
    posts.sort((a, b) => parsePostSortKey(b) - parsePostSortKey(a));
  } else if (state.tab !== "scraps") {
    if (state.filter === "__cross__") {
      posts = posts.filter((p) => p.is_cross_hot);
    } else if (state.filter !== "all") {
      posts = posts.filter((p) => p.source === state.filter);
    }
    if (["hot", "ai", "games"].includes(state.tab)) {
      posts.sort((a, b) => parsePostSortKey(b) - parsePostSortKey(a));
    }
  }

  if (posts.length === 0) {
    const emptyMsg =
      state.tab === "scraps"
        ? "스크랩한 글이 없습니다. 목록이나 글 화면에서 ☆ 버튼을 눌러 보관하세요."
        : "표시할 게시글이 없습니다.";
    els.postList.innerHTML = `<div class="empty-state">${emptyMsg}</div>`;
    return;
  }

  els.postList.innerHTML = posts
    .map((p) => {
      const hotBadge = p.is_cross_hot
        ? `<span class="badge badge-hot">공동화제</span>`
        : "";
      const tagBadge = p.category
        ? `<span class="badge badge-tag">${esc(p.category)}</span>`
        : "";
      const saved = isScrapped(p);
      const starCls = saved ? "star-btn saved" : "star-btn";
      const starTxt = saved ? "★" : "☆";
      const metaStats = [
        p.author ? esc(p.author) : "",
        p.time ? esc(p.time) : "",
        p.likes !== undefined && p.likes !== null ? `추천 ${esc(p.likes)}` : "",
        p.comments !== undefined && p.comments !== null ? `댓글 ${esc(p.comments)}` : "",
      ]
        .filter(Boolean)
        .join(" · ");

      const newBadge = isNewPost(p) ? `<span class="badge-new">(N)</span>` : "";
      return `
        <div class="post-row" data-post-id="${esc(p.id)}" data-post-url="${esc(p.url || "")}" role="button" tabindex="0">
          <div class="post-meta-top">
            <div class="post-badges">
              <span class="badge">${esc(p.source || "슈카월드")}</span>
              ${hotBadge}
              ${tagBadge}
            </div>
            <button type="button" class="${starCls}" data-star-id="${esc(p.id)}" aria-label="스크랩">${starTxt}</button>
          </div>
          <div class="post-title">${newBadge}${esc(p.title)}</div>
          ${metaStats ? `<div class="post-meta-bottom">${metaStats}</div>` : ""}
        </div>
      `;
    })
    .join("");
}

function updateDetailStarButton(post) {
  const saved = isScrapped(post);
  els.detailStarBtn.classList.toggle("saved", saved);
  els.detailStarBtn.textContent = saved ? "★ 스크랩됨" : "☆ 스크랩";
}

function renderDetail(postId) {
  const post = findPostById(postId);
  if (!post) {
    showList();
    return;
  }

  state.currentPostId = post.id;
  els.listView.classList.add("hidden");
  els.detailView.classList.remove("hidden");

  els.originalLink.href = post.url || "#";
  updateDetailStarButton(post);

  const metaParts = [
    post.source || "슈카월드",
    post.author,
    post.time,
    post.likes !== undefined && post.likes !== null ? `추천 ${post.likes}` : "",
    post.comments !== undefined && post.comments !== null ? `댓글 ${post.comments}` : "",
  ].filter(Boolean);

  const imagesHtml = (post.images || [])
    .map(
      (src) =>
        `<img src="${esc(src)}" alt="첨부 이미지" loading="lazy" referrerpolicy="no-referrer" />`
    )
    .join("");

  const bodyText =
    post.content && post.content.trim()
      ? post.content
      : "본문 내용을 불러오지 못했습니다. 상단의 '원본 글 열기'를 이용해 주세요.";

  els.detailContent.innerHTML = `
    <h1 class="detail-title">${esc(post.title)}</h1>
    <div class="detail-meta">${metaParts.map((m) => `<span>${esc(m)}</span>`).join("")}</div>
    <div class="detail-body">${esc(bodyText)}</div>
    ${imagesHtml ? `<div class="detail-images">${imagesHtml}</div>` : ""}
  `;

  window.scrollTo({ top: 0, behavior: "instant" });
}

function showList() {
  state.currentPostId = null;
  els.detailView.classList.add("hidden");
  els.listView.classList.remove("hidden");
  window.scrollTo({ top: state.scrollY, behavior: "instant" });
}

function updateTimestamp() {
  const map = {
    hot: state.hotData.updated_at,
    ai: state.aiData.updated_at,
    deals: state.dealsData.updated_at,
    games: state.gamesData.updated_at,
    reddit: state.redditData.updated_at,
    economy: state.economyData.updated_at,
    trading: state.tradingData.updated_at,
    scraps: state.scraps.length ? `보관 ${state.scraps.length}건` : "비어 있음",
  };
  if (state.tab === "scraps") {
    els.updatedAt.textContent = map.scraps;
  } else {
    els.updatedAt.textContent = map[state.tab]
      ? `업데이트: ${map[state.tab]}`
      : "수집 대기 중";
  }
}

function render() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === state.tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });

  updateTimestamp();
  renderTabBadges();
  renderFilters();
  renderCrossTopics();
  renderMarkets();
  renderTrading();
  renderPostList();

  const hash = window.location.hash;
  if (hash.startsWith("#post=")) {
    const id = decodeURIComponent(hash.slice(6));
    renderDetail(id);
  } else {
    showList();
  }
}

function openPost(postId, fallbackUrl) {
  const newSet = state.newIdsByTab[state.tab];
  if (newSet && newSet.has(postId)) {
    newSet.delete(postId);
    const seen = new Set(state.seenIds[state.tab] || []);
    seen.add(postId);
    state.seenIds[state.tab] = Array.from(seen);
    saveSeenIds();
    renderTabBadges();
  }
  if (!findPostById(postId) && fallbackUrl) {
    window.open(fallbackUrl, "_blank", "noopener,noreferrer");
    return;
  }
  state.scrollY = window.scrollY;
  window.location.hash = `post=${encodeURIComponent(postId)}`;
}

// 이벤트 바인딩
els.mainTabs.addEventListener("click", (e) => {
  const btn = e.target.closest(".tab-btn");
  if (!btn) return;
  state.tab = btn.dataset.tab;
  state.filter = "all";
  state.scrollY = 0;
  if (window.location.hash.startsWith("#post=")) {
    window.history.replaceState(null, "", "#");
  }
  render();
});

els.filterBar.addEventListener("click", async (e) => {
  if (e.target.closest("[data-mark-read]")) {
    markTabAsRead(state.tab);
    render();
    return;
  }

  if (e.target.closest("[data-scrap-sync]")) {
    const cur = getGistConfig();
    const token = window.prompt(
      "기기간 동기화용 GitHub Personal Access Token(gist 권한)을 입력하세요.\n(비워두고 확인하면 동기화 해제)",
      cur?.token || ""
    );
    if (token === null) return;
    if (!token.trim()) {
      localStorage.removeItem(GIST_SYNC_KEY);
      renderFilters();
      return;
    }
    localStorage.setItem(GIST_SYNC_KEY, JSON.stringify({ token: token.trim(), gistId: cur?.gistId || "" }));
    const remote = await loadScrapsFromGist();
    if (Array.isArray(remote) && remote.length > 0) {
      const mergedMap = new Map();
      for (const item of [...state.scraps, ...remote]) {
        mergedMap.set(item.url || item.id, item);
      }
      state.scraps = Array.from(mergedMap.values());
      localStorage.setItem(LOCAL_SCRAP_KEY, JSON.stringify(state.scraps));
    }
    await syncScrapsToGist(state.scraps);
    render();
    alert("GitHub Gist 기기간 동기화가 연결되었습니다!");
    return;
  }

  if (e.target.closest("[data-scrap-export]")) {
    const blob = new Blob([JSON.stringify(state.scraps, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `myown-scraps-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    return;
  }

  if (e.target.closest("[data-scrap-import]")) {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "application/json";
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      try {
        const imported = JSON.parse(await file.text());
        if (Array.isArray(imported)) {
          const mergedMap = new Map();
          for (const item of [...imported, ...state.scraps]) {
            mergedMap.set(item.url || item.id, item);
          }
          state.scraps = Array.from(mergedMap.values());
          localStorage.setItem(LOCAL_SCRAP_KEY, JSON.stringify(state.scraps));
          await syncScrapsToGist(state.scraps);
          render();
          alert(`스크랩 ${state.scraps.length}건이 복원되었습니다.`);
        }
      } catch {
        alert("올바른 JSON 백업 파일이 아닙니다.");
      }
    };
    input.click();
    return;
  }

  const toggleBtn = e.target.closest("[data-deal-toggle]");
  if (toggleBtn) {
    const cat = toggleBtn.dataset.dealToggle;
    if (state.dealToggles.has(cat)) state.dealToggles.delete(cat);
    else state.dealToggles.add(cat);
    renderFilters();
    renderPostList();
    return;
  }

  if (e.target.closest("[data-deal-reset]")) {
    state.dealToggles.clear();
    renderFilters();
    renderPostList();
    return;
  }

  const chip = e.target.closest(".chip");
  if (!chip) return;
  state.filter = chip.dataset.filter;
  renderFilters();
  renderPostList();
});

document.addEventListener("click", (e) => {
  const starBtn = e.target.closest("[data-star-id]");
  if (starBtn) {
    e.stopPropagation();
    const id = starBtn.dataset.starId;
    const post = findPostById(id) || state.scraps.find((s) => s.id === id);
    if (post) toggleScrap(post, starBtn);
    return;
  }

  const row = e.target.closest("[data-post-id]");
  if (!row) return;
  openPost(row.dataset.postId, row.dataset.postUrl);
});

els.detailStarBtn.addEventListener("click", () => {
  if (!state.currentPostId) return;
  const post = findPostById(state.currentPostId);
  if (post) toggleScrap(post);
});

els.backBtn.addEventListener("click", () => {
  if (window.location.hash.startsWith("#post=")) {
    window.history.back();
  } else {
    showList();
  }
});

window.addEventListener("hashchange", () => {
  if (window.location.hash.startsWith("#post=")) {
    const id = decodeURIComponent(window.location.hash.slice(6));
    renderDetail(id);
  } else {
    showList();
  }
});

if (els.tradingSection) {
  els.tradingSection.addEventListener("click", async (e) => {
    const modeBtn = e.target.closest("[data-tr-mode]");
    if (modeBtn) {
      const m = modeBtn.dataset.trMode;
      state.tradingConfig.mode = m;
      if (m === "etf_stable") {
        state.tradingConfig.etf_ratio_pct = 100;
        state.tradingConfig.intraday_ratio_pct = 0;
      } else if (m === "intraday_alpha") {
        state.tradingConfig.etf_ratio_pct = 0;
        state.tradingConfig.intraday_ratio_pct = 100;
      } else if (state.tradingConfig.etf_ratio_pct === 0 || state.tradingConfig.etf_ratio_pct === 100) {
        state.tradingConfig.etf_ratio_pct = 60;
        state.tradingConfig.intraday_ratio_pct = 40;
      }
      renderTrading();
      return;
    }

    if (e.target.closest("[data-tr-token]")) {
      const cur = localStorage.getItem(TRADING_GH_TOKEN_KEY) || "";
      const tok = window.prompt(
        "myown-dashboard 설정 저장용 GitHub Personal Access Token (repo 권한)을 입력하세요.\n(비워두고 확인하면 저장된 토큰 삭제)",
        cur
      );
      if (tok === null) return;
      if (!tok.trim()) localStorage.removeItem(TRADING_GH_TOKEN_KEY);
      else localStorage.setItem(TRADING_GH_TOKEN_KEY, tok.trim());
      renderTrading();
      return;
    }

    if (e.target.closest("[data-tr-save]")) {
      const nowStr = new Date().toLocaleString("sv-SE", { timeZone: "Asia/Seoul" }).slice(0, 16) + " KST";
      const cfg = {
        ...state.tradingConfig,
        updated_at: nowStr,
      };
      state.tradingConfig = cfg;
      const statusEl = document.getElementById("trSyncStatus");
      if (statusEl) statusEl.textContent = "클라우드 저장 중...";
      const res = await syncTradingConfigToCloud(cfg);
      if (statusEl) statusEl.textContent = res.msg;
    }
  });

  els.tradingSection.addEventListener("input", (e) => {
    if (e.target.id === "trBudgetInput") {
      const val = Number(e.target.value || 5000000);
      if (val >= 500000) state.tradingConfig.total_budget_krw = val;
    } else if (e.target.id === "trRatioRange") {
      const etfPct = Number(e.target.value || 60);
      state.tradingConfig.etf_ratio_pct = etfPct;
      state.tradingConfig.intraday_ratio_pct = 100 - etfPct;
      renderTrading();
    }
  });

  els.tradingSection.addEventListener("change", (e) => {
    if (e.target.id === "trAutoExec") {
      state.tradingConfig.auto_execute = Boolean(e.target.checked);
      renderTrading();
    } else if (e.target.id === "trBudgetInput") {
      renderTrading();
    }
  });
}

if (initPinGate()) {
  loadAllData();
}
