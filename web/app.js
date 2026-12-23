"use strict";

(function () {
  const DATA = window.NBA_DATA;
  const STYLE = window.NBA_TEAM_STYLE || {};
  const SVG_NS = "http://www.w3.org/2000/svg";
  const PAGE_SIZE = 50;
  const BREAK_EVEN = 110 / 210; // win rate needed at -110
  // Team logos are loaded from the NBA's CDN, not stored in this repo. Set to null to use
  // monogram badges only (e.g. offline). Any logo that fails to load falls back to a monogram.
  const LOGO_URL = (id) => `https://cdn.nba.com/logos/nba/${id}/global/L/logo.svg`;

  if (!DATA) {
    const msg = document.createElement("p");
    msg.style.padding = "24px";
    msg.textContent = "No data found. Run `python -m nbabet.export_web` to create web/data.js, then reload.";
    document.querySelector(".viz-root").prepend(msg);
    return;
  }
  const META = DATA.teams || {};

  // ---------- data ----------
  const games = DATA.games.map((row) => {
    const g = {};
    DATA.columns.forEach((c, i) => { g[c] = row[i]; });
    g.homeWin = g.margin > 0 ? 1 : 0;
    g.base = { p: g.p_model, spread: g.my_spread, mlh: g.my_ml_home, mla: g.my_ml_away };
    g.inj = g.p_inj == null ? null : { p: g.p_inj, spread: g.my_spread_inj, mlh: g.my_ml_home_inj, mla: g.my_ml_away_inj };
    g.p_base = g.base.p;
    return g;
  });
  const teams = [...new Set(games.flatMap((g) => [g.home, g.away]))].sort();
  const PLAYERS = DATA.players || [];
  const INJ_SEASONS = DATA.seasons.filter((s) => games.some((g) => g.season === s && g.inj));
  const HAS_INJ = INJ_SEASONS.length > 0;

  const state = { season: DATA.seasons[DATA.seasons.length - 1], team: "all", games: "all",
                  model: HAS_INJ ? "inj" : "base", sortKey: "date", sortDir: -1, page: 0 };
  const params = new URLSearchParams(window.location.search);
  if (params.get("season") === "all" || DATA.seasons.includes(params.get("season"))) state.season = params.get("season");
  if (teams.includes(params.get("team"))) state.team = params.get("team");
  if (["all", "disagree", "final", "b2b"].includes(params.get("games"))) state.games = params.get("games");
  if (HAS_INJ && ["inj", "base"].includes(params.get("model"))) state.model = params.get("model");
  else if (state.season !== "all" && !INJ_SEASONS.includes(state.season)) state.model = "base"; // older season linked
  if (state.model === "inj" && state.season !== "all" && !INJ_SEASONS.includes(state.season)) state.season = INJ_SEASONS[INJ_SEASONS.length - 1];

  // The page shows one model at a time; both are kept on each game.
  function applyModel() {
    for (const g of games) {
      const m = state.model === "inj" && g.inj ? g.inj : g.base;
      g.p_model = m.p; g.my_spread = m.spread; g.my_ml_home = m.mlh; g.my_ml_away = m.mla;
      g.gap = g.mkt_spread == null ? null : g.my_spread - g.mkt_spread; // < 0: I like home more
    }
  }
  const injMode = () => state.model === "inj";
  const shownSeasons = () => (injMode() ? INJ_SEASONS : DATA.seasons);

  // ---------- helpers ----------
  const $ = (id) => document.getElementById(id);
  const mean = (xs) => xs.reduce((a, b) => a + b, 0) / xs.length;
  const fmtInt = (n) => n.toLocaleString("en-US");
  const fmtPct = (p, d = 1) => (p * 100).toFixed(d) + "%";
  const fmtLL = (x) => (x == null || isNaN(x) ? "—" : x.toFixed(4));
  const signed = (x, d = 1) => {
    const r = Number(x.toFixed(d));
    return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r).toFixed(d);
  };
  const roundHalf = (x) => Math.round(x * 2) / 2;
  const fmtSpread = (x) => {
    if (x == null) return "—";
    const r = roundHalf(x);
    return r === 0 ? "PK" : signed(r, 1);
  };
  const fmtML = (x) => (x == null ? "—" : x > 0 ? "+" + Math.round(x) : "−" + Math.abs(Math.round(x)));
  const seasonRange = () => { const ss = shownSeasons(); const last = ss[ss.length - 1]; return `${ss[0].slice(0, 4)}–${last.slice(0, 2)}${last.slice(5)}`; };

  function logLoss(gs, key) {
    if (!gs.length) return null;
    let s = 0;
    for (const g of gs) {
      const p = Math.min(Math.max(g[key], 1e-15), 1 - 1e-15);
      s += g.homeWin ? -Math.log(p) : -Math.log(1 - p);
    }
    return s / gs.length;
  }

  function spreadStats(gs) {
    const d = gs.filter((g) => g.mkt_spread != null);
    if (!d.length) return null;
    const rmse = (pred) => Math.sqrt(mean(d.map((g) => (pred(g) - g.margin) ** 2)));
    return { n: d.length, dist: mean(d.map((g) => Math.abs(g.gap))),
             mine: rmse((g) => -g.my_spread), market: rmse((g) => -g.mkt_spread) };
  }

  function picks(gs) {
    let wins = 0, losses = 0, pushes = 0;
    for (const g of gs) {
      if (g.gap == null || Math.abs(g.gap) < 0.5) continue;
      const side = g.gap < 0 ? 1 : -1;
      const res = Math.sign(g.margin + g.mkt_spread) * side;
      if (res > 0) wins++; else if (res < 0) losses++; else pushes++;
    }
    return { wins, losses, pushes, bets: wins + losses + pushes };
  }

  function record(gs, team) {
    let w = 0, l = 0;
    for (const g of gs) {
      const won = (g.home === team && g.margin > 0) || (g.away === team && g.margin < 0);
      if (won) w++; else l++;
    }
    return { w, l };
  }

  function el(tag, attrs = {}, text) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    return e;
  }
  function svgEl(tag, attrs = {}, text) {
    const e = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    return e;
  }

  function niceTicks(lo, hi, target = 5) {
    const raw = (hi - lo) / target;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    const start = Math.floor(lo / step) * step;
    const end = Math.ceil(hi / step) * step;
    const ticks = [];
    for (let v = start; v <= end + step / 2; v += step) ticks.push(+v.toFixed(10));
    return { ticks, lo: start, hi: end, step };
  }

  // ---------- color math (for picking readable team accents) ----------
  function rgb(hex) {
    const h = hex.replace("#", "");
    return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  }
  function luminance(hex) {
    const [r, g, b] = rgb(hex).map((v) => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function contrast(a, b) {
    const [l1, l2] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (l1 + 0.05) / (l2 + 0.05);
  }
  function shade(hex, f) { // f < 0 darkens toward black
    return "#" + rgb(hex).map((v) => Math.round(f < 0 ? v * (1 + f) : v + (255 - v) * f)
      .toString(16).padStart(2, "0")).join("");
  }
  const rgba = (hex, a) => `rgba(${rgb(hex).join(",")},${a})`;
  const inkOn = (hex) => (contrast(hex, "#ffffff") >= 4.5 ? "#ffffff" : "#111111");

  // ---------- logos ----------
  function monogram(abbr) {
    const s = STYLE[abbr];
    const m = el("span", { class: "mono" }, abbr);
    if (s) { m.style.background = s.primary; m.style.color = inkOn(s.primary); }
    return m;
  }
  function logo(abbr) {
    const meta = META[abbr];
    if (!LOGO_URL || !meta) return monogram(abbr);
    const img = el("img", { src: LOGO_URL(meta.id), alt: "", loading: "lazy", decoding: "async" });
    img.addEventListener("error", () => img.replaceWith(monogram(abbr)), { once: true });
    return img;
  }
  const teamName = (abbr) => (META[abbr] ? META[abbr].name : abbr);

  // ---------- tooltip ----------
  const tip = $("tooltip");
  function showTip(title, rows, x, y) {
    tip.replaceChildren(el("div", { class: "tt-title" }, title));
    for (const r of rows) {
      const row = el("div", { class: "tt-row" });
      const key = el("i", { class: "tt-key " + (r.series || "") });
      if (!r.series) key.style.visibility = "hidden";
      row.append(key, el("strong", {}, r.value), el("span", {}, r.label));
      tip.append(row);
    }
    tip.hidden = false;
    const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
    const left = x + pad + w > window.innerWidth ? x - pad - w : x + pad;
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = Math.max(8, Math.min(y + pad, window.innerHeight - h - 8)) + "px";
  }
  const hideTip = () => { tip.hidden = true; };

  // ---------- theme ----------
  const root = $("root");
  const darkOS = window.matchMedia("(prefers-color-scheme: dark)");
  const isDark = () => {
    const forced = document.documentElement.getAttribute("data-theme");
    return forced ? forced === "dark" : darkOS.matches;
  };

  function applyTeamTheme() {
    const props = ["--hero-1", "--hero-2", "--hero-ink", "--hero-stripe", "--accent", "--accent-ink", "--accent-wash"];
    props.forEach((p) => root.style.removeProperty(p));
    const s = state.team !== "all" && STYLE[state.team];
    if (!s) return; // league look comes from the stylesheet
    root.style.setProperty("--hero-1", s.primary);
    root.style.setProperty("--hero-2", shade(s.primary, -0.45));
    root.style.setProperty("--hero-ink", inkOn(s.primary));
    root.style.setProperty("--hero-stripe", s.secondary);
    // Accent = first team color that stays readable (3:1) on the current surface.
    const surface = isDark() ? "#15171b" : "#ffffff";
    const accent = [s.primary, s.secondary].find((c) => contrast(c, surface) >= 3);
    if (accent) {
      root.style.setProperty("--accent", accent);
      root.style.setProperty("--accent-ink", inkOn(accent));
      root.style.setProperty("--accent-wash", rgba(accent, isDark() ? 0.16 : 0.09));
    }
  }

  const toggle = $("theme-toggle");
  const syncToggle = () => { toggle.textContent = isDark() ? "Light mode" : "Dark mode"; };
  toggle.addEventListener("click", () => {
    document.documentElement.setAttribute("data-theme", isDark() ? "light" : "dark");
    syncToggle();
    applyTeamTheme();
  });
  darkOS.addEventListener("change", () => { syncToggle(); applyTeamTheme(); });

  // ---------- controls ----------
  function syncUrl() {
    const q = new URLSearchParams({ model: state.model, season: state.season, team: state.team, games: state.games });
    try { history.replaceState(null, "", "?" + q.toString()); } catch (e) { /* some file:// setups refuse */ }
  }
  function setState(patch) {
    Object.assign(state, patch, { page: 0 });
    syncUrl();
    render();
  }

  const seasonSel = $("f-season");
  function fillSeasons() {
    seasonSel.replaceChildren(...[["all", "All seasons"], ...shownSeasons().slice().reverse().map((s) => [s, s])].map(([v, l]) => {
      const o = el("option", { value: v }, l);
      if (v === state.season) o.selected = true;
      return o;
    }));
  }
  seasonSel.addEventListener("change", (e) => setState({ season: e.target.value }));

  const modelSeg = $("f-model");
  if (!HAS_INJ) $("model-control").hidden = true;
  modelSeg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    const model = b.dataset.value;
    const season = model === "inj" && state.season !== "all" && !INJ_SEASONS.includes(state.season)
      ? INJ_SEASONS[INJ_SEASONS.length - 1] : state.season;
    setState({ model, season });
  }));

  const seg = $("f-games");
  seg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => setState({ games: b.dataset.value })));

  const picker = document.querySelector(".team-picker");
  const teamButtons = {};
  for (const conf of ["East", "West"]) {
    const row = $(conf === "East" ? "conf-east" : "conf-west");
    const list = teams.filter((t) => (STYLE[t] ? STYLE[t].conf : "East") === conf);
    for (const t of list) {
      const b = el("button", { type: "button", class: "team-btn", title: teamName(t), "aria-label": teamName(t) });
      b.append(logo(t));
      b.addEventListener("click", () => setState({ team: state.team === t ? "all" : t }));
      row.append(b);
      teamButtons[t] = b;
    }
  }
  $("all-teams").addEventListener("click", () => setState({ team: "all" }));

  function syncControls() {
    fillSeasons();
    seasonSel.value = state.season;
    modelSeg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === state.model)));
    seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === state.games)));
    for (const [t, b] of Object.entries(teamButtons)) b.setAttribute("aria-pressed", String(t === state.team));
    $("all-teams").setAttribute("aria-pressed", String(state.team === "all"));
    picker.classList.toggle("has-team", state.team !== "all");
  }

  const gameFilters = {
    all: () => true,
    disagree: (g) => g.gap != null && Math.abs(g.gap) >= 3,
    final: (g) => g.days_left <= 2,
    b2b: (g) => g.home_rest === 1 || g.away_rest === 1,
  };
  const gameFilterLabel = { disagree: "games where we disagree by 3+ points", final: "the final 3 days of each season",
                            b2b: "games with a team on a back-to-back" };

  function sliceAllSeasons() {
    const f = gameFilters[state.games];
    return games.filter((g) => (!injMode() || g.inj) && (state.team === "all" || g.home === state.team || g.away === state.team) && f(g));
  }
  function currentSlice() {
    const all = sliceAllSeasons();
    return state.season === "all" ? all : all.filter((g) => g.season === state.season);
  }

  // ---------- hero ----------
  function renderHero(slice) {
    const seasonText = state.season === "all" ? `${shownSeasons().length} seasons, ${seasonRange()}` : state.season;
    const logoBox = $("hero-logo");
    logoBox.replaceChildren();
    if (state.team === "all") {
      $("hero-eyebrow").textContent = `NBA lines backtest · ${seasonText}`;
      $("hero-title").textContent = "Model vs. Market";
      $("hero-sub").textContent = (injMode()
        ? "Home-win probabilities from Elo, rest days and the NBA's official injury report, "
        : "Home-win probabilities from an Elo + logistic regression model, ") +
        "refit each season on earlier seasons only, turned into point spreads and moneylines and set next to the real lines.";
    } else {
      logoBox.append(logo(state.team));
      const teamGames = games.filter((g) => (!injMode() || g.inj) && (g.home === state.team || g.away === state.team) &&
                                            (state.season === "all" || g.season === state.season));
      const r = record(teamGames, state.team);
      $("hero-eyebrow").textContent = `${seasonText} · ${r.w}–${r.l}`;
      $("hero-title").textContent = teamName(state.team);
      const nick = META[state.team] ? META[state.team].nickname : state.team;
      $("hero-sub").textContent = `My line vs. the market on ${nick} games: where the model agrees with the books, and where it misses.`;
    }
    const ss = spreadStats(slice);
    $("hero-number").textContent = ss ? ss.dist.toFixed(1) + " pts" : "—";
    $("hero-label").textContent = state.team === "all"
      ? "average distance from the market spread"
      : `average distance from the market spread on ${META[state.team] ? META[state.team].nickname : state.team} games`;
  }

  // ---------- tiles ----------
  function tile(label, value, note) {
    const t = el("div", { class: "tile" });
    t.append(el("div", { class: "tile-label" }, label), el("div", { class: "tile-value" }, value),
             el("div", { class: "tile-note" }, note));
    return t;
  }
  function renderTiles(slice) {
    const llMe = logLoss(slice, "p_model"), llMkt = logLoss(slice, "p_market");
    const pk = picks(slice);
    const decided = pk.wins + pk.losses;
    const extra = [];
    if (injMode()) {
      const llBase = logLoss(slice, "p_base");
      extra.push(tile("Injury report gain", llMe == null ? "—" : signed(llBase - llMe, 4),
                      "Log loss saved vs. my model without it"));
    }
    $("tiles").replaceChildren(
      tile("Games", fmtInt(slice.length), state.season === "all" ? (injMode() ? "2020-21 on (injury reports)" : "All test seasons") : state.season),
      tile("My log loss", fmtLL(llMe), "Lower is better"),
      tile("Market log loss", fmtLL(llMkt), "No-vig moneyline, or from the spread"),
      tile("Gap to market", llMe == null ? "—" : signed(llMe - llMkt, 4), "Positive means the market did better"),
      tile("My side vs. the spread", decided ? fmtPct(pk.wins / decided) : "—",
           decided ? `${fmtInt(pk.bets)} picks; ${fmtPct(BREAK_EVEN)} breaks even at −110` : "No disagreements"),
      ...extra,
    );
  }

  // ---------- chart: log loss by season ----------
  function renderSeasonChart(all) {
    const host = $("season-chart");
    const W = 640, H = 290, m = { l: 52, r: 112, t: 14, b: 34 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const rows = shownSeasons().map((s) => {
      const gs = all.filter((g) => g.season === s);
      return { season: s, n: gs.length, me: logLoss(gs, "p_model"), mkt: logLoss(gs, "p_market"),
               base: injMode() ? logLoss(gs, "p_base") : null };
    });
    $("legend-base").hidden = !injMode();
    const vals = rows.flatMap((r) => [r.me, r.mkt, r.base]).filter((v) => v != null);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });
    host.replaceChildren(svg);
    renderSeasonTable(rows);
    if (!vals.length) {
      svg.append(svgEl("text", { x: W / 2, y: H / 2, "text-anchor": "middle", class: "tick" }, "No games match these filters"));
      host.setAttribute("aria-label", "No games match these filters");
      return;
    }
    const pad = Math.max((Math.max(...vals) - Math.min(...vals)) * 0.1, 0.005);
    const yt = niceTicks(Math.max(0, Math.min(...vals) - pad), Math.max(...vals) + pad, 5); // log loss is never negative
    const x = (i) => m.l + (i * pw) / (rows.length - 1);
    const y = (v) => m.t + ph - ((v - yt.lo) / (yt.hi - yt.lo)) * ph;
    const step = pw / (rows.length - 1);

    const sel = rows.findIndex((r) => r.season === state.season);
    if (sel >= 0) svg.append(svgEl("rect", { class: "selected-band", x: x(sel) - step / 2, y: m.t, width: step, height: ph, rx: 4 }));

    const grid = svgEl("g", { class: "grid" });
    for (const t of yt.ticks) {
      grid.append(svgEl("line", { x1: m.l, x2: m.l + pw, y1: y(t), y2: y(t) }));
      svg.append(svgEl("text", { class: "tick", x: m.l - 8, y: y(t) + 4, "text-anchor": "end" }, t.toFixed(yt.step < 0.01 ? 3 : 2)));
    }
    svg.prepend(grid);
    svg.append(svgEl("line", { class: "axis-line", x1: m.l, x2: m.l + pw, y1: m.t + ph, y2: m.t + ph }));
    rows.forEach((r, i) => svg.append(svgEl("text", { class: "tick", x: x(i), y: m.t + ph + 18, "text-anchor": "middle" }, r.season.slice(2))));

    const series = [{ key: "me", cls: "s1", name: "My model" }, { key: "mkt", cls: "s2", name: "Market" }];
    if (injMode()) {  // reference: drawn first so the two series sit on top; no dots
      let d = "", pen = false;
      rows.forEach((r, i) => {
        if (r.base == null) { pen = false; return; }
        d += (pen ? "L" : "M") + x(i).toFixed(1) + "," + y(r.base).toFixed(1);
        pen = true;
      });
      svg.append(svgEl("path", { class: "series-line s0-stroke", d }));
    }
    const dots = {};
    for (const s of series) {
      let d = "", pen = false;
      rows.forEach((r, i) => {
        if (r[s.key] == null) { pen = false; return; }
        d += (pen ? "L" : "M") + x(i).toFixed(1) + "," + y(r[s.key]).toFixed(1);
        pen = true;
      });
      svg.append(svgEl("path", { class: `series-line ${s.cls}-stroke`, d }));
      dots[s.key] = rows.map((r, i) => {
        if (r[s.key] == null) return null;
        const c = svgEl("circle", { class: `dot ${s.cls}-fill`, cx: x(i), cy: y(r[s.key]), r: 4 });
        svg.append(c);
        return c;
      });
    }

    // Direct end labels only when they sit well apart; otherwise the legend carries identity.
    const lastIdx = (k) => rows.map((r) => r[k] != null).lastIndexOf(true);
    const ends = series.map((s) => ({ s, i: lastIdx(s.key) })).filter((e) => e.i >= 0);
    const ys = ends.map((e) => y(rows[e.i][e.s.key]));
    if (ends.length === 2 && Math.abs(ys[0] - ys[1]) >= 16) {
      ends.forEach((e, j) => {
        const t = svgEl("text", { class: "end-label", x: x(e.i) + 10, y: ys[j] + 4 });
        t.append(svgEl("tspan", { class: "muted" }, e.s.name + " "), svgEl("tspan", {}, fmtLL(rows[e.i][e.s.key])));
        svg.append(t);
      });
    }

    const cross = svgEl("line", { class: "crosshair", y1: m.t, y2: m.t + ph, visibility: "hidden" });
    svg.append(cross);
    const hit = svgEl("rect", { class: "hit", x: m.l - step / 2, y: m.t, width: pw + step, height: ph });
    svg.append(hit);

    let active = -1;
    function focusIndex(i, cx, cy) {
      active = i;
      const r = rows[i];
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      for (const s of series) dots[s.key].forEach((c, j) => c && c.classList.toggle("dot-hover", j === i));
      const lines = r.n
        ? [{ series: "s1", value: fmtLL(r.me), label: "My model" },
           { series: "s2", value: fmtLL(r.mkt), label: "Market" },
           ...(injMode() ? [{ value: fmtLL(r.base), label: "Without injury report" }] : []),
           { value: signed(r.me - r.mkt, 4), label: "Gap" },
           { value: fmtInt(r.n), label: "Games" }]
        : [{ value: "—", label: "No games" }];
      showTip(r.season, lines, cx, cy);
    }
    function clear() {
      active = -1;
      cross.setAttribute("visibility", "hidden");
      for (const s of series) dots[s.key].forEach((c) => c && c.classList.remove("dot-hover"));
      hideTip();
    }
    hit.addEventListener("pointermove", (e) => {
      const box = svg.getBoundingClientRect();
      const sx = ((e.clientX - box.left) / box.width) * W;
      focusIndex(Math.max(0, Math.min(rows.length - 1, Math.round((sx - m.l) / step))), e.clientX, e.clientY);
    });
    hit.addEventListener("pointerleave", clear);
    const at = (i) => { const box = svg.getBoundingClientRect(); return [box.left + (x(i) / W) * box.width, box.top + 20]; };
    host.onfocus = () => { const i = sel >= 0 ? sel : rows.length - 1; focusIndex(i, ...at(i)); };
    host.onblur = clear;
    host.onkeydown = (e) => {
      if (e.key === "Escape") return clear();
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      const i = Math.max(0, Math.min(rows.length - 1, (active < 0 ? rows.length - 1 : active) + (e.key === "ArrowRight" ? 1 : -1)));
      focusIndex(i, ...at(i));
    };
    host.setAttribute("aria-label", `Log loss by season, my model vs. the market. Over these games: my model ${fmtLL(logLoss(all, "p_model"))}, market ${fmtLL(logLoss(all, "p_market"))}. Use left and right arrow keys to read each season.`);
  }

  function tableHead(t, cols) {
    const head = el("tr");
    for (const [h, num] of cols) head.append(el("th", num ? { class: "num" } : {}, h));
    t.append(el("thead"));
    t.tHead.append(head);
  }

  function renderSeasonTable(rows) {
    const t = $("season-table");
    t.replaceChildren();
    tableHead(t, [["Season"], ["Games", 1], ["My log loss", 1], ...(injMode() ? [["Without injury report", 1]] : []),
                  ["Market", 1], ["Gap", 1]]);
    const body = el("tbody");
    for (const r of rows) {
      const tr = el("tr");
      tr.append(el("td", {}, r.season), el("td", { class: "num" }, fmtInt(r.n)), el("td", { class: "num" }, fmtLL(r.me)));
      if (injMode()) tr.append(el("td", { class: "num" }, fmtLL(r.base)));
      tr.append(el("td", { class: "num" }, fmtLL(r.mkt)), el("td", { class: "num" }, r.n ? signed(r.me - r.mkt, 4) : "—"));
      body.append(tr);
    }
    t.append(body);
  }

  // ---------- chart: calibration ----------
  function buckets(slice, key) {
    const out = [];
    for (let b = 0; b < 10; b++) {
      const lo = b / 10, hi = (b + 1) / 10;
      const gs = slice.filter((g) => g[key] >= lo && (g[key] < hi || (b === 9 && g[key] <= 1)));
      out.push({ lo, hi, n: gs.length, pred: gs.length ? mean(gs.map((g) => g[key])) : null,
                 actual: gs.length ? mean(gs.map((g) => g.homeWin)) : null });
    }
    return out;
  }

  function renderCalibration(slice) {
    const host = $("calib-chart");
    const W = 640, H = 340, m = { l: 52, r: 20, t: 26, b: 44 };
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const x = (v) => m.l + v * pw, y = (v) => m.t + ph - v * ph;
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": "Calibration: predicted vs. actual home-win rate" });
    host.replaceChildren(svg);
    const series = [
      { cls: "s1", name: "My model", b: buckets(slice, "p_model") },
      { cls: "s2", name: "Market", b: buckets(slice, "p_market") },
    ];
    renderCalibTable(series);

    const grid = svgEl("g", { class: "grid" });
    for (let v = 0; v <= 1.0001; v += 0.2) {
      grid.append(svgEl("line", { x1: m.l, x2: m.l + pw, y1: y(v), y2: y(v) }));
      svg.append(svgEl("text", { class: "tick", x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, Math.round(v * 100) + "%"));
      svg.append(svgEl("text", { class: "tick", x: x(v), y: m.t + ph + 18, "text-anchor": "middle" }, Math.round(v * 100) + "%"));
    }
    svg.append(grid);
    svg.append(svgEl("line", { class: "axis-line", x1: m.l, x2: m.l + pw, y1: m.t + ph, y2: m.t + ph }));
    svg.append(svgEl("text", { class: "axis-title", x: m.l + pw / 2, y: H - 4, "text-anchor": "middle" }, "Predicted home-win chance"));
    svg.append(svgEl("text", { class: "axis-title", x: 12, y: m.t + ph / 2, "text-anchor": "middle",
                               transform: `rotate(-90 12 ${m.t + ph / 2})` }, "Home team won"));
    svg.append(svgEl("line", { class: "ref-line", x1: x(0), y1: y(0), x2: x(1), y2: y(1) }));
    svg.append(svgEl("text", { class: "ref-label", x: x(1), y: y(1) - 10, "text-anchor": "end" }, "Perfect calibration"));

    const MIN_N = 20;
    if (!series.some((s) => s.b.some((k) => k.n >= MIN_N))) {
      svg.append(svgEl("text", { class: "tick", x: x(0.04), y: y(0.9), "text-anchor": "start" }, "Not enough games for buckets of 20+"));
      return;
    }
    for (const s of series) {
      const pts = s.b.filter((k) => k.n >= MIN_N);
      const d = pts.map((k, i) => (i ? "L" : "M") + x(k.pred).toFixed(1) + "," + y(k.actual).toFixed(1)).join("");
      svg.append(svgEl("path", { class: `series-line ${s.cls}-stroke`, d }));
    }
    for (const s of series) {
      for (const k of s.b.filter((k) => k.n >= MIN_N)) {
        const dot = svgEl("circle", { class: `dot ${s.cls}-fill`, cx: x(k.pred), cy: y(k.actual), r: 4 });
        const hit = svgEl("circle", { class: "hit-dot", cx: x(k.pred), cy: y(k.actual), r: 12, tabindex: 0,
                                      "aria-label": `${s.name}, ${Math.round(k.lo * 100)} to ${Math.round(k.hi * 100)} percent bucket: predicted ${fmtPct(k.pred)}, home team won ${fmtPct(k.actual)} of ${k.n} games` });
        svg.append(dot);
        const show = (cx, cy) => {
          dot.classList.add("dot-hover");
          showTip(`${s.name} · ${Math.round(k.lo * 100)}–${Math.round(k.hi * 100)}% bucket`, [
            { series: s.cls, value: fmtPct(k.actual), label: "home team won" },
            { value: fmtPct(k.pred), label: "predicted" },
            { value: fmtInt(k.n), label: "games" },
          ], cx, cy);
        };
        const hide = () => { dot.classList.remove("dot-hover"); hideTip(); };
        hit.addEventListener("pointermove", (e) => show(e.clientX, e.clientY));
        hit.addEventListener("pointerleave", hide);
        hit.addEventListener("focus", () => { const b = hit.getBoundingClientRect(); show(b.right, b.top); });
        hit.addEventListener("blur", hide);
        svg.append(hit);
      }
    }
  }

  function renderCalibTable(series) {
    const t = $("calib-table");
    t.replaceChildren();
    tableHead(t, [["Bucket"], ["My model: games", 1], ["predicted", 1], ["won", 1], ["Market: games", 1], ["predicted", 1], ["won", 1]]);
    const body = el("tbody");
    for (let b = 0; b < 10; b++) {
      const tr = el("tr");
      tr.append(el("td", {}, `${b * 10}–${(b + 1) * 10}%`));
      for (const s of series) {
        const k = s.b[b];
        tr.append(el("td", { class: "num" }, fmtInt(k.n)), el("td", { class: "num" }, k.n ? fmtPct(k.pred) : "—"),
                  el("td", { class: "num" }, k.n ? fmtPct(k.actual) : "—"));
      }
      body.append(tr);
    }
    t.append(body);
  }

  // ---------- where it misses ----------
  function renderMisses(slice) {
    const groups = [
      ["Final 3 days of the season", (g) => g.days_left <= 2],
      ["Days 4–7 from the end", (g) => g.days_left > 2 && g.days_left <= 6],
      ["Rest of the season", (g) => g.days_left > 6],
      ["Home team on a back-to-back", (g) => g.home_rest === 1],
      ["Away team on a back-to-back", (g) => g.away_rest === 1],
      ["Market favorite by 10.5+", (g) => g.mkt_spread != null && Math.abs(g.mkt_spread) >= 10.5],
      ["All selected games", () => true],
    ];
    if (slice.some((g) => g.home_missing != null)) {   // injury reports exist from 2020-21 on
      groups.splice(groups.length - 1, 0, ["A team missing 10+ Game Score (injury report)",
                                           (g) => g.home_missing >= 10 || g.away_missing >= 10]);
    }
    const t = $("miss-table");
    t.replaceChildren();
    tableHead(t, [["Situation"], ["Games", 1], ["Avg distance from market", 1], ["My error", 1], ["Market error", 1], ["Gap", 1]]);
    const body = el("tbody");
    for (const [name, f] of groups) {
      const ss = spreadStats(slice.filter(f));
      const tr = el("tr");
      tr.append(el("td", {}, name), el("td", { class: "num" }, ss ? fmtInt(ss.n) : "0"),
                el("td", { class: "num" }, ss ? ss.dist.toFixed(1) + " pts" : "—"),
                el("td", { class: "num" }, ss ? ss.mine.toFixed(2) : "—"),
                el("td", { class: "num" }, ss ? ss.market.toFixed(2) : "—"),
                el("td", { class: "num" }, ss ? signed(ss.mine - ss.market, 2) : "—"));
      body.append(tr);
    }
    t.append(body);
  }

  // ---------- games table ----------
  const sorters = {
    date: (a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.home < b.home ? -1 : 1),
    p: (a, b) => a.p_model - b.p_model,
    gap: (a, b) => Math.abs(a.gap ?? 0) - Math.abs(b.gap ?? 0),
    margin: (a, b) => a.margin - b.margin,
    missing: (a, b) => ((a.home_missing ?? 0) + (a.away_missing ?? 0)) - ((b.home_missing ?? 0) + (b.away_missing ?? 0)),
  };

  const STATUS = { O: "Out", D: "Doubtful", Q: "Questionable", P: "Probable", A: "Available" };
  const shortName = (name) => { const w = name.split(" "); return w.length > 1 ? w.slice(1).join(" ") : name; };
  function missingCell(g) {
    const td = el("td", { class: "missing" });
    if (!g.out) { td.textContent = g.home_missing == null ? "—" : "No key absences"; return td; }
    [[g.away, g.out[1]], [g.home, g.out[0]]].forEach(([abbr, list]) => {
      if (!list.length) return;
      const line = el("span", { class: "side" });
      line.append(el("span", { class: "abbr" }, abbr));
      const shown = list.slice(0, 2);
      shown.forEach(([idx, st, value], i) => {
        const name = PLAYERS[idx] || "?";
        const who = el("span", { class: "who", title: `${name}: ${STATUS[st] || st}; ${value.toFixed(1)} Game Score per game over the team's last 20` },
                       shortName(name));
        if (st !== "O") who.append(el("span", { class: "st" }, st));   // Out is the default: unmarked
        line.append(who);
        if (i < shown.length - 1) line.append(document.createTextNode(", "));
      });
      if (list.length > shown.length) {
        line.append(el("span", { class: "more", title: list.slice(2).map(([idx, st]) => `${PLAYERS[idx]} (${STATUS[st]})`).join(", ") },
                       ` +${list.length - shown.length}`));
      }
      td.append(line);
    });
    return td;
  }

  function matchupCell(g) {
    const box = el("span", { class: "matchup" });
    const side = (abbr) => {
      const s = el("span", { class: "mini-logo" });
      s.append(logo(abbr));
      const name = el("span", abbr === state.team ? { class: "team-sel" } : {}, abbr);
      return [s, name];
    };
    box.append(...side(g.away), el("span", { class: "at" }, "@"), ...side(g.home));
    return box;
  }

  function resultCell(g) {
    const td = el("td");
    if (state.team !== "all") {
      const won = (g.home === state.team && g.margin > 0) || (g.away === state.team && g.margin < 0);
      td.append(el("span", { class: "wl " + (won ? "win" : "loss") }, won ? "W" : "L"),
                document.createTextNode(`by ${Math.abs(g.margin)}`));
    } else {
      td.textContent = g.margin > 0 ? `${g.home} won by ${g.margin}` : `${g.home} lost by ${-g.margin}`;
    }
    return td;
  }

  function renderGames(slice) {
    const rows = slice.slice().sort((a, b) => state.sortDir * sorters[state.sortKey](a, b));
    const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    state.page = Math.min(state.page, pages - 1);
    const view = rows.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);

    const t = $("games-table");
    t.replaceChildren();
    // The odds data has no moneylines after January 2023: drop that column when it would be all dashes.
    const showMktML = rows.some((g) => g.mkt_ml_home != null);
    const cols = [
      ["Date", "date"], ["Matchup"], ["My home win %", "p", 1], ["My spread", null, 1], ["Market spread", null, 1],
      ["Difference", "gap", 1], ["My moneyline", null, 1], ...(showMktML ? [["Market moneyline", null, 1]] : []),
      ["Result", "margin"], ["Closer"], ["Key players out", "missing"], ["Notes"],
    ];
    const head = el("tr");
    for (const [label, key, num] of cols) {
      const th = el("th", num ? { class: "num" } : {});
      if (key) {
        const active = state.sortKey === key;
        const btn = el("button", { class: "sort-button", type: "button", "aria-sort-active": String(active) },
                       label + (active ? (state.sortDir < 0 ? " ↓" : " ↑") : ""));
        btn.addEventListener("click", () => {
          if (state.sortKey === key) state.sortDir *= -1; else { state.sortKey = key; state.sortDir = -1; }
          state.page = 0;
          renderGames(currentSlice());
        });
        th.setAttribute("aria-sort", active ? (state.sortDir < 0 ? "descending" : "ascending") : "none");
        th.append(btn);
      } else {
        th.textContent = label;
      }
      head.append(th);
    }
    t.append(el("thead"));
    t.tHead.append(head);

    const body = el("tbody");
    for (const g of view) {
      const tr = el("tr", g.gap != null && Math.abs(g.gap) >= 3 ? { class: "flag" } : {});
      const errMe = Math.abs(-g.my_spread - g.margin);
      const errMkt = g.mkt_spread == null ? null : Math.abs(-g.mkt_spread - g.margin);
      const closer = el("td");
      if (errMkt == null) closer.textContent = "—";
      else {
        const who = errMe < errMkt ? "me" : errMkt < errMe ? "mkt" : "tie";
        const c = el("span", { class: "closer" + (who === "me" ? " closer-me" : "") });
        if (who !== "tie") c.append(el("i", { class: who === "me" ? "s1" : "s2" }));
        c.append(document.createTextNode(who === "me" ? "Me" : who === "mkt" ? "Market" : "Tie"));
        closer.append(c);
      }
      const notes = el("td", { class: "notes" });
      if (g.days_left <= 2) notes.append(el("span", { class: "pill" }, "Final 3 days"));
      if (g.home_rest === 1) notes.append(el("span", { class: "pill" }, "Home B2B"));
      if (g.away_rest === 1) notes.append(el("span", { class: "pill" }, "Away B2B"));
      const matchTd = el("td");
      matchTd.append(matchupCell(g));
      tr.append(
        el("td", {}, g.date),
        matchTd,
        el("td", { class: "num" }, fmtPct(g.p_model)),
        el("td", { class: "num" }, fmtSpread(g.my_spread)),
        el("td", { class: "num" }, fmtSpread(g.mkt_spread)),
        el("td", { class: "num" }, g.gap == null ? "—" : signed(g.gap, 1)),
        el("td", { class: "num" }, `${fmtML(g.my_ml_home)} / ${fmtML(g.my_ml_away)}`),
        ...(showMktML ? [el("td", { class: "num" }, g.mkt_ml_home == null ? "—" : `${fmtML(g.mkt_ml_home)} / ${fmtML(g.mkt_ml_away)}`)] : []),
        resultCell(g),
        closer,
        missingCell(g),
        notes,
      );
      body.append(tr);
    }
    if (!view.length) {
      const tr = el("tr");
      tr.append(el("td", { colspan: cols.length }, "No games match these filters."));
      body.append(tr);
    }
    t.append(body);

    for (const id of ["pager-top", "pager-bottom"]) {
      const p = $(id);
      const prev = el("button", { class: "ghost-button", type: "button" }, "Previous");
      const next = el("button", { class: "ghost-button", type: "button" }, "Next");
      prev.disabled = state.page === 0;
      next.disabled = state.page >= pages - 1;
      prev.addEventListener("click", () => { state.page--; renderGames(currentSlice()); });
      next.addEventListener("click", () => { state.page++; renderGames(currentSlice()); });
      const from = rows.length ? state.page * PAGE_SIZE + 1 : 0;
      const to = Math.min(rows.length, (state.page + 1) * PAGE_SIZE);
      p.replaceChildren(el("span", {}, `${fmtInt(from)}–${fmtInt(to)} of ${fmtInt(rows.length)}`), prev, next);
    }
  }

  // ---------- page ----------
  function render() {
    applyModel();
    const all = sliceAllSeasons();
    const slice = state.season === "all" ? all : all.filter((g) => g.season === state.season);
    syncControls();
    applyTeamTheme();
    const scope = [state.team !== "all" ? `${teamName(state.team)} games` : null,
                   state.games !== "all" ? gameFilterLabel[state.games] : null].filter(Boolean);
    $("filter-note").textContent = scope.length ? `Showing ${scope.join(", ")}.` : "";
    document.title = state.team === "all" ? "Model vs. Market: NBA lines backtest" : `${teamName(state.team)}: model vs. market`;
    renderHero(slice);
    renderTiles(slice);
    renderSeasonChart(all);
    // One team-season is ~82 games: too few for 10 buckets of 20+, so widen to every season.
    const calibAll = state.season !== "all" && slice.length < 400;
    $("calib-sub").textContent = "Predicted home-win chance vs. how often the home team won, in 10-point buckets with 20+ games" +
      (calibAll ? ". Uses every season: one season is too few games." : ".");
    renderCalibration(calibAll ? all : slice);
    renderMisses(slice);
    renderGames(slice);
  }

  $("footer").append(
    el("p", {}, `Data generated ${DATA.generated}. ${fmtInt(games.length)} games, ${DATA.seasons[0]} to ${DATA.seasons[DATA.seasons.length - 1]}. Model: ${DATA.model}.` +
                (HAS_INJ ? ` With injury report: ${DATA.injury_model}. "Key players out" lists players the report had as out, doubtful or questionable whose expected loss (how often that status sits × the player's Game Score per game over his team's last 20 games) is at least 1.` : "")),
    el("p", {}, "Results from stats.nba.com via nba_api. Lines from the Kaggle \"NBA Betting Data\" set; it has moneylines only through January 2023, so later market probabilities come from the spread. Historical research, not betting advice."),
    el("p", {}, "Independent project, not affiliated with or endorsed by the NBA or its teams. Team names and logos are trademarks of their owners; logos load from the NBA's public CDN and are not stored in this repository."),
  );

  syncToggle();
  render();
})();
