const state = {
  view: "heroes",
  filter: "all",
  selectedTeam: null,
  selectedPlayer: null,
  selectedMatch: null,
  selectedHero: null,
  heroMatchups: [],
  heroRecentMatches: [],
  heroMatchupSearch: "",
  heroBackView: "heroes",
  teamDetail: null,
  teamAnalysis: null,
  matchDetail: null,
  comboDetail: null,
  reviewDetail: null,
  analysisLoading: false,
  comboLoading: false,
  teamMatchPage: 1,
  analysisPatch: "",
  analysisLeague: "",
  laneA1HeroId: "",
  laneA5HeroId: "",
  laneB3HeroId: "",
  laneB4HeroId: "",
  matchupBoard: null,
  bp: {
    firstPickSide: "radiant",
    ownSide: "radiant",
    radiantTeamId: "",
    direTeamId: "",
    radiantPicks: [],
    direPicks: [],
    bans: [],
    banRecords: [],
    currentTurn: 0,
    recommendation: null,
    recommendationKey: "",
    winrate: null,
    winrateKey: "",
    winrateLoading: false,
    history: [],
    historySavedKey: "",
    loading: false,
    started: false,
    modalOpen: false,
    heroSearch: "",
  },
  data: {
    heroes: [],
    teams: [],
    teamPlayers: [],
    playerHeroes: [],
  },
};

const MINIMAP_COORDS = {
  min: 64,
  max: 192,
  worldMax: 16384,
  bounds: { left: 5.96, top: 5.96, right: 93.95, bottom: 93.55 },
};

const views = {
  heroes: {
    label: "英雄库",
    title: "英雄、胜率与定位",
    search: "搜索英雄、属性、标签",
  },
  hero: {
    label: "英雄详情",
    title: "英雄详情",
    search: "搜索英雄",
  },
  teams: {
    label: "战队库",
    title: "战队评级与当前成员",
    search: "搜索战队名称、标签",
  },
  players: {
    label: "战队详情",
    title: "选择战队查看详情",
    search: "搜索队员名称",
  },
  analysis: {
    label: "战队分析",
    title: "战队分析",
    search: "搜索队员名称",
  },
  match: {
    label: "比赛详情",
    title: "比赛详情",
    search: "搜索",
  },
  review: {
    label: "比赛复盘",
    title: "比赛复盘",
    search: "搜索",
  },
  matchups: {
    label: "对抗榜",
    title: "英雄对抗与分路组合",
    search: "搜索英雄",
  },
  bp: {
    label: "BP模拟",
    title: "BP模拟",
    search: "搜索英雄",
  },
};

const BP_TURN_SEQUENCE = [
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "ban", side: "second" },
  { action: "pick", side: "first" },
  { action: "pick", side: "second" },
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "ban", side: "first" },
  { action: "pick", side: "second" },
  { action: "pick", side: "first" },
  { action: "pick", side: "second" },
  { action: "pick", side: "first" },
  { action: "pick", side: "second" },
  { action: "pick", side: "first" },
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "ban", side: "first" },
  { action: "ban", side: "second" },
  { action: "pick", side: "first" },
  { action: "pick", side: "second" },
];
const BP_ACTION_SEQUENCE = BP_TURN_SEQUENCE.map((item) => item.action);

const attrGroups = [
  ["str", "力量英雄"],
  ["agi", "敏捷英雄"],
  ["int", "智力英雄"],
  ["all", "全才英雄"],
];

const els = {
  summary: document.querySelector("#summary"),
  grid: document.querySelector("#grid"),
  detail: document.querySelector("#detail"),
  filters: document.querySelector("#filters"),
  search: document.querySelector("#searchInput"),
  sort: document.querySelector("#sortSelect"),
  viewLabel: document.querySelector("#viewLabel"),
  viewTitle: document.querySelector("#viewTitle"),
  tabs: document.querySelectorAll(".tab"),
};

function fmt(value, fallback = "-") {
  if (value === null || value === undefined || value === "") return fallback;
  return value;
}

function attrValue(value) {
  return String(value || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
}

function pct(value) {
  return value === null || value === undefined ? "-" : `${value}%`;
}

function signed(value) {
  if (value === null || value === undefined) return "-";
  return value > 0 ? `+${num(value)}` : num(value);
}

function advantageText(value, positiveSide, negativeSide, metric) {
  if (value === null || value === undefined) return "-";
  const side = value >= 0 ? positiveSide : negativeSide;
  return `${side}${metric}高 ${num(Math.abs(value))}`;
}

function sideLabel(side) {
  return side === "radiant" ? "天辉" : "夜魇";
}

function num(value) {
  if (value === null || value === undefined) return "-";
  return Number(value).toLocaleString("zh-CN");
}

function matches(row, query) {
  if (!query) return true;
  const normalized = query.toLowerCase();
  return JSON.stringify(row).toLowerCase().includes(normalized)
    || String(row.search_text || "").toLowerCase().includes(normalized)
    || (row.search_aliases || []).some((alias) => String(alias).toLowerCase().includes(normalized));
}

async function api(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`API ${path} failed`);
  return response.json();
}

async function boot() {
  const [summary, heroes, teams] = await Promise.all([
    api("/api/summary"),
    api("/api/heroes"),
    api("/api/teams"),
  ]);
  state.data.heroes = heroes;
  state.data.teams = teams;
  state.bp.history = loadBpHistory();
  renderSummary(summary);
  render();
}

function loadBpHistory() {
  try {
    return JSON.parse(localStorage.getItem("bp_sim_history") || "[]");
  } catch {
    return [];
  }
}

function saveBpHistory() {
  localStorage.setItem("bp_sim_history", JSON.stringify(state.bp.history.slice(0, 20)));
}

function renderSummary(summary) {
  const items = [
    ["英雄", summary.heroes],
    ["英雄统计", summary.hero_stats],
    ["战队", summary.teams],
    ["当前队员记录", summary.team_players],
    ["英雄池记录", summary.player_heroes],
  ];
  els.summary.innerHTML = items
    .map(([label, value]) => `<div class="metric"><strong>${num(value)}</strong><span>${label}</span></div>`)
    .join("");
}

function setView(view) {
  state.view = view;
  els.search.value = "";
  els.sort.value = "default";
  els.detail.innerHTML = "";
  els.tabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.view === view));
  render();
}

function render() {
  const config = views[state.view];
  els.viewLabel.textContent = config.label;
  els.viewTitle.textContent = currentTitle(config.title);
  els.search.placeholder = config.search;
  renderFilters();
  renderGrid();
}

function currentTitle(defaultTitle) {
  if (state.view === "players" && state.selectedTeam) {
    return `${fmt(state.selectedTeam.name, "Unknown")} 战队详情`;
  }
  if (state.view === "hero" && state.selectedHero) return `${fmt(state.selectedHero.display_name, "Unknown")} 英雄详情`;
  if (state.view === "analysis" && state.selectedTeam) return `${fmt(state.selectedTeam.name, "Unknown")} 战队分析`;
  if (state.view === "match" && state.matchDetail) return `${fmt(state.matchDetail.radiant_name)} vs ${fmt(state.matchDetail.dire_name)}`;
  if (state.view === "review" && state.reviewDetail) return `${fmt(state.reviewDetail.radiant_name)} vs ${fmt(state.reviewDetail.dire_name)} 复盘`;
  return defaultTitle;
}

function renderFilters() {
  if (state.view !== "heroes") {
    els.filters.innerHTML = "";
    return;
  }

  const filters = [["all", "全部"], ...attrGroups.map(([key, label]) => [key, label.replace("英雄", "")])];
  els.filters.innerHTML = filters
    .map(([key, label]) => `<button class="chip ${state.filter === key ? "active" : ""}" data-filter="${key}">${label}</button>`)
    .join("");

  els.filters.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.filter = chip.dataset.filter;
      renderGrid();
      renderFilters();
    });
  });
}

function currentRows() {
  const q = els.search.value.trim().toLowerCase();
  let rows = [];
  if (state.view === "heroes") rows = state.data.heroes;
  if (state.view === "hero") rows = state.data.heroes;
  if (state.view === "teams") rows = state.data.teams;
  if (state.view === "players" || state.view === "analysis") rows = state.data.teamPlayers;

  rows = rows.filter((row) => {
  if (state.view === "heroes" && state.filter !== "all" && row.primary_attr !== state.filter) {
      return false;
    }
    return matches(row, q);
  });

  const sort = els.sort.value;
  return [...rows].sort((a, b) => {
    if (sort === "win") return (b.win_rate || b.pro_win_rate || 0) - (a.win_rate || a.pro_win_rate || 0);
    if (sort === "games") return (b.games || b.games_played || b.pub_pick || 0) - (a.games || a.games_played || a.pub_pick || 0);
    if (state.view === "teams") return (b.ti_points || 0) - (a.ti_points || 0);
    return 0;
  });
}

function renderGrid() {
  els.detail.innerHTML = "";
  if (state.view === "heroes") {
    renderHeroGroups();
    return;
  }
  if (state.view === "hero") {
    renderHeroPage();
    return;
  }
  if (state.view === "match") {
    renderMatchPage();
    return;
  }
  if (state.view === "matchups") {
    renderMatchupsPage();
    return;
  }
  if (state.view === "bp") {
    renderBpPage();
    return;
  }
  if (state.view === "review") {
    renderReviewPage();
    return;
  }
  if (state.view === "analysis") {
    renderAnalysisPage();
    return;
  }

  const rows = currentRows();
  if (state.view === "players" && !state.selectedTeam) {
    els.grid.innerHTML = `<div class="empty">请先在战队库中点击一个战队。</div>`;
    return;
  }
  if (state.view === "players") {
    renderTeamDetail();
    return;
  }
  if (!rows.length) {
    const text = state.view === "players" ? "该战队尚未同步当前成员。" : "没有匹配的数据。";
    els.grid.innerHTML = `<div class="empty">${text}</div>`;
    return;
  }

  if (state.view === "teams") els.grid.innerHTML = teamList(rows);
  els.grid.querySelectorAll(".card, .team-list-row").forEach((card) => {
    card.addEventListener("click", () => showDetail(card.dataset.kind, card.dataset.id));
  });
}

