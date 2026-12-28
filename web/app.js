const $ = s => document.querySelector(s), css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const TZ = "Europe/Paris";
const fmt = (d, o) => new Intl.DateTimeFormat("en-GB", {timeZone: TZ, ...o}).format(new Date(d));
const clock = d => fmt(d, {hour: "2-digit", minute: "2-digit"}), dayClock = d => fmt(d, {weekday: "short", hour: "2-digit", minute: "2-digit"});
const shortDay = d => fmt(d, {day: "numeric", month: "short"});
const utc = s => /Z|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z";       // warehouse times are UTC
const n0 = v => Math.round(v).toLocaleString("en-GB"), pct = v => Math.round(v * 100) + "%";
async function get(url) {
  const r = await fetch(url), j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "The server did not answer.");
  return j;
}
function add(parent, tag, text, cls) {
  const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; parent.append(e); return e;
}

/* ---- Map ---- */
const map = L.map("leaflet", {preferCanvas: true, minZoom: 10}).setView([48.858, 2.347], 12);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 19, attribution: "© OpenStreetMap contributors"}).addTo(map);
let now = null, marks = new Map(), current = null, seq = 0;
const LEVELS = [["No bike", "none"], ["1 to 2", "--b1"], ["3 to 7", "--b2"], ["8 to 15", "--b3"], ["16 or more", "--b4"]];
const level = b => b < 0.5 ? 0 : b < 2.5 ? 1 : b < 7.5 ? 2 : b < 15.5 ? 3 : 4;
function look(b) {
  if (b == null) return {radius: 3, color: css("--muted"), weight: 1, fillColor: css("--muted"), fillOpacity: .35};
  const l = level(b);
  return l ? {radius: 4 + l, color: "#fff", weight: 1, fillColor: css(LEVELS[l][1]), fillOpacity: .95}
           : {radius: 5, color: css("--bad"), weight: 2.5, fillColor: "#fff", fillOpacity: 1};
}
function legend() {
  const g = $("#legend"); add(g, "b", "Bikes at the station");
  for (const [name, c] of [...LEVELS, ["Closed or silent", "--muted"]]) {
    const s = add(g, "span"), i = add(s, "i");
    if (c === "none") i.style.cssText = `background:#fff;border:2.5px solid ${css("--bad")}`; else i.style.background = css(c);
    s.append(name);
  }
}
async function loadNow() {
  now = await get("api/stations");
  for (const s of now.stations) {
    const m = L.circleMarker([s.lat, s.lon], look(s.bikes)).addTo(map);
    m.on("click", () => openStation(s.code)); m.bindTooltip("", {direction: "top"});
    m.on("tooltipopen", () => m.setTooltipContent(tipFor(s))); marks.set(s.code, {m, s, f: null});
    const o = document.createElement("option"); o.value = s.name; $("#names").append(o);
  }
  status();
}
function tipFor(s) {
  const d = document.createElement("div"), f = marks.get(s.code).f; add(d, "b", s.name); add(d, "br");
  d.append(+$("#when").value < 3 ? (s.bikes == null ? "Closed or silent" : `${s.bikes} bikes, ${s.docks ?? "?"} free docks`)
    : f ? `About ${Math.round(f[0])} bikes expected` : "No forecast: closed or silent");
  return d;
}
function status(extra) {
  $("#status").textContent = extra || (now.is_live ? `Live feed read at ${clock(now.at)}. ` : `The live feed is not answering. Showing the last snapshot, from ${dayClock(now.at)}. `)
    + "Move the slider to see the forecast, and click a station for its next 24 hours.";
}
const at = h => dayClock(new Date(now.at).getTime() + h * 36e5);
async function setHour() {
  const h = +$("#when").value, mine = ++seq; $("#whenText").textContent = h < 3 ? "now" : `in ${h} h (${at(h)})`;
  if (h < 3) { for (const x of marks.values()) { x.f = null; x.m.setStyle(look(x.s.bikes)).setRadius(look(x.s.bikes).radius); } return status(); }
  try {
    const f = await get(`api/forecast/${h}`); if (mine !== seq) return;
    for (const [code, x] of marks) { x.f = f.stations[code] || null; const l = look(x.f && x.f[0]); x.m.setStyle(l).setRadius(l.radius); }
    status(`Forecast for ${dayClock(f.for)}, made from the ${clock(f.from)} snapshot. The Accuracy page shows how far off these are.`);
  } catch (e) { status(e.message); }
}
let timer; $("#when").addEventListener("input", () => { if (!now) return; const h = +$("#when").value; $("#whenText").textContent = h < 3 ? "now" : `in ${h} h (${at(h)})`; clearTimeout(timer); timer = setTimeout(setHour, 200); });
$("#search").addEventListener("change", ev => {
  const q = ev.target.value.trim().toLowerCase(); if (!q || !now) return;
  const s = now.stations.find(s => s.name.toLowerCase() === q) || now.stations.find(s => s.name.toLowerCase().includes(q));
  if (s) { map.setView([s.lat, s.lon], 15); openStation(s.code); } else status(`No station name contains "${ev.target.value}".`);
});
async function openStation(code) {
  const p = $("#panel"), s = marks.get(code).s; current = code; p.hidden = false; p.replaceChildren();
  const x = add(p, "button", "Close"); x.onclick = () => { p.hidden = true; };
  add(p, "h3", s.name);
  add(p, "div", s.bikes == null ? "Closed or silent" : `${s.bikes} bikes now`, "big");
  if (s.bikes != null && s.docks != null) add(p, "p", `${s.ebikes} electric, ${s.docks} free docks`, "note");
  const wait = add(p, "p", "Working out the next 24 hours.", "note");
  try {
    const d = await get(`api/station/${encodeURIComponent(code)}`); if (current !== code) return; wait.remove();
    if (!d.forecast.length) return void add(p, "p", "There is no forecast while the station is closed or silent.", "note");
    const T = o => new Date(o.at).getTime(), t0 = new Date(now.at).getTime(), seen = d.observed.filter(o => T(o) > t0 - 48 * 36e5).map(o => [T(o), o.bikes]);
    const fut = [seen.at(-1), ...d.forecast.map(o => [T(o), o.bikes])], ticks = [];
    for (let t = t0 - 48 * 36e5; t <= t0 + 24 * 36e5; t += 36e5) if (+fmt(t, {hour: "2-digit", hourCycle: "h23"}) === 0) ticks.push([t, fmt(t, {weekday: "short"})]);
    lineChart(p, {label: `Bikes at ${s.name}: last two days and next 24 hours`, width: 400, height: 210, xTicks: ticks, mark: [t0, "now"],
      yFmt: (v, full) => full ? `${Math.round(v)} bikes` : Math.round(v), xFmt: dayClock, yMax: Math.max(4, niceMax(Math.max(...seen.map(q => q[1]), ...fut.map(q => q[1])))),
      series: [{name: "Seen", color: "var(--ink2)", dots: true, points: seen}, {name: "Forecast", color: "var(--s1)", points: fut}]});
    const w = d.forecast.reduce((a, b) => b.p_no_bike > a.p_no_bike ? b : a);
    add(p, "p", w.p_no_bike < .05 ? "The chance of finding no bike stays under 5% for the next 24 hours."
      : `Highest chance of finding no bike: ${pct(w.p_no_bike)}, around ${dayClock(w.at)}.`, "note");
  } catch (e) { wait.textContent = e.message; }
}

