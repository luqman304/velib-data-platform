// Small SVG charts: lines with a crosshair, and bars. Colours come from the CSS roles.
const NS = "http://www.w3.org/2000/svg", tip = document.getElementById("tip");
function el(tag, attrs = {}, parent, text) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  if (parent) parent.append(e);
  return e;
}
function showTip(ev, text) {
  tip.textContent = text; tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.max(4, Math.min(innerWidth - r.width - 4, ev.clientX + 14)) + "px";
  tip.style.top = Math.max(4, ev.clientY - r.height - 12) + "px";
}
const hideTip = () => { tip.hidden = true; };
function niceMax(v) {
  const p = 10 ** Math.floor(Math.log10(v || 1));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map(m => m * p).find(m => m >= v * 0.999);
}
function key(items) {
  const k = document.createElement("div"); k.className = "key";
  for (const [name, color] of items) {
    const s = document.createElement("span"), i = document.createElement("i");
    i.style.background = color; s.append(i, name); k.append(s);
  }
  return k;
}
/* series: [{name, color, dash, dots, points: [[x, y]]}]; xTicks: [[x, label]] */
function lineChart(host, {series, xTicks, yFmt, xFmt, yMax, height = 240, width = 960, mark, label}) {
  const m = {t: 14, r: 14, b: 26, l: 44}, pts = series.flatMap(s => s.points);
  const x0 = Math.min(...pts.map(p => p[0])), x1 = Math.max(...pts.map(p => p[0]));
  const top = yMax || niceMax(Math.max(...pts.map(p => p[1])));
  const X = v => m.l + (v - x0) / (x1 - x0 || 1) * (width - m.l - m.r);
  const Y = v => height - m.b - v / top * (height - m.t - m.b);
  const svg = el("svg", {viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label});
  for (let i = 0; i <= 4; i++) {
    const v = top * i / 4;
    el("line", {x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v), stroke: i ? "var(--grid)" : "var(--axis)"}, svg);
    el("text", {x: m.l - 8, y: Y(v) + 4, "text-anchor": "end"}, svg, yFmt(v));
  }
  for (const [v, t] of xTicks) if (v >= x0 && v <= x1) el("text", {x: X(v), y: height - 6, "text-anchor": "middle"}, svg, t);
  if (mark) {
    el("line", {x1: X(mark[0]), x2: X(mark[0]), y1: m.t, y2: height - m.b, stroke: "var(--axis)", "stroke-dasharray": "3 3"}, svg);
    el("text", {x: X(mark[0]) - 5, y: m.t + 8, "text-anchor": "end"}, svg, mark[1]);
  }
  for (const s of series) {
    el("path", {d: s.points.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join(""),
      fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", ...(s.dash ? {"stroke-dasharray": s.dash} : {})}, svg);
    if (s.dots) for (const p of s.points) el("circle", {cx: X(p[0]), cy: Y(p[1]), r: 3, fill: s.color}, svg);
  }
  const cross = el("line", {y1: m.t, y2: height - m.b, stroke: "var(--ink2)", visibility: "hidden"}, svg);
  svg.addEventListener("pointermove", ev => {
    const r = svg.getBoundingClientRect(), at = x0 + ((ev.clientX - r.left) / r.width * width - m.l) / (width - m.l - m.r) * (x1 - x0);
    const near = series.map(s => [s, s.points.reduce((a, b) => Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a)]);
    const best = Math.min(...near.map(([, p]) => Math.abs(p[0] - at)));
    const hit = near.filter(([, p]) => Math.abs(p[0] - at) <= best + 1e-9);
    cross.setAttribute("x1", X(hit[0][1][0])); cross.setAttribute("x2", X(hit[0][1][0])); cross.setAttribute("visibility", "visible");
    showTip(ev, xFmt(hit[0][1][0]) + "\n" + hit.map(([s, p]) => `${s.name}: ${yFmt(p[1], true)}`).join("\n"));
  });
  svg.addEventListener("pointerleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); });
  if (series.length > 1) host.append(key(series.map(s => [s.name, s.color])));
  host.append(svg);
}
function barChart(host, {bars, yFmt, height = 190, width = 960, label, every = 1}) {
  const m = {t: 10, r: 8, b: 26, l: 36}, top = niceMax(Math.max(...bars.map(b => b.value)));
  const svg = el("svg", {viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label});
  const Y = v => height - m.b - v / top * (height - m.t - m.b), w = (width - m.l - m.r) / bars.length;
  for (const v of [0, top / 2, top]) {
    el("line", {x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v), stroke: v ? "var(--grid)" : "var(--axis)"}, svg);
    el("text", {x: m.l - 7, y: Y(v) + 4, "text-anchor": "end"}, svg, yFmt(v));
  }
  bars.forEach((b, i) => {
    const x = m.l + i * w, bw = Math.max(2, Math.min(24, w - 2)), h = Y(0) - Y(b.value), r = Math.min(4, h, bw / 2), l = x + (w - bw) / 2;
    el("path", {d: `M${l} ${Y(0)}V${Y(b.value) + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${Y(0)}z`, fill: "var(--s1)"}, svg);
    if (i % every === 0) el("text", {x: x + w / 2, y: height - 6, "text-anchor": "middle"}, svg, b.label);
    const hit = el("rect", {x, y: m.t, width: w, height: height - m.t - m.b, fill: "transparent"}, svg);
    hit.addEventListener("pointermove", ev => showTip(ev, b.tip)); hit.addEventListener("pointerleave", hideTip);
  });
  host.append(svg);
}