function renderHeroGroups() {
  const rows = currentRows();
  const groups = state.filter === "all" ? attrGroups : attrGroups.filter(([key]) => key === state.filter);

  els.grid.innerHTML = groups
    .map(([attr, label]) => {
      const heroes = rows.filter((hero) => hero.primary_attr === attr);
      if (!heroes.length) return "";
      return `
        <section class="hero-group">
          <header class="group-header">
            <h3>${label}</h3>
            <span>${heroes.length} 位</span>
          </header>
          <div class="group-grid">
            ${heroes.map(heroCard).join("")}
          </div>
        </section>`;
    })
    .join("") || `<div class="empty">没有匹配的数据。</div>`;

  els.grid.querySelectorAll(".card").forEach((card) => {
    card.addEventListener("click", () => showDetail(card.dataset.kind, card.dataset.id));
  });
}

function renderHeroPage() {
  const hero = state.selectedHero;
  if (!hero) {
    els.grid.innerHTML = `<section class="page-panel"><div class="empty">请先选择一个英雄。</div></section>`;
    return;
  }
  els.grid.innerHTML = `
    <section class="page-panel hero-detail-page">
      <div class="page-actions">
        <button class="secondary-action" data-back-hero="1">返回</button>
      </div>
      <div class="hero-detail-head">
        ${heroAvatar(hero, "portrait hero-detail-portrait")}
        <div>
          <h3>${hero.display_name}</h3>
          <span class="meta">${fmt(hero.display_attr)} · ${fmt(hero.display_attack_type)}</span>
          <div class="tags">${hero.display_roles.map((role) => `<span class="tag">${role}</span>`).join("")}</div>
        </div>
      </div>
      <div class="detail-grid">
        <div class="stat"><span class="stat-value">${pct(hero.pro_win_rate)}</span><span class="stat-label">职业胜率</span></div>
        <div class="stat"><span class="stat-value">${num(hero.pro_pick)}</span><span class="stat-label">职业选用</span></div>
        <div class="stat"><span class="stat-value">${num(hero.pro_ban)}</span><span class="stat-label">职业禁用</span></div>
        <div class="stat"><span class="stat-value">${pct(hero.pub_win_rate)}</span><span class="stat-label">路人胜率</span></div>
      </div>
      <div class="section-title compact">
        <h3>单英雄对抗胜率</h3>
        <input class="inline-search" id="heroMatchupSearch" type="search" value="${escapeAttr(state.heroMatchupSearch)}" placeholder="搜索对手英雄">
      </div>
      <div id="heroMatchupsContainer">${heroMatchupsTable(filteredHeroMatchups())}</div>
      <div class="section-title compact">
        <h3>最近比赛</h3>
        <span>${hero.display_name} 出场记录</span>
      </div>
      ${heroRecentMatchesTable(state.heroRecentMatches || [])}
    </section>`;
  els.grid.querySelectorAll("[data-back-hero]").forEach((button) => {
    button.addEventListener("click", () => setView(state.heroBackView || "heroes"));
  });
  els.grid.querySelectorAll("[data-match-id]").forEach((row) => {
    row.addEventListener("click", () => showDetail("match", row.dataset.matchId));
  });
  const search = els.grid.querySelector("#heroMatchupSearch");
  if (search) {
    search.addEventListener("input", () => {
      state.heroMatchupSearch = search.value;
      const container = els.grid.querySelector("#heroMatchupsContainer");
      if (container) container.innerHTML = heroMatchupsTable(filteredHeroMatchups());
    });
  }
}

function filteredHeroMatchups() {
  const query = state.heroMatchupSearch.trim().toLowerCase();
  if (!query) return state.heroMatchups || [];
  return (state.heroMatchups || []).filter((item) => {
    const haystack = [
      item.opponent_hero_name,
      item.opponent_hero_id,
      item.opponent_search_text,
      ...(item.opponent_search_aliases || []),
    ].join(" ").toLowerCase();
    return haystack.includes(query);
  });
}

function heroCard(hero) {
  return `
    <article class="card" data-kind="hero" data-id="${hero.hero_id}">
      <div class="card-head">
        <img class="portrait hero-avatar-link" data-hero-id="${hero.hero_id}" src="${hero.img_url || ""}" alt="">
        <div class="title">
          <strong>${hero.display_name}</strong>
          <span>${fmt(hero.display_attr)} · ${fmt(hero.display_attack_type)}</span>
        </div>
      </div>
      <div class="tags">${hero.display_roles.map((role) => `<span class="tag">${role}</span>`).join("")}</div>
      <div class="stats">
        <div class="stat"><span class="stat-value">${pct(hero.pro_win_rate)}</span><span class="stat-label">职业胜率</span></div>
        <div class="stat"><span class="stat-value">${num(hero.pro_pick)}</span><span class="stat-label">职业选用</span></div>
        <div class="stat"><span class="stat-value">${num(hero.pro_ban)}</span><span class="stat-label">职业禁用</span></div>
      </div>
    </article>`;
}

function teamCard(team) {
  const memberText = team.current_player_count ? `${num(team.current_player_count)} 名当前成员` : "成员未同步";
  return `
    <article class="card" data-kind="team" data-id="${team.team_id}">
      <div class="card-head">
        <img class="logo" src="${team.logo_url || ""}" alt="">
        <div class="title">
          <strong>${fmt(team.name, "Unknown")}</strong>
          <span>${fmt(team.tag)} · ${memberText}</span>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><span class="stat-value">${num(team.ti_points)}</span><span class="stat-label">TI/EPT积分</span></div>
        <div class="stat"><span class="stat-value">${pct(team.win_rate)}</span><span class="stat-label">胜率</span></div>
        <div class="stat"><span class="stat-value">${num(team.wins)}</span><span class="stat-label">胜场</span></div>
      </div>
    </article>`;
}

function teamList(teams) {
  return `
    <section class="team-list">
      <div class="team-list-head">
        <span>战队</span>
        <span>成员</span>
        <span>TI/EPT积分</span>
        <span>胜率</span>
        <span>胜场</span>
      </div>
      ${teams.map(teamRow).join("")}
    </section>`;
}

function teamRow(team) {
  const memberText = team.current_player_count ? `${num(team.current_player_count)} 人` : "未同步";
  return `
    <article class="team-list-row" data-kind="team" data-id="${team.team_id}">
      <div class="team-list-name">
        ${team.logo_url ? `<img class="logo" src="${team.logo_url}" alt="">` : ""}
        <div class="title">
          <strong>${fmt(team.name, "Unknown")}</strong>
          <span>${fmt(team.tag)}</span>
        </div>
      </div>
      <span>${memberText}</span>
      <strong>${num(team.ti_points)}</strong>
      <span>${pct(team.win_rate)}</span>
      <span>${num(team.wins)}</span>
    </article>`;
}

function playerCard(player) {
  const position = player.position ? `${player.position}号位` : "成员";
  return `
    <article class="card" data-kind="player" data-id="${player.account_id}">
      <div class="card-head">
        <div class="title">
          <strong>${fmt(player.name, "Unknown")}</strong>
          <span>${position}</span>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><span class="stat-value">${num(player.games_played)}</span><span class="stat-label">场次</span></div>
        <div class="stat"><span class="stat-value">${num(player.wins)}</span><span class="stat-label">胜场</span></div>
        <div class="stat"><span class="stat-value">${pct(player.win_rate)}</span><span class="stat-label">胜率</span></div>
      </div>
    </article>`;
}

function poolCard(item) {
  return `
    <article class="card" data-kind="pool">
      <div class="card-head">
        <img class="hero-icon" src="${item.icon_url || ""}" alt="">
        <div class="title">
          <strong>${fmt(item.display_name, "Unknown")}</strong>
          <span>${fmt(item.display_attr)} · ${fmt(item.display_attack_type)}</span>
        </div>
      </div>
      <div class="tags">${item.display_roles.map((role) => `<span class="tag">${role}</span>`).join("")}</div>
      <div class="stats">
        <div class="stat"><span class="stat-value">${num(item.match_games || item.games)}</span><span class="stat-label">${item.match_games ? "比赛使用" : "生涯使用"}</span></div>
        <div class="stat"><span class="stat-value">${num(item.match_wins || item.win)}</span><span class="stat-label">胜场</span></div>
        <div class="stat"><span class="stat-value">${pct(item.match_win_rate || item.win_rate)}</span><span class="stat-label">${item.match_games ? "比赛胜率" : "生涯胜率"}</span></div>
      </div>
    </article>`;
}

async function showDetail(kind, id) {
  if (kind === "team") {
    const team = state.data.teams.find((item) => String(item.team_id) === String(id));
    state.selectedTeam = team || null;
    state.selectedPlayer = null;
    state.selectedMatch = null;
    state.matchDetail = null;
    state.teamAnalysis = null;
    state.comboDetail = null;
    state.analysisPatch = "";
    state.analysisLeague = "";
    state.teamMatchPage = 1;
    state.teamDetail = await api(`/api/team-detail?team_id=${id}&page=1&page_size=12`);
    state.data.teamPlayers = state.teamDetail.players || [];
    setView("players");
    return;
  }

  if (kind === "player") {
    const player = state.data.teamPlayers.find((item) => String(item.account_id) === String(id));
    state.selectedPlayer = player || null;
    const heroes = await api(`/api/player-heroes?account_id=${id}`);
    els.detail.innerHTML = `
      <div class="detail-panel">
        <h3>${fmt(player?.name, "Unknown")} 英雄池</h3>
        <p class="meta">优先展示历史比赛解析出的英雄池；没有比赛样本时展示 OpenDota 生涯统计。</p>
        ${heroes.length ? `<div class="pool-grid">${heroes.slice(0, 24).map(poolCard).join("")}</div>` : `<div class="empty">该成员英雄池尚未同步。</div>`}
      </div>`;
    return;
  }

  if (kind === "hero") {
    const hero = state.data.heroes.find((item) => String(item.hero_id) === String(id));
    state.selectedHero = hero || null;
    state.heroBackView = state.view === "hero" ? "heroes" : state.view;
    state.heroMatchupSearch = "";
    const [matchups, recentMatches] = await Promise.all([
      api(`/api/hero-matchups?hero_id=${id}&min_games=2`),
      api(`/api/hero-recent-matches?hero_id=${id}&limit=12`),
    ]);
    state.heroMatchups = matchups;
    state.heroRecentMatches = recentMatches;
    setView("hero");
    return;
  }

  if (kind === "hero-inline") {
    const hero = state.data.heroes.find((item) => String(item.hero_id) === String(id));
    const matchups = await api(`/api/hero-matchups?hero_id=${id}&min_games=2`);
    els.detail.innerHTML = `
      <div class="detail-panel">
        <h3>${hero.display_name}</h3>
        <div class="tags">${hero.display_roles.map((role) => `<span class="tag">${role}</span>`).join("")}</div>
        <div class="detail-grid">
          <div class="stat"><span class="stat-value">${pct(hero.pro_win_rate)}</span><span class="stat-label">职业胜率</span></div>
          <div class="stat"><span class="stat-value">${num(hero.pro_pick)}</span><span class="stat-label">职业选用</span></div>
          <div class="stat"><span class="stat-value">${num(hero.pro_ban)}</span><span class="stat-label">职业禁用</span></div>
          <div class="stat"><span class="stat-value">${pct(hero.pub_win_rate)}</span><span class="stat-label">路人胜率</span></div>
        </div>
        <div class="section-title compact">
          <h3>对抗胜率</h3>
          <span>当前本地比赛样本</span>
        </div>
        ${heroMatchupsTable(matchups)}
      </div>`;
    return;
  }

  if (kind === "match") {
    state.selectedMatch = id;
    state.reviewDetail = null;
    state.matchDetail = await api(`/api/match-detail?match_id=${id}`);
    setView("match");
  }
}