/* ---- Accuracy and pipeline ---- */
let dash;
function table(host, head, rows) {
  const w = add(host, "div", null, "tablewrap"), t = add(w, "table"), h = add(add(t, "thead"), "tr"), b = add(t, "tbody");
  head.forEach(c => add(h, "th", c));
  rows.forEach(r => { const tr = add(b, "tr"), v = r.slice(1).filter(x => typeof x === "number"), best = Math.min(...v); r.forEach(c => add(tr, "td", typeof c === "number" ? c.toFixed(2) : c, typeof c === "number" && c === best ? "win" : "")); });
}
function block(host, title, text) { const b = add(host, "div", null, "block"); add(b, "h2", title); if (text) add(b, "p", text); return b; }
function facts(host, items) { const f = add(host, "div", null, "facts"); for (const [v, t] of items) { const d = add(f, "div"); add(d, "div", v, "big"); add(d, "span", t); } }
const COLS = ["Forecast", "Nothing changes", "Usual change", "Usual level"], cells = m => [m.model, m.no_change, m.usual_change, m.usual_level];
function drawAccuracy(d) {
  const h = $("#v-accuracy"), b = d.backtest, gain = o => pct(1 - b.mae.model / b.mae[o]); h.replaceChildren();
  facts(h, [[b.mae.model.toFixed(1) + " bikes", "average miss, 3 to 24 hours ahead"], [gain("no_change") + " closer", "than assuming that nothing changes"],
    [gain("usual_change") + " closer", "than the best simple rule"]]);
  let k = block(h, "Tested on past weeks", `For each week from ${shortDay(b.from)} to ${shortDay(b.to)}, the model learned only from earlier data and then forecast that week: ${n0(b.rows)} forecasts in all. Numbers are the average miss in bikes, so lower is better.`);
  table(k, ["How far ahead", ...COLS], [["All", ...cells(b.mae)], ...b.by_horizon.map(r => [r.band, ...cells(r)])]);
  add(k, "p", "“Usual change” takes the bikes there now and adds the change usually seen at that station between the two times of day. “Usual level” ignores what is there now.", "note");
  table(k, ["Week starting", ...COLS], b.by_week.map(r => [shortDay(r.week), ...cells(r)]));
  const e = b.no_bike;
  k = block(h, "Risk of finding no bike", `This part is weaker. A station was empty ${(e.share * 100).toFixed(1)}% of the time. The forecast's error score (Brier) is ${e.brier_model.toFixed(4)}, against ${e.brier_station_rate.toFixed(4)} for each station's own past rate: ${pct(1 - e.brier_model / e.brier_station_rate)} better.`);
  k = block(h, "Forecasts checked after publication", "Every forecast the pipeline publishes is stored before the outcome is known. When a later snapshot falls within 30 minutes of the time it was made for, the two are compared.");
  if (!d.live_accuracy.length) add(k, "p", "No published forecast has reached its time yet. Results appear here a few hours after the first run.");
  else {
    const by = {}; for (const r of d.live_accuracy) { const g = by[r.band] ||= {n: 0, a: 0, c: 0}; g.n += r.forecasts; g.a += r.mae * r.forecasts; g.c += r.mae_no_change * r.forecasts; }
    const order = ["3 to 6 h", "6 to 12 h", "12 to 18 h", "18 to 24 h"].filter(x => by[x]);
    table(k, ["How far ahead", "Forecasts checked", "Forecast", "Nothing changes"], order.map(x => [x, n0(by[x].n), by[x].a / by[x].n, by[x].c / by[x].n]));
    const days = [...new Set(d.live_accuracy.map(r => r.day))].length; add(k, "p", `From ${days} day${days > 1 ? "s" : ""} of published forecasts.`, "note");
  }
}
function drawPipeline(d) {
  const h = $("#v-pipeline"); h.replaceChildren(); const l = d.lineage;
  facts(h, [[`${l.passed} of ${l.tests}`, "data tests passed in the last run"], [n0(d.raw.snapshots), `snapshots of the network since ${shortDay(utc(d.raw.since))}`],
    [n0(d.raw.rows), "station readings"], [dayClock(d.built_at), `last run, on ${d.warehouse}`]]);
  let b = block(h, "From the feed to the forecast", "Each box is a table built by dbt, with its tests. Point at one to see what feeds it. Nothing is published when a test fails.");
  drawLineage(add(b, "div", null, "lineage"), l.nodes);
  const p = add(b, "p", null, "note"), a = add(p, "a", "Open the full dbt documentation"); a.href = "dbt-docs";
  b = block(h, "How often the feed was read", "The schedule asks for a snapshot every hour, but GitHub delays or drops many scheduled runs. These are the snapshots that really arrived. The gaps are why the forecast starts at 3 hours and learns from uneven intervals.");
  const cov = d.coverage; barChart(b, {label: "Snapshots per day", yFmt: v => Math.round(v * 10) / 10, every: Math.ceil(cov.length / 9),
    bars: cov.map(c => ({label: shortDay(c.day), value: c.snapshots, tip: `${shortDay(c.day)}\n${c.snapshots} snapshots` + (c.longest_gap_minutes ? `\nLongest gap ${(c.longest_gap_minutes / 60).toFixed(1)} h` : "")}))});
  if (d.archive) {
    b = block(h, "The same network under curfew", `Average share of docks holding a bike on weekdays, by hour. The 2020-21 line comes from ${n0(d.archive.rows)} archived readings, November 2020 to April 2021, when Paris was under curfew or lockdown.`);
    const s = p => d.archive.by_hour.filter(r => r.period === p && !r.is_weekend).map(r => [r.local_hour, r.avg_fill_rate]);
    const span = p => { const n = d.archive.by_hour.filter(r => r.period === p && !r.is_weekend).map(r => r.days); return `${Math.min(...n)} to ${Math.max(...n)}`; };
    lineChart(b, {label: "Average fill by hour, 2020-21 and now", yFmt: pct, yMax: .6, xFmt: v => `${v}:00`, xTicks: [0, 4, 8, 12, 16, 20, 23].map(v => [v, v + ":00"]),
      series: [{name: "Now", color: "var(--s1)", points: s("now")}, {name: "2020-21", color: "var(--s2)", points: s("2020-21")}]});
    add(b, "p", `The line for now is still rough: it rests on ${span("now")} weekdays for each hour, against ${span("2020-21")} for 2020-21.`, "note");
  }
}
function drawLineage(host, nodes) {
  const cols = [0, 1, 2, 3].map(l => nodes.filter(n => n.layer === l)), W = 1040, bw = 212, bh = 44, H = Math.max(...cols.map(c => c.length)) * 62 + 30, pos = {};

  const svg = el("svg", {viewBox: `0 0 ${W + 44} ${H}`, role: "img", "aria-label": "How the tables depend on each other"});
  ["Raw", "Staging", "Marts", "Monitoring"].forEach((t, i) => el("text", {x: i * (W - bw) / 3 + 2, y: 14}, svg, t));
  const order = ["dim_station_history", "dim_station", "fct_station_availability", "fct_network_snapshot", "mart_station_usual_day"];
  cols[2].sort((a, b) => order.indexOf(a.name) - order.indexOf(b.name));
  cols.forEach((c, i) => c.forEach((n, j) => { pos[n.name] = [i * (W - bw) / 3, 26 + j * 62 + (H - 30 - c.length * 62) / 2]; }));
  const edges = nodes.flatMap(n => n.parents.map(p => {
    const [x1, y1] = pos[p], [x2, y2] = pos[n.name], same = x1 === x2, a = [x1 + bw, y1 + bh / 2], e = [same ? x2 + bw : x2, y2 + bh / 2], c = same ? 40 : (e[0] - a[0]) / 2;
    return [p, n.name, el("path", {class: "edge", d: `M${a}C${a[0] + c} ${a[1]} ${same ? e[0] + c : e[0] - c} ${e[1]} ${e}`}, svg)]; }));
  const up = (name, seen = new Set()) => { if (!seen.has(name)) { seen.add(name); nodes.find(n => n.name === name).parents.forEach(p => up(p, seen)); } return seen; };
  const g = {}; for (const n of nodes) {
    const [x, y] = pos[n.name], q = g[n.name] = el("g", {class: "node", tabindex: 0}, svg); el("rect", {x, y, width: bw, height: bh, rx: 6}, q);
    el("text", {x: x + 10, y: y + 18}, q, n.name); el("text", {x: x + 10, y: y + 34, class: "sub"}, q, n.tests ? `${n.passed} of ${n.tests} tests passed` : "loaded as it is");
    const on = () => { const s = up(n.name); for (const k in g) g[k].classList.toggle("on", s.has(k)); edges.forEach(([a, b, e]) => e.classList.toggle("on", s.has(a) && s.has(b))); };
    const off = () => { hideTip(); svg.querySelectorAll(".on").forEach(e => e.classList.remove("on")); };
    q.addEventListener("pointermove", ev => { on(); showTip(ev, n.about); }); q.addEventListener("pointerleave", off); q.addEventListener("focus", on); q.addEventListener("blur", off);
  }
  host.append(svg);
}
async function route() {
  const v = ["map", "accuracy", "pipeline"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "map";
  document.querySelectorAll(".view").forEach(s => { s.hidden = s.id !== "v-" + v; });
  document.querySelectorAll("nav a").forEach(a => a.getAttribute("href") === "#" + v ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  scrollTo(0, 0); if (v === "map") return map.invalidateSize();
  if (dash) return;
  const h = $("#v-" + v); h.replaceChildren(); add(h, "p", "Loading.", "note");
  try { dash = await get("api/dashboard"); drawAccuracy(dash); drawPipeline(dash); } catch (e) { h.replaceChildren(); add(h, "p", e.message); }
}
addEventListener("hashchange", route); legend(); route();
loadNow().catch(e => { $("#status").textContent = e.message; });