function attachDetailActions() {
  document.querySelectorAll("[data-review-match]").forEach((button) => {
    button.addEventListener("click", () => loadMatchReview(button.dataset.reviewMatch));
  });
  const slider = document.querySelector("#reviewSlider");
  if (slider && state.reviewDetail) {
    slider.addEventListener("input", () => {
      const minute = Number(slider.value);
      const label = document.querySelector("#reviewMinute");
      const snapshot = document.querySelector("#reviewSnapshot");
      const items = document.querySelector("#reviewItems");
      if (label) label.textContent = minute;
      if (snapshot) snapshot.innerHTML = reviewSnapshot(state.reviewDetail, minute);
      if (items) items.innerHTML = reviewItemsBlock(state.reviewDetail, minute);
    });
  }
}

async function loadMatchReview(matchId) {
  state.view = "review";
  els.viewLabel.textContent = views.review.label;
  els.viewTitle.textContent = "比赛复盘";
  els.grid.innerHTML = `<section class="page-panel"><div class="loading-panel">正在读取更详细的比赛资料...</div></section>`;
  els.detail.innerHTML = "";
  state.reviewDetail = await api(`/api/match-review?match_id=${matchId}`);
  render();
  attachDetailActions();
}

function renderTeamDetail() {
  const detail = state.teamDetail;
  if (!detail) {
    els.grid.innerHTML = `<div class="empty">战队详情加载中。</div>`;
    return;
  }

  const team = detail.team || state.selectedTeam || {};
  const players = currentRows();
  const pointsText = team.ti_points ? ` · TI/EPT积分 ${num(team.ti_points)}` : "";
  els.grid.innerHTML = `
    <section class="team-detail">
      <header class="team-detail-head">
        ${team.logo_url ? `<img class="team-logo" src="${team.logo_url}" alt="">` : ""}
        <div>
          <h3>${fmt(team.name, "Unknown")}</h3>
          <p>${fmt(team.tag)} · 评级 ${fmt(team.rating)} · 胜率 ${pct(team.win_rate)}${pointsText}</p>
        </div>
      </header>
      <div class="page-actions">
        <button class="secondary-action" data-open-analysis="1">进入战队分析</button>
      </div>

      <div class="section-title">
        <h3>当前阵容</h3>
      </div>
      <div class="group-grid">
        ${players.length ? players.map(playerCard).join("") : `<div class="empty">该战队当前成员不足或尚未同步。</div>`}
      </div>

      <div class="section-title">
        <h3>历史比赛</h3>
      </div>
      ${detail.live_error ? `<div class="empty">实时同步失败，正在展示本地缓存。</div>` : ""}
      ${matchesTable(detail.matches || [])}
      ${pagination(detail.pagination)}
    </section>`;

  els.grid.querySelectorAll(".card").forEach((card) => {
    card.addEventListener("click", () => showDetail(card.dataset.kind, card.dataset.id));
  });
  els.grid.querySelectorAll("[data-page]").forEach((button) => {
    button.addEventListener("click", () => loadTeamPage(Number(button.dataset.page)));
  });
  els.grid.querySelectorAll("[data-match-id]").forEach((row) => {
    row.addEventListener("click", () => showDetail("match", row.dataset.matchId));
  });
  els.grid.querySelectorAll("[data-open-analysis]").forEach((button) => {
    button.addEventListener("click", loadTeamAnalysisPage);
  });
}

async function loadTeamAnalysisPage() {
  if (!state.selectedTeam) return;
  state.teamAnalysis = null;
  state.comboDetail = null;
  state.analysisPatch = "";
  state.analysisLeague = "";
  setView("analysis");
  state.analysisLoading = true;
  renderGrid();
  state.teamAnalysis = await api(`/api/team-analysis?team_id=${state.selectedTeam.team_id}`);
  state.analysisLoading = false;
  renderGrid();
}

function renderAnalysisPage() {
  els.grid.innerHTML = `
    <section class="team-detail">
      <div class="page-actions">
        <button class="secondary-action" data-back-team="1">返回战队详情</button>
      </div>
      ${teamAnalysisPanel(state.teamAnalysis)}
      ${comboMatchesPanel(state.comboDetail)}
    </section>`;
  els.grid.querySelectorAll("[data-back-team]").forEach((button) => button.addEventListener("click", () => setView("players")));
  els.grid.querySelectorAll("[data-analysis-filter]").forEach((select) => {
    select.addEventListener("change", () => updateAnalysisFilter(select.dataset.analysisFilter, select.value));
  });
  els.grid.querySelectorAll("[data-combo]").forEach((button) => {
    button.addEventListener("click", () => loadComboMatches(button.dataset.hero1, button.dataset.hero2));
  });
  els.grid.querySelectorAll("[data-match-id]").forEach((row) => {
    row.addEventListener("click", () => showDetail("match", row.dataset.matchId));
  });
}

function heroAvatar(hero, className = "mini-hero") {
  const knownHero = hero?.hero_id ? state.data.heroes.find((item) => String(item.hero_id) === String(hero.hero_id)) : null;
  const src = hero?.hero_icon_url || hero?.icon_url || knownHero?.icon_url || hero?.hero_img_url || hero?.img_url || knownHero?.img_url || "";
  const name = hero?.hero_name || hero?.display_name || "英雄";
  const heroId = hero?.hero_id ? ` data-hero-id="${hero.hero_id}"` : "";
  if (!src) return `<span class="${className} fallback hero-avatar-link"${heroId} title="${name}">${name.slice(0, 2)}</span>`;
  return `<img class="${className} hero-avatar-link"${heroId} src="${src}" alt="${name}" title="${name}">`;
}

function teamAnalysisPanel(analysis) {
  if (state.analysisLoading) {
    return `
      <section class="analysis-board">
        <div class="section-title"><h3>战队分析</h3><span>正在按筛选重算</span></div>
        <div class="loading-panel">加载中...</div>
      </section>`;
  }
  if (!analysis) return "";
  const patches = analysis.filters?.patches || [];
  const leagues = analysis.filters?.leagues || [];
  return `
    <section class="analysis-board">
      <div class="section-title">
        <h3>战队分析</h3>
        <span>${num(analysis.matches_used)} 场当前阵容样本</span>
      </div>
      <div class="analysis-tools">
        <select data-analysis-filter="patch" aria-label="版本筛选">
          <option value="">全部版本</option>
          ${patches.map((item) => `<option value="${item.value}" ${state.analysisPatch === String(item.value) ? "selected" : ""}>${item.label} · ${num(item.matches)}场</option>`).join("")}
        </select>
        <select data-analysis-filter="league" aria-label="赛事筛选">
          <option value="">全部赛事</option>
          ${leagues.map((item) => `<option value="${item.value}" ${state.analysisLeague === item.value ? "selected" : ""}>${item.label} · ${num(item.matches)}场</option>`).join("")}
        </select>
      </div>
      <div class="analysis-columns">
        <section>
          <h3>常用英雄组合</h3>
          ${synergyList(analysis.synergies || [])}
        </section>
        <section>
          <h3>队员近期常用英雄</h3>
          ${playerRecentHeroes(analysis.players || [])}
        </section>
      </div>
    </section>`;
}

function synergyList(items) {
  if (!items.length) return `<div class="empty">当前筛选下暂无组合样本。</div>`;
  return `
    <div class="synergy-list">
      ${items.slice(0, 12).map((item) => `
        <article class="synergy-row">
          <button class="hero-pair combo-button" data-combo="1" data-hero1="${item.hero1.hero_id}" data-hero2="${item.hero2.hero_id}" title="查看组合比赛">
            ${heroAvatar(item.hero1)}
            ${heroAvatar(item.hero2)}
          </button>
          <div>
            <strong>${item.hero1.hero_name} + ${item.hero2.hero_name}</strong>
            <span>${item.avg_pick_order ? `组合平均第 ${item.avg_pick_order} 手成型` : "暂无选人顺序"}</span>
          </div>
          <div class="row-stat">
            <strong>${pct(item.win_rate)}</strong>
            <span>${num(item.games)} 场</span>
          </div>
        </article>`).join("")}
    </div>`;
}

function playerRecentHeroes(players) {
  if (!players.length) return `<div class="empty">暂无队员英雄样本。</div>`;
  return `
    <div class="player-usage-list">
      ${players.map((player) => `
        <article class="player-usage">
          <div class="usage-head">
            <strong>${fmt(player.name, "Unknown")}</strong>
            <span>${player.position ? `${player.position}号位` : "成员"}</span>
          </div>
          <div class="usage-heroes">
            ${(player.heroes || []).length ? player.heroes.map((hero) => `
              <div class="usage-hero">
                ${heroAvatar(hero)}
                <span>${num(hero.games)}场 · ${pct(hero.win_rate)}</span>
              </div>`).join("") : `<span class="meta">暂无样本</span>`}
          </div>
        </article>`).join("")}
    </div>`;
}

async function updateAnalysisFilter(kind, value) {
  if (!state.selectedTeam) return;
  if (kind === "patch") state.analysisPatch = value;
  if (kind === "league") state.analysisLeague = value;
  state.analysisLoading = true;
  state.comboDetail = null;
  renderGrid();
  const params = new URLSearchParams({ team_id: state.selectedTeam.team_id });
  if (state.analysisPatch) params.set("patch", state.analysisPatch);
  if (state.analysisLeague) params.set("league", state.analysisLeague);
  state.teamAnalysis = await api(`/api/team-analysis?${params.toString()}`);
  state.analysisLoading = false;
  renderGrid();
}

async function loadComboMatches(hero1, hero2) {
  if (!state.selectedTeam) return;
  state.comboLoading = true;
  state.comboDetail = { loading: true };
  renderGrid();
  const params = new URLSearchParams({
    team_id: state.selectedTeam.team_id,
    hero1_id: hero1,
    hero2_id: hero2,
  });
  if (state.analysisPatch) params.set("patch", state.analysisPatch);
  if (state.analysisLeague) params.set("league", state.analysisLeague);
  state.comboDetail = await api(`/api/team-combo-matches?${params.toString()}`);
  state.comboLoading = false;
  renderGrid();
}

function comboMatchesPanel(detail) {
  if (!detail) return "";
  if (detail.loading || state.comboLoading) {
    return `<section class="combo-detail"><div class="loading-panel">正在读取组合比赛...</div></section>`;
  }
  return `
    <section class="combo-detail">
      <div class="section-title">
        <h3>${detail.hero1.hero_name} + ${detail.hero2.hero_name}</h3>
        <span>${num(detail.matches.length)} 场组合比赛</span>
      </div>
      ${matchesTable(detail.matches || [])}
    </section>`;
}

function matchesTable(matches) {
  if (!matches.length) return `<div class="empty">暂无比赛记录。</div>`;
  return `
    <table class="table">
      <thead>
        <tr><th>时间</th><th>赛事</th><th>对手</th><th>结果</th><th>比分</th><th>时长</th></tr>
      </thead>
      <tbody>
        ${matches.map((match) => `
          <tr class="match-row ${match.has_detail ? "cached" : ""}" data-match-id="${match.match_id}">
            <td>${dateText(match.start_time)}</td>
            <td>${fmt(match.league_name, "未知赛事")}</td>
            <td>${fmt(match.opposing_team_name, "未知对手")}</td>
            <td><span class="result ${match.result === "胜" ? "win" : "loss"}">${match.result}</span></td>
            <td>${fmt(match.radiant_score)} - ${fmt(match.dire_score)}</td>
            <td>${durationText(match.duration)}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

function matchDetailPanel(match) {
  const radiantWin = match.radiant_win;
  const goldDiff = match.gold_10_diff;
  return `
    <div class="match-detail page-panel">
      <div class="page-actions">
        <button class="secondary-action" data-back-team="1">返回战队详情</button>
      </div>
      <header class="match-hero">
        <div class="match-team ${radiantWin ? "winner" : ""}">
          <span>天辉</span>
          <strong>${fmt(match.radiant_name)}</strong>
          <b>${num(match.radiant_score)}</b>
        </div>
        <div class="match-center">
          <span>${fmt(match.league_name, "未知赛事")}</span>
          <strong>${radiantWin ? "天辉获胜" : "夜魇获胜"}</strong>
          <small>${dateText(match.start_time)} · ${durationText(match.duration)}</small>
        </div>
        <div class="match-team dire ${!radiantWin ? "winner" : ""}">
          <span>夜魇</span>
          <strong>${fmt(match.dire_name)}</strong>
          <b>${num(match.dire_score)}</b>
        </div>
      </header>

      <div class="match-strip">
        <div class="stat"><span class="stat-value">${num(match.radiant_gold_10)}</span><span class="stat-label">天辉 10 分钟经济</span></div>
        <div class="stat"><span class="stat-value">${advantageText(goldDiff, "天辉", "夜魇", "经济")}</span><span class="stat-label">10 分钟经济差</span></div>
        <div class="stat"><span class="stat-value">${num(match.dire_gold_10)}</span><span class="stat-label">夜魇 10 分钟经济</span></div>
      </div>

      ${draftTimeline(match.picks_bans || [])}
      <div class="review-action">
        <button class="primary-action" data-review-match="${match.match_id}">比赛复盘</button>
      </div>
      <div class="match-columns">
        ${playerTable("天辉", match.players?.radiant || [], radiantWin)}
        ${playerTable("夜魇", match.players?.dire || [], !radiantWin)}
      </div>
    </div>`;
}

function renderMatchPage() {
  if (!state.matchDetail) {
    els.grid.innerHTML = `<section class="page-panel"><div class="empty">请先选择一场比赛。</div></section>`;
    return;
  }
  els.grid.innerHTML = matchDetailPanel(state.matchDetail);
  els.grid.querySelectorAll("[data-back-team]").forEach((button) => button.addEventListener("click", () => setView("players")));
  els.grid.querySelectorAll("[data-review-match]").forEach((button) => button.addEventListener("click", () => loadMatchReview(button.dataset.reviewMatch)));
}

function renderReviewPage() {
  if (!state.reviewDetail) {
    els.grid.innerHTML = `<section class="page-panel"><div class="loading-panel">正在读取更详细的比赛资料...</div></section>`;
    return;
  }
  els.grid.innerHTML = `<section class="page-panel">
    <div class="page-actions">
      <button class="secondary-action" data-back-match="1">返回比赛详情</button>
    </div>
    ${reviewPanel(state.reviewDetail)}
  </section>`;
  els.grid.querySelectorAll("[data-back-match]").forEach((button) => button.addEventListener("click", () => setView("match")));
  attachDetailActions();
}

function draftTimeline(items) {
  if (!items.length) return "";
  const radiant = items.filter((item) => item.team === 0);
  const dire = items.filter((item) => item.team === 1);
  return `
    <section class="draft-board">
      ${draftSide("天辉 BP", radiant)}
      ${draftSide("夜魇 BP", dire)}
    </section>`;
}

function draftSide(title, items) {
  return `
    <div class="draft-side">
      <h3>${title}</h3>
      <div class="draft-line">
        ${items.map((item) => `
          <span class="draft-pill ${item.is_pick ? "pick" : "ban"}" title="第 ${num(item.display_order)} 手 · ${item.is_pick ? "选择" : "禁用"}：${item.hero_name}">
            ${heroAvatar(item, "draft-hero")}
            <b>${num(item.display_order)}</b>
            <em>${item.is_pick ? "选" : "禁"}</em>
          </span>`).join("")}
      </div>
    </div>`;
}

function playerTable(label, players, won) {
  return `
    <section class="side-table ${won ? "winner" : ""}">
      <h3>${label}</h3>
      <table class="table compact-table">
        <thead>
          <tr><th>选手</th><th>英雄</th><th>装备</th><th>KDA</th><th>GPM</th><th>XPM</th><th>10分经济</th></tr>
        </thead>
        <tbody>
          ${players.map((player) => `
            <tr>
              <td>${fmt(player.name)}</td>
              <td>${heroAvatar(player)}</td>
              <td>${itemLine(player)}</td>
              <td>${num(player.kills)} / ${num(player.deaths)} / ${num(player.assists)}</td>
              <td>${num(player.gold_per_min)}</td>
              <td>${num(player.xp_per_min)}</td>
              <td>${num(player.gold_10)}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </section>`;
}

function itemLine(player) {
  const items = [...(player.items || []), player.neutral_item].filter(Boolean);
  if (!items.length) return `<span class="meta">暂无</span>`;
  return `<div class="item-line compact">${items.map(itemIcon).join("")}</div>`;
}

function itemIcon(item) {
  if (!item?.image_url) return `<span class="item-icon fallback" title="${fmt(item?.name)}">${fmt(item?.name, "?").slice(0, 1)}</span>`;
  return `<img class="item-icon" src="${item.image_url}" title="${fmt(item.name)}" alt="${fmt(item.name)}">`;
}

function reviewPanel(review) {
  const maxMinute = Math.max(1, Math.floor((review.timeline?.duration || 0) / 60));
  return `
    <section class="review-panel">
      <div class="section-title">
        <h3>比赛复盘</h3>
      </div>
      ${draftReviewCard(review.draft_review)}
      <div class="time-control">
        <label>时间窗口 <strong id="reviewMinute">10</strong> 分钟</label>
        <input id="reviewSlider" type="range" min="1" max="${maxMinute}" value="${Math.min(10, maxMinute)}">
      </div>
      <div id="reviewSnapshot">${reviewSnapshot(review, Math.min(10, maxMinute))}</div>
      <div id="reviewItems">${reviewItemsBlock(review, Math.min(10, maxMinute))}</div>
    </section>`;
}

function draftReviewCard(review) {
  if (!review) return "";
  return `
    <section class="draft-review ${review.level || ""}">
      <div>
        <h3>BP 影响评估</h3>
        <p>${review.verdict}</p>
        ${draftScoreDetails(review)}
      </div>
      <div class="review-score">
        <span>天辉 ${fmt(review.radiant?.score)}</span>
        <span>夜魇 ${fmt(review.dire?.score)}</span>
      </div>
    </section>`;
}

function draftScoreDetails(review) {
  const weights = review.weights || {};
  return `
    <div class="score-breakdown">
      ${scoreLine("组合", review.radiant?.components?.synergy, review.dire?.components?.synergy, weights.synergy)}
      ${scoreLine("对抗", review.radiant?.components?.matchup, review.dire?.components?.matchup, weights.matchup)}
      ${scoreLine("高分段", review.radiant?.components?.high_bracket, review.dire?.components?.high_bracket, weights.high_bracket)}
    </div>`;
}

function scoreLine(label, radiant, dire, weight) {
  const diff = radiant !== null && radiant !== undefined && dire !== null && dire !== undefined ? Math.abs(radiant - dire).toFixed(2) : "-";
  const leader = radiant === null || radiant === undefined || dire === null || dire === undefined
    ? "样本不足"
    : radiant >= dire ? `天辉高 ${diff}` : `夜魇高 ${diff}`;
  return `<span>${label} 权重 ${Math.round((weight || 0) * 100)}% · ${leader} · 天辉 ${fmt(radiant)} / 夜魇 ${fmt(dire)}</span>`;
}

function reviewSnapshot(review, minute) {
  const gold = timelineValue(review.timeline?.radiant_gold_adv, minute);
  const xp = timelineValue(review.timeline?.radiant_xp_adv, minute);
  const second = minute * 60;
  const fights = (review.teamfights || []).filter((fight) => (fight.start || 0) <= second);
  const activeWards = (review.wards || []).filter((ward) => (ward.time || 0) <= second && (ward.expires_at || 0) >= second);
  return `
    <div class="review-grid">
      <div class="stat"><span class="stat-value">${advantageText(gold, "天辉", "夜魇", "经济")}</span><span class="stat-label">当前经济差</span></div>
      <div class="stat"><span class="stat-value">${advantageText(xp, "天辉", "夜魇", "经验")}</span><span class="stat-label">当前经验差</span></div>
      <div class="stat"><span class="stat-value">${num(fights.length)}</span><span class="stat-label">已发生团战</span></div>
      <div class="stat"><span class="stat-value">${num(activeWards.length)}</span><span class="stat-label">当前生效眼位</span></div>
    </div>
    ${reviewMap(fights, activeWards)}`;
}

function reviewMap(fights, wards) {
  return `
    <section class="dota-map">
      ${(wards || []).slice(-60).map((ward) => {
        const sideClass = ward.side_key === "radiant" ? "ward-radiant" : "ward-dire";
        const typeClass = ward.type === "岗哨守卫" ? "ward-sentry" : "ward-observer";
        return mapPoint(ward, `${sideClass} ${typeClass}`);
      }).join("")}
      ${(fights || []).flatMap((fight) => fight.death_positions || []).slice(-30).map((pos) => mapPoint(pos, "fight")).join("")}
    </section>`;
}

function mapPoint(item, type) {
  if (item.x === null || item.x === undefined || item.y === null || item.y === undefined) return "";
  const x = Number(item.x);
  const y = Number(item.y);
  const normalized = normalizeMapCoords(x, y);
  const left = MINIMAP_COORDS.bounds.left + normalized.x * (MINIMAP_COORDS.bounds.right - MINIMAP_COORDS.bounds.left);
  const top = MINIMAP_COORDS.bounds.bottom - normalized.y * (MINIMAP_COORDS.bounds.bottom - MINIMAP_COORDS.bounds.top);
  const title = mapPointTitle(item);
  return `<span class="map-marker" style="left:${left}%;top:${top}%"><span class="map-point ${type}" title="${title}"></span><span class="map-tooltip">${title}</span></span>`;
}

function normalizeMapCoords(x, y) {
  if (Math.max(Math.abs(x), Math.abs(y)) > 256) {
    return {
      x: clamp01(x / MINIMAP_COORDS.worldMax),
      y: clamp01(y / MINIMAP_COORDS.worldMax),
    };
  }
  const span = MINIMAP_COORDS.max - MINIMAP_COORDS.min;
  return {
    x: clamp01((x - MINIMAP_COORDS.min) / span),
    y: clamp01((y - MINIMAP_COORDS.min) / span),
  };
}

function clamp01(value) {
  return Math.max(0, Math.min(1, value));
}

function mapPointTitle(item) {
  if (item.events && item.events.length) {
    const lines = item.events.map((event) => `${durationText(Math.max(0, event.time || 0))} ${event.killer}(${event.killer_hero}) 击杀 ${event.victim}(${event.victim_hero})`);
    return escapeAttr(`${lines.join("\n")}\n坐标 ${Math.round(item.x)}, ${Math.round(item.y)}`);
  }
  if (item.player) {
    return escapeAttr(`${durationText(Math.max(0, item.time || 0))} ${item.side} ${item.type} ${item.player}\n坐标 ${Math.round(item.x)}, ${Math.round(item.y)}`);
  }
  return escapeAttr(`死亡位置 x:${Math.round(item.x)} y:${Math.round(item.y)}`);
}

function escapeAttr(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function timelineValue(values, minute) {
  if (!values || !values.length) return null;
  const index = Math.min(values.length - 1, Math.max(0, minute - 1));
  return values[index];
}

function teamfightList(fights) {
  if (!fights.length) return `<section class="review-list"><h3>团战位置</h3><div class="empty">该时间前暂无团战。</div></section>`;
  return `
    <section class="review-list">
      <h3>团战位置</h3>
      ${fights.map((fight) => `
        <article class="review-row">
          <strong>${durationText(Math.max(0, fight.start || 0))} - ${durationText(Math.max(0, fight.end || 0))}</strong>
          <span>死亡 天辉 ${num(fight.radiant_deaths)} / 夜魇 ${num(fight.dire_deaths)} · ${killSummary(fight.kills)} · 坐标 ${positionText(fight.death_positions)}</span>
        </article>`).join("")}
    </section>`;
}

function killSummary(kills) {
  if (!kills || !kills.length) return "暂无击杀明细";
  return kills.slice(0, 4).map((event) => `${event.killer} 击杀 ${event.victim}`).join("，");
}

function wardList(wards) {
  if (!wards.length) return `<section class="review-list"><h3>双方眼位</h3><div class="empty">该时间前暂无眼位记录。</div></section>`;
  return `
    <section class="review-list">
      <h3>双方眼位</h3>
      ${wards.map((ward) => `
        <article class="review-row">
          <strong>${durationText(Math.max(0, ward.time || 0))} · ${ward.side}</strong>
          <span>${ward.type} · ${ward.player} · ${positionText([ward])}</span>
        </article>`).join("")}
    </section>`;
}

function positionText(items) {
  const first = (items || []).find((item) => item.x !== null && item.x !== undefined && item.y !== null && item.y !== undefined);
  if (!first) return "-";
  return `(${Math.round(first.x)}, ${Math.round(first.y)})`;
}

function reviewPlayerItems(title, players) {
  return `
    <section class="review-list">
      <h3>${title}</h3>
      ${players.map((player) => `
        <article class="review-player">
          <div>${heroAvatar(player)}<strong>${fmt(player.name)}</strong></div>
          <div class="item-line">
            ${(player.purchase_log || []).slice(0, 10).map((item) => item.image_url ? `<img class="item-icon" src="${item.image_url}" title="${durationText(Math.max(0, item.time || 0))} ${item.name}" alt="${item.name}">` : `<span>${item.name}</span>`).join("")}
          </div>
        </article>`).join("")}
    </section>`;
}

function reviewItemsBlock(review, minute) {
  return `
    <div class="review-columns">
      ${reviewPlayerItems("天辉当前出装", filterPlayerItems(review.players?.radiant || [], minute))}
      ${reviewPlayerItems("夜魇当前出装", filterPlayerItems(review.players?.dire || [], minute))}
    </div>`;
}

function filterPlayerItems(players, minute) {
  const second = minute * 60;
  return players.map((player) => ({
    ...player,
    purchase_log: (player.purchase_log || []).filter((item) => (item.time || 0) <= second).slice(-6),
  }));
}

function heroMatchupsTable(items) {
  if (!items.length) return `<div class="empty">暂无足够对抗样本。</div>`;
  return `
    <table class="table compact-table">
      <thead><tr><th>对手</th><th>样本</th><th>胜率</th><th>10 分钟经济</th></tr></thead>
      <tbody>
        ${items.slice(0, 18).map((item) => `
          <tr>
            <td>${heroAvatar({ hero_id: item.opponent_hero_id, hero_name: item.opponent_hero_name })}</td>
            <td>${num(item.games)}</td>
            <td>${pct(item.win_rate)}</td>
            <td>${advantageText(item.avg_gold_10_delta, "本英雄", "对手", "经济")}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

function heroRecentMatchesTable(matches) {
  if (!matches.length) return `<div class="empty">本地比赛缓存中暂无该英雄近期出场。</div>`;
  return `
    <table class="table hero-recent-table">
      <thead>
        <tr><th>日期</th><th>赛事</th><th>选用方</th><th>阵容</th><th>比分</th><th>对方阵容</th><th>版本</th></tr>
      </thead>
      <tbody>
        ${matches.map((match) => {
          const pickedRadiant = match.picked_by_side === "天辉";
          const picks = pickedRadiant ? match.radiant_picks : match.dire_picks;
          const enemyPicks = pickedRadiant ? match.dire_picks : match.radiant_picks;
          const score = pickedRadiant ? `${num(match.radiant_score)} : ${num(match.dire_score)}` : `${num(match.dire_score)} : ${num(match.radiant_score)}`;
          return `
            <tr class="match-row" data-match-id="${match.match_id}">
              <td>${dateText(match.start_time)}</td>
              <td>${fmt(match.league_name, "未知赛事")}</td>
              <td><strong>${fmt(match.picked_by, "未知队伍")}</strong><span class="meta">${fmt(match.picked_by_player)} · ${match.result}</span></td>
              <td><div class="hero-pair wide">${picks.map((hero) => heroAvatar(hero)).join("")}</div></td>
              <td>${score}</td>
              <td><div class="hero-pair wide">${enemyPicks.map((hero) => heroAvatar(hero)).join("")}</div></td>
              <td>${fmt(match.patch_name || match.patch)}</td>
            </tr>`;
        }).join("")}
      </tbody>
    </table>`;
}

async function loadMatchupBoard() {
  const params = new URLSearchParams();
  if (state.laneA1HeroId) params.set("lane_a_pos1", state.laneA1HeroId);
  if (state.laneA5HeroId) params.set("lane_a_pos5", state.laneA5HeroId);
  if (state.laneB3HeroId) params.set("lane_b_pos3", state.laneB3HeroId);
  if (state.laneB4HeroId) params.set("lane_b_pos4", state.laneB4HeroId);
  state.matchupBoard = await api(`/api/matchup-board?${params.toString()}`);
  renderGrid();
}

function renderMatchupsPage() {
  if (!state.matchupBoard) {
    els.grid.innerHTML = `<section class="page-panel"><div class="loading-panel">正在读取对抗榜...</div></section>`;
    loadMatchupBoard();
    return;
  }
  els.grid.innerHTML = `
    <section class="page-panel">
      <div class="matchup-tools">
        <label>1号位<select id="laneA1Hero">${heroOptions(state.laneA1HeroId, "任意英雄")}</select></label>
        <label>5号位<select id="laneA5Hero">${heroOptions(state.laneA5HeroId, "任意英雄")}</select></label>
        <label>3号位<select id="laneB3Hero">${heroOptions(state.laneB3HeroId, "任意英雄")}</select></label>
        <label>4号位<select id="laneB4Hero">${heroOptions(state.laneB4HeroId, "任意英雄")}</select></label>
      </div>
      ${laneMatchupBoard(state.matchupBoard.lane_combo || [], state.matchupBoard.summary || {})}
    </section>`;
  [
    ["#laneA1Hero", "laneA1HeroId"],
    ["#laneA5Hero", "laneA5HeroId"],
    ["#laneB3Hero", "laneB3HeroId"],
    ["#laneB4Hero", "laneB4HeroId"],
  ].forEach(([selector, key]) => {
    document.querySelector(selector).addEventListener("change", (event) => {
      state[key] = event.target.value;
      state.matchupBoard = null;
      renderGrid();
    });
  });
}

function heroOptions(selected, emptyLabel) {
  return `<option value="">${emptyLabel}</option>${state.data.heroes.map((hero) => `<option value="${hero.hero_id}" ${String(selected) === String(hero.hero_id) ? "selected" : ""}>${hero.display_name}</option>`).join("")}`;
}

function singleMatchupTable(items) {
  if (!items.length) return `<div class="empty">暂无对抗样本。</div>`;
  return `
    <table class="table compact-table">
      <thead><tr><th>英雄</th><th>对手</th><th>样本</th><th>胜率</th></tr></thead>
      <tbody>
        ${items.slice(0, 18).map((item) => `
          <tr>
            <td>${fmt(item.hero_name)}</td>
            <td>${fmt(item.opponent_hero_name)}</td>
            <td>${num(item.games)}</td>
            <td>${pct(item.win_rate)}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

function comboMatchupTable(items) {
  if (!items.length) return `<div class="empty">当前分路组合暂无样本。</div>`;
  return `
    <div class="combo-matchup-list">
      ${items.map((item) => `
        <article class="combo-matchup-row">
          <div class="hero-pair">${item.ally_heroes.map((hero) => heroAvatar(hero)).join("")}</div>
          <strong>对抗</strong>
          <div class="hero-pair">${item.enemy_heroes.map((hero) => heroAvatar(hero)).join("")}</div>
          <div class="row-stat"><strong>${pct(item.win_rate)}</strong><span>${num(item.games)} 场</span></div>
        </article>`).join("")}
    </div>`;
}

function lanePerspective() {
  const hasSafeLane = Boolean(state.laneA1HeroId || state.laneA5HeroId);
  const hasOffLane = Boolean(state.laneB3HeroId || state.laneB4HeroId);
  if (hasOffLane && !hasSafeLane) {
    return {
      side: "offlane",
      title: "3/4 组合对线看板",
      subjectLabel: "3号位 + 4号位",
      opponentLabel: "对手 1号位 + 5号位",
      heroLabels: ["1号位", "5号位"],
      scoreLabel: "3/4 胜率",
    };
  }
  return {
    side: "safelane",
    title: "1/5 组合对线看板",
    subjectLabel: "1号位 + 5号位",
    opponentLabel: "对手 3号位 + 4号位",
    heroLabels: ["3号位", "4号位"],
    scoreLabel: "1/5 胜率",
  };
}

function laneMatchupBoard(items, summary) {
  const perspective = lanePerspective();
  if (!items.length) return `<div class="empty">比赛中没有对应数据。可以减少已选英雄，先看某一侧组合对所有对线的样本。</div>`;
  const rows = lanePerspectiveRows(items, perspective);
  const goodRows = rows.filter((item) => item.score !== null && item.score !== undefined).slice().sort((a, b) => (b.score - a.score) || (b.games - a.games)).slice(0, 6);
  const badRows = rows.filter((item) => item.score !== null && item.score !== undefined).slice().sort((a, b) => (a.score - b.score) || (b.games - a.games)).slice(0, 6);
  const heroOne = aggregateLaneHero(rows, 0, perspective.heroLabels[0]).slice(0, 8);
  const heroTwo = aggregateLaneHero(rows, 1, perspective.heroLabels[1]).slice(0, 8);
  const displayWinRate = perspective.side === "offlane" && summary.win_rate !== null && summary.win_rate !== undefined
    ? 100 - summary.win_rate
    : summary.win_rate;
  return `
    <section class="matchup-board">
      <div class="matchup-summary">
        <article><strong>${num(summary.games)}</strong><span>样本</span></article>
        <article><strong>${pct(displayWinRate)}</strong><span>${perspective.scoreLabel}</span></article>
        <article><strong>${goodRows.length ? pct(goodRows[0].score) : "-"}</strong><span>最佳对线</span></article>
        <article><strong>${badRows.length ? pct(badRows[0].score) : "-"}</strong><span>风险对线</span></article>
      </div>
      <div class="section-title compact">
        <h3>${perspective.title}</h3>
      </div>
      <div class="matchup-columns">
        ${laneMatchupPanel("好打的对线组合", goodRows, perspective)}
        ${laneMatchupPanel("不好打的对线组合", badRows, perspective)}
      </div>
      <div class="matchup-columns">
        ${laneHeroPanel(`按${perspective.heroLabels[0]}聚合`, heroOne, perspective)}
        ${laneHeroPanel(`按${perspective.heroLabels[1]}聚合`, heroTwo, perspective)}
      </div>
      <details class="matchup-raw">
        <summary>全部组合样本</summary>
        ${laneComboMatchupTable(rows, perspective)}
      </details>
    </section>`;
}

function lanePerspectiveRows(items, perspective) {
  return items.map((item) => {
    const subject = perspective.side === "offlane" ? item.lane_b_heroes : item.lane_a_heroes;
    const opponent = perspective.side === "offlane" ? item.lane_a_heroes : item.lane_b_heroes;
    const score = item.win_rate === null || item.win_rate === undefined
      ? null
      : perspective.side === "offlane" ? 100 - item.win_rate : item.win_rate;
    return {
      ...item,
      subject_heroes: subject,
      opponent_heroes: opponent,
      score,
      perspective_wins: perspective.side === "offlane" ? item.games - item.wins : item.wins,
    };
  });
}

function aggregateLaneHero(rows, heroIndex, label) {
  const grouped = new Map();
  rows.forEach((row) => {
    const hero = row.opponent_heroes[heroIndex];
    if (!hero) return;
    const key = hero.hero_id;
    const item = grouped.get(key) || { hero, label, games: 0, wins: 0 };
    item.games += row.games || 0;
    item.wins += row.perspective_wins || 0;
    grouped.set(key, item);
  });
  return [...grouped.values()]
    .map((item) => ({ ...item, score: item.games ? Math.round((item.wins * 10000) / item.games) / 100 : null }))
    .sort((a, b) => (b.score - a.score) || (b.games - a.games));
}

function laneMatchupPanel(title, rows, perspective) {
  return `
    <section class="matchup-panel">
      <h3>${title}</h3>
      ${rows.length ? rows.map((row) => laneComboCard(row, perspective)).join("") : `<div class="empty">暂无样本。</div>`}
    </section>`;
}

function laneHeroPanel(title, rows, perspective) {
  return `
    <section class="matchup-panel">
      <h3>${title}</h3>
      <div class="lane-hero-grid">
        ${rows.length ? rows.map((row) => `
          <article class="lane-hero-card">
            ${heroAvatar(row.hero, "matchup-hero")}
            <div>
              <strong>${row.hero.hero_name}</strong>
              <span>${row.label}</span>
            </div>
            <div class="row-stat"><strong>${pct(row.score)}</strong><span>${num(row.games)} 场</span></div>
          </article>`).join("") : `<div class="empty">暂无样本。</div>`}
      </div>
    </section>`;
}

function laneComboCard(row, perspective) {
  return `
    <article class="matchup-card">
      <div>
        <span class="meta">${perspective.subjectLabel}</span>
        <div class="hero-pair">${row.subject_heroes.map((hero) => heroAvatar(hero, "matchup-hero")).join("")}</div>
      </div>
      <div class="matchup-vs">vs</div>
      <div>
        <span class="meta">${perspective.opponentLabel}</span>
        <div class="hero-pair">${row.opponent_heroes.map((hero) => heroAvatar(hero, "matchup-hero")).join("")}</div>
      </div>
      <div class="row-stat"><strong>${pct(row.score)}</strong><span>${num(row.games)} 场</span></div>
    </article>`;
}

function laneComboMatchupTable(items, perspective = lanePerspective()) {
  if (!items.length) return `<div class="empty">比赛中没有对应数据。</div>`;
  return `
    <div class="combo-matchup-list">
      ${items.map((item) => `
        <article class="combo-matchup-row lane-combo-row">
          <div>
            <span class="meta">${perspective.subjectLabel}</span>
            <div class="hero-pair">${item.subject_heroes.map((hero) => heroAvatar(hero)).join("")}</div>
          </div>
          <strong>对线</strong>
          <div>
            <span class="meta">${perspective.opponentLabel}</span>
            <div class="hero-pair">${item.opponent_heroes.map((hero) => heroAvatar(hero)).join("")}</div>
          </div>
          <div class="row-stat"><strong>${pct(item.score)}</strong><span>${num(item.games)} 场</span></div>
        </article>`).join("")}
    </div>`;
}

function bpActionType() {
  return BP_ACTION_SEQUENCE[state.bp.currentTurn] || "done";
}

function bpSideForTurn() {
  return bpSideForTurnAt(state.bp.currentTurn);
}

function bpSideName(side) {
  return side === "radiant" ? "天辉" : "夜魇";
}

function bpTeamOptions(selected) {
  return `<option value="">选择战队</option>${state.data.teams.map((team) => `<option value="${team.team_id}" ${String(selected) === String(team.team_id) ? "selected" : ""}>${fmt(team.name)}</option>`).join("")}`;
}

function bpUsedHeroes() {
  return new Set([...state.bp.radiantPicks, ...state.bp.direPicks, ...state.bp.bans].map(String));
}

function bpTeamName(side) {
  const teamId = side === "radiant" ? state.bp.radiantTeamId : state.bp.direTeamId;
  const team = state.data.teams.find((item) => String(item.team_id) === String(teamId));
  return team ? fmt(team.name) : "未选择战队";
}

function bpTurnLabel(turn = state.bp.currentTurn) {
  const action = BP_ACTION_SEQUENCE[turn] || "done";
  if (action === "done") return "BP 已完成";
  return `${turn + 1}号位 · ${bpSideName(bpSideForTurnAt(turn))}${action === "pick" ? "选择" : "禁用"}`;
}

function bpSideForTurnAt(turn) {
  const item = BP_TURN_SEQUENCE[turn];
  if (!item) return null;
  const first = state.bp.firstPickSide;
  const second = first === "radiant" ? "dire" : "radiant";
  return item.side === "first" ? first : second;
}

function bpActionAt(turn) {
  return BP_ACTION_SEQUENCE[turn] || "done";
}

function bpBanRecords() {
  if (state.bp.banRecords.length) return state.bp.banRecords;
  return state.bp.bans.map((heroId, index) => ({ heroId, side: bpSideForTurnAt(index), turn: index }));
}

function bpBanSlots(side) {
  return BP_ACTION_SEQUENCE
    .map((action, turn) => ({ action, turn, side: bpSideForTurnAt(turn) }))
    .filter((item) => item.action === "ban" && item.side === side);
}

function bpPickSlots(side) {
  return BP_ACTION_SEQUENCE
    .map((action, turn) => ({ action, turn, side: bpSideForTurnAt(turn) }))
    .filter((item) => item.action === "pick" && item.side === side);
}

function bpSlotHero(slot) {
  if (slot.action === "ban") {
    const record = bpBanRecords().find((item) => item.turn === slot.turn);
    return record ? heroById(record.heroId) : null;
  }
  const picks = slot.side === "radiant" ? state.bp.radiantPicks : state.bp.direPicks;
  const index = bpPickSlots(slot.side).findIndex((item) => item.turn === slot.turn);
  return picks[index] ? heroById(picks[index]) : null;
}

function bpCanOpenSlot(slot) {
  return state.bp.started
    && slot.turn === state.bp.currentTurn
    && slot.side === state.bp.ownSide
    && slot.action === bpActionType()
    && !bpSlotHero(slot);
}

function bpStartEnabled() {
  return state.bp.radiantTeamId && state.bp.direTeamId;
}

function renderBpPage() {
  const action = bpActionType();
  const side = action === "done" ? null : bpSideForTurn();
  const isOwnTurn = action !== "done" && side === state.bp.ownSide;
  const recommendationKey = bpRecommendationKey();
  const winrateKey = bpWinrateKey();

  els.grid.innerHTML = `
    <section class="bp-page">
      ${bpSetupPanel()}

      ${state.bp.started ? `
        <div class="bp-status">
          <article><strong>${action === "done" ? "完成" : action === "pick" ? "选择" : "禁用"}</strong><span>当前动作</span></article>
          <article><strong>${side ? bpSideName(side) : "-"}</strong><span>行动方</span></article>
          <article><strong>${state.bp.currentTurn}/${BP_ACTION_SEQUENCE.length}</strong><span>进度</span></article>
          <article><strong>${isOwnTurn ? "你操作" : action === "done" ? "-" : "电脑"}</strong><span>控制</span></article>
        </div>

        <div class="bp-next">
          <strong>${bpTurnLabel()}</strong>
          <span>${action === "done" ? "整套 BP 已结束" : isOwnTurn ? "点击当前高亮槽位选择英雄" : state.bp.loading ? "电脑正在计算" : "电脑将按规则评分模型自动行动"}</span>
        </div>

        <div class="bp-board">
          ${bpSidePanel("天辉", "radiant")}
          ${bpSidePanel("夜魇", "dire")}
        </div>

        ${bpWinratePanel()}
      ` : ""}

      ${bpHistoryPanel()}
      ${state.bp.modalOpen ? bpHeroModal() : ""}
    </section>`;

  wireBpControls();
  if (state.bp.started && action !== "done" && !isOwnTurn && state.bp.recommendationKey !== recommendationKey && !state.bp.loading) {
    loadBpRecommendation();
  }
  if (state.bp.started && state.bp.winrateKey !== winrateKey && !state.bp.winrateLoading) {
    loadBpWinrate();
  }
  if (state.bp.started && action !== "done" && !isOwnTurn && state.bp.recommendation && state.bp.recommendationKey === recommendationKey && !state.bp.loading) {
    setTimeout(applyOpponentBpAction, 350);
  }
}

function bpSetupPanel() {
  return `
    <section class="bp-setup ${state.bp.started ? "compact" : ""}">
      <div class="bp-config">
        <label>先手
          <select id="bpFirstPick" ${state.bp.started ? "disabled" : ""}>
            <option value="radiant" ${state.bp.firstPickSide === "radiant" ? "selected" : ""}>天辉先手</option>
            <option value="dire" ${state.bp.firstPickSide === "dire" ? "selected" : ""}>夜魇先手</option>
          </select>
        </label>
        <label>己方阵营
          <select id="bpOwnSide" ${state.bp.started ? "disabled" : ""}>
            <option value="radiant" ${state.bp.ownSide === "radiant" ? "selected" : ""}>天辉</option>
            <option value="dire" ${state.bp.ownSide === "dire" ? "selected" : ""}>夜魇</option>
          </select>
        </label>
        <label>天辉战队
          <select id="bpRadiantTeam" ${state.bp.started ? "disabled" : ""}>${bpTeamOptions(state.bp.radiantTeamId)}</select>
        </label>
        <label>夜魇战队
          <select id="bpDireTeam" ${state.bp.started ? "disabled" : ""}>${bpTeamOptions(state.bp.direTeamId)}</select>
        </label>
        ${state.bp.started
          ? `<button class="secondary-action" id="bpReset">重置</button>`
          : `<button class="primary-action" id="bpStart" ${bpStartEnabled() ? "" : "disabled"}>开始 BP</button>`}
      </div>
    </section>`;
}

function bpSidePanel(title, side) {
  return `
    <section class="bp-side ${side}">
      <div class="bp-side-head">
        <div>
          <h3>${title}</h3>
          <span>${bpTeamName(side)}</span>
        </div>
        <strong>${side === state.bp.ownSide ? "我方" : "电脑"}</strong>
      </div>
      <div class="bp-slot-section">
        <span class="meta">禁用</span>
        <div class="bp-slots ban-slots">${bpBanSlots(side).map((slot, index) => bpSlotButton(slot, index + 1)).join("")}</div>
      </div>
      <div class="bp-slot-section">
        <span class="meta">选择</span>
        <div class="bp-slots pick-slots">${bpPickSlots(side).map((slot, index) => bpSlotButton(slot, index + 1)).join("")}</div>
      </div>
    </section>`;
}

function bpSlotButton(slot, number) {
  const hero = bpSlotHero(slot);
  const current = slot.turn === state.bp.currentTurn && state.bp.started;
  const clickable = bpCanOpenSlot(slot);
  const classes = [
    "bp-slot",
    slot.action,
    current ? "current" : "",
    clickable ? "clickable" : "",
    hero ? "filled" : "",
  ].filter(Boolean).join(" ");
  return `
    <button class="${classes}" data-bp-turn="${slot.turn}" ${clickable ? "" : "disabled"}>
      <span class="bp-slot-no">${number}</span>
      ${hero ? heroAvatar(hero, "bp-slot-hero") : `<span class="bp-slot-empty">${slot.action === "pick" ? "P" : "B"}</span>`}
    </button>`;
}

function heroById(heroId) {
  return state.data.heroes.find((hero) => String(hero.hero_id) === String(heroId)) || { hero_id: heroId, display_name: `Hero ${heroId}` };
}

function bpRecommendationKey() {
  return JSON.stringify({
    turn: state.bp.currentTurn,
    first: state.bp.firstPickSide,
    radiantTeam: state.bp.radiantTeamId,
    direTeam: state.bp.direTeamId,
    radiant: state.bp.radiantPicks,
    dire: state.bp.direPicks,
    bans: state.bp.bans,
  });
}

function bpWinrateKey() {
  return JSON.stringify({
    first: state.bp.firstPickSide,
    radiantTeam: state.bp.radiantTeamId,
    direTeam: state.bp.direTeamId,
    radiant: state.bp.radiantPicks,
    dire: state.bp.direPicks,
  });
}

function bpRecommendationParams() {
  const params = new URLSearchParams();
  params.set("current_turn", state.bp.currentTurn);
  params.set("first_pick_side", state.bp.firstPickSide);
  if (state.bp.radiantTeamId) params.set("radiant_team_id", state.bp.radiantTeamId);
  if (state.bp.direTeamId) params.set("dire_team_id", state.bp.direTeamId);
  if (state.bp.radiantPicks.length) params.set("radiant_picks", state.bp.radiantPicks.join(","));
  if (state.bp.direPicks.length) params.set("dire_picks", state.bp.direPicks.join(","));
  if (state.bp.bans.length) params.set("bans", state.bp.bans.join(","));
  params.set("limit", 8);
  return params;
}

function bpStateParams() {
  const params = bpRecommendationParams();
  params.delete("limit");
  return params;
}

async function loadBpRecommendation() {
  state.bp.loading = true;
  const key = bpRecommendationKey();
  renderGrid();
  state.bp.recommendation = await api(`/api/bp-recommend?${bpRecommendationParams().toString()}`);
  state.bp.recommendationKey = key;
  state.bp.loading = false;
  renderGrid();
}

async function loadBpWinrate() {
  state.bp.winrateLoading = true;
  const key = bpWinrateKey();
  state.bp.winrate = await api(`/api/draft-winrate?${bpStateParams().toString()}`);
  state.bp.winrateKey = key;
  state.bp.winrateLoading = false;
  maybeSaveBpHistory();
  renderGrid();
}

function bpWinratePanel() {
  const data = state.bp.winrate;
  if (state.bp.winrateLoading && !data) return `<section class="bp-winrate"><div class="loading-panel compact">正在计算阵容胜率...</div></section>`;
  if (!data) return `<section class="bp-winrate"><div class="empty">选择英雄后生成阵容胜率。</div></section>`;
  return `
    <section class="bp-winrate">
      <div class="section-title compact">
        <h3>阵容胜率预测</h3>
        <span>${state.bp.winrateLoading ? "更新中" : "Joblib 推理模型"}</span>
      </div>
      <div class="bp-winrate-bars">
        ${bpWinrateBar("天辉", data.radiant_winrate, "radiant")}
        ${bpWinrateBar("夜魇", data.dire_winrate, "dire")}
      </div>
      <div class="bp-model-note">
        <span>置信度：${fmt(data.confidence_label)}</span>
        <span>原始天辉胜率：${pct(data.raw_radiant_winrate)}</span>
        <span>校准：0.5 + (p - 0.5) * 0.35</span>
      </div>
    </section>`;
}

function bpWinrateBar(label, value, side) {
  const width = Math.max(0, Math.min(100, Number(value) || 0));
  return `
    <article class="bp-winrate-row ${side}">
      <div><strong>${label}</strong><span>${pct(value)}</span></div>
      <div class="bp-winrate-track"><span style="width:${width}%"></span></div>
    </article>`;
}

function bpHistoryPanel() {
  return `
    <section class="bp-history">
      <div class="section-title compact">
        <h3>模拟历史</h3>
        <span>${state.bp.history.length} 条</span>
      </div>
      ${state.bp.history.length ? `
        <div class="bp-history-list">
          ${state.bp.history.slice(0, 8).map((item) => bpHistoryRow(item)).join("")}
        </div>
      ` : `<div class="empty">完成一局 BP 后会自动记录在这里。</div>`}
    </section>`;
}

function bpHistoryRow(item) {
  return `
    <article class="bp-history-row">
      <div>
        <strong>${fmt(item.radiantTeam)} vs ${fmt(item.direTeam)}</strong>
        <span>${item.finishedAt} · 天辉 ${pct(item.radiantWinrate)}</span>
      </div>
      <div class="bp-history-heroes">
        ${item.radiantPicks.map((heroId) => heroAvatar(heroById(heroId), "bp-token")).join("")}
        <span>vs</span>
        ${item.direPicks.map((heroId) => heroAvatar(heroById(heroId), "bp-token")).join("")}
      </div>
    </article>`;
}

function bpHistoryKey() {
  return JSON.stringify({
    radiantTeam: state.bp.radiantTeamId,
    direTeam: state.bp.direTeamId,
    radiant: state.bp.radiantPicks,
    dire: state.bp.direPicks,
    bans: state.bp.bans,
  });
}

function maybeSaveBpHistory() {
  if (bpActionType() !== "done") return;
  if (state.bp.radiantPicks.length !== 5 || state.bp.direPicks.length !== 5) return;
  const key = bpHistoryKey();
  if (state.bp.historySavedKey === key) return;
  state.bp.historySavedKey = key;
  state.bp.history = [{
    id: Date.now(),
    finishedAt: new Date().toLocaleString("zh-CN"),
    radiantTeam: bpTeamName("radiant"),
    direTeam: bpTeamName("dire"),
    radiantTeamId: state.bp.radiantTeamId,
    direTeamId: state.bp.direTeamId,
    radiantPicks: [...state.bp.radiantPicks],
    direPicks: [...state.bp.direPicks],
    bans: [...state.bp.bans],
    radiantWinrate: state.bp.winrate?.radiant_winrate ?? null,
  }, ...state.bp.history].slice(0, 20);
  saveBpHistory();
}

function bpHeroModal() {
  const q = state.bp.heroSearch.trim().toLowerCase();
  const used = bpUsedHeroes();
  const action = bpActionType();
  const side = bpSideForTurn();
  const groups = attrGroups.map(([attr, label]) => {
    const heroes = state.data.heroes
      .filter((hero) => hero.primary_attr === attr)
      .filter((hero) => matches(hero, q));
    return `
      <section class="bp-modal-group">
        <div class="group-header">
          <h3>${label}</h3>
          <span>${heroes.length} 个</span>
        </div>
        <div class="bp-modal-heroes">
          ${heroes.map((hero) => {
            const disabled = used.has(String(hero.hero_id));
            return `
              <button class="bp-hero ${disabled ? "disabled" : ""}" data-hero-id="${hero.hero_id}" ${disabled ? "disabled" : ""} title="${hero.display_name}">
                ${heroAvatar(hero, "bp-hero-avatar")}
              </button>`;
          }).join("") || `<div class="empty">没有匹配英雄。</div>`}
        </div>
      </section>`;
  }).join("");

  return `
    <div class="bp-modal-backdrop">
      <section class="bp-modal" role="dialog" aria-modal="true">
        <header class="bp-modal-head">
          <div>
            <span class="eyebrow">${bpTurnLabel()}</span>
            <h3>${bpSideName(side)}${action === "pick" ? "选择英雄" : "禁用英雄"}</h3>
          </div>
          <button class="icon-action" id="bpCloseModal" aria-label="关闭">×</button>
        </header>
        <input id="bpHeroSearch" class="bp-modal-search" value="${attrValue(state.bp.heroSearch)}" placeholder="搜索英雄名称或别称">
        <div class="bp-modal-body">${groups}</div>
      </section>
    </div>`;
}

function wireBpControls() {
  const fields = [
    ["#bpFirstPick", "firstPickSide"],
    ["#bpOwnSide", "ownSide"],
    ["#bpRadiantTeam", "radiantTeamId"],
    ["#bpDireTeam", "direTeamId"],
  ];
  fields.forEach(([selector, key]) => {
    const el = document.querySelector(selector);
    if (!el) return;
    el.addEventListener("change", () => {
      state.bp[key] = el.value;
      resetBpDraft(false);
      renderGrid();
    });
  });
  document.querySelector("#bpStart")?.addEventListener("click", () => {
    if (!bpStartEnabled()) return;
    state.bp.started = true;
    state.bp.modalOpen = false;
    state.bp.heroSearch = "";
    renderGrid();
  });
  document.querySelector("#bpReset")?.addEventListener("click", () => resetBpDraft(true));
  document.querySelectorAll("[data-bp-turn]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (Number(button.dataset.bpTurn) !== state.bp.currentTurn) return;
      if (bpSideForTurn() !== state.bp.ownSide) return;
      state.bp.modalOpen = true;
      state.bp.heroSearch = "";
      renderGrid();
    });
  });
  document.querySelector("#bpCloseModal")?.addEventListener("click", () => {
    state.bp.modalOpen = false;
    renderGrid();
  });
  document.querySelector("#bpHeroSearch")?.addEventListener("input", (event) => {
    state.bp.heroSearch = event.target.value;
    renderGrid();
    requestAnimationFrame(() => document.querySelector("#bpHeroSearch")?.focus());
  });
  document.querySelectorAll(".bp-hero:not(.disabled)").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      applyBpAction(Number(button.dataset.heroId));
    });
  });
}

function resetBpDraft(renderNow = true) {
  state.bp.radiantPicks = [];
  state.bp.direPicks = [];
  state.bp.bans = [];
  state.bp.banRecords = [];
  state.bp.currentTurn = 0;
  state.bp.recommendation = null;
  state.bp.recommendationKey = "";
  state.bp.winrate = null;
  state.bp.winrateKey = "";
  state.bp.winrateLoading = false;
  state.bp.historySavedKey = "";
  state.bp.loading = false;
  state.bp.started = false;
  state.bp.modalOpen = false;
  state.bp.heroSearch = "";
  if (renderNow) renderGrid();
}

function applyBpAction(heroId) {
  const action = bpActionType();
  const side = bpSideForTurn();
  if (bpUsedHeroes().has(String(heroId))) return;
  if (action === "ban") {
    state.bp.bans.push(heroId);
    state.bp.banRecords.push({ heroId, side, turn: state.bp.currentTurn });
  }
  if (action === "pick") {
    const target = side === "radiant" ? state.bp.radiantPicks : state.bp.direPicks;
    if (target.length < 5) target.push(heroId);
  }
  state.bp.currentTurn += 1;
  state.bp.recommendation = null;
  state.bp.recommendationKey = "";
  state.bp.modalOpen = false;
  state.bp.heroSearch = "";
  renderGrid();
}

function applyOpponentBpAction() {
  const action = bpActionType();
  if (action === "done" || bpSideForTurn() === state.bp.ownSide) return;
  const best = state.bp.recommendation?.recommendations?.[0];
  if (best) applyBpAction(best.hero_id);
}

function pagination(page) {
  if (!page || page.pages <= 1) return "";
  const prev = Math.max(1, page.page - 1);
  const next = Math.min(page.pages, page.page + 1);
  return `
    <div class="pagination">
      <button ${page.page === 1 ? "disabled" : ""} data-page="${prev}">上一页</button>
      <span>${page.page} / ${page.pages}</span>
      <button ${page.page === page.pages ? "disabled" : ""} data-page="${next}">下一页</button>
    </div>`;
}

async function loadTeamPage(page) {
  if (!state.selectedTeam) return;
  state.teamMatchPage = page;
  state.teamDetail = await api(`/api/team-detail?team_id=${state.selectedTeam.team_id}&page=${page}&page_size=12`);
  state.data.teamPlayers = state.teamDetail.players || [];
  renderGrid();
}

function dateText(timestamp) {
  if (!timestamp) return "-";
  return new Date(timestamp * 1000).toLocaleDateString("zh-CN");
}

function durationText(seconds) {
  if (!seconds) return "-";
  const minutes = Math.floor(seconds / 60);
  const rest = String(seconds % 60).padStart(2, "0");
  return `${minutes}:${rest}`;
}

els.tabs.forEach((tab) => tab.addEventListener("click", () => setView(tab.dataset.view)));
els.search.addEventListener("input", renderGrid);
els.sort.addEventListener("change", renderGrid);
els.grid.addEventListener("click", (event) => {
  if (event.target.closest(".bp-page")) return;
  const target = event.target.closest("[data-hero-id]");
  if (!target || !els.grid.contains(target)) return;
  event.preventDefault();
  event.stopPropagation();
  showDetail("hero", target.dataset.heroId);
}, true);

boot().catch((error) => {
  els.grid.innerHTML = `<div class="empty">加载失败：${error.message}</div>`;
});
