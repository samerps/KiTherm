// Small SVG charts for the Analysis panel (no library): line, bars, heatmap.
// Colours: a validated categorical palette in fixed order (light / dark steps),
// a one-hue blue ramp for magnitude and a blue-grey-red diverging pair. Text
// uses the page's ink colours; every chart has a hover read-out.
"use strict";
const Charts = (() => {
  const dark = () => {
    const t = document.documentElement.dataset.theme;
    return t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  };
  const CAT_L = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"];
  const CAT_D = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"];
  const cat = (i) => (dark() ? CAT_D : CAT_L)[i % 8];
  const BLUE = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"];
  const lerp = (a, b, f) => a + (b - a) * f;
  const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const mix = (c1, c2, f) => { const a = hex(c1), b = hex(c2); return `rgb(${a.map((v, i) => Math.round(lerp(v, b[i], f))).join(",")})`; };
  function ramp(stops, t) {
    t = Math.max(0, Math.min(1, t)) * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(t));
    return mix(stops[i], stops[i + 1], t - i);
  }
  const seq = (t) => ramp(BLUE, t);
  // diverging: blue (negative) - grey - red (positive); t in [-1, 1]
  const div = (t) => {
    const mid = dark() ? "#383835" : "#f0efec";
    return t < 0 ? mix(mid, dark() ? "#3987e5" : "#2a78d6", Math.min(1, -t)) : mix(mid, dark() ? "#e66767" : "#e34948", Math.min(1, t));
  };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const nice = (lo, hi, n = 5) => {
    if (!(hi > lo)) { hi = lo + 1; }
    const step0 = (hi - lo) / n, p = 10 ** Math.floor(Math.log10(step0));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= step0) || step0;
    const a = Math.floor(lo / step + 1e-9) * step, b = Math.ceil(hi / step - 1e-9) * step, out = [];
    for (let v = a; v <= b + step * 1e-6; v += step) out.push(+v.toFixed(10));     // covers lo..hi
    return out;
  };
  const num = (v, d = 2) => (v === null || v === undefined || !isFinite(v) ? "–" : (+v).toFixed(d));
  const rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;

  function frame(el, h) {
    const W = Math.max(320, el.clientWidth || 600), H = h || Math.round(Math.max(240, Math.min(W * 0.5, 30 * rem())));
    el.classList.add("chart");
    el.style.position = "relative";
    return { W, H };
  }
  function tipOf(el) {
    let t = el.querySelector(".charttip");
    if (!t) { t = document.createElement("div"); t.className = "charttip hidden"; el.appendChild(t); }
    return t;
  }
  function showTip(el, html, x, y) {
    const t = tipOf(el);
    t.innerHTML = html; t.classList.remove("hidden");
    const w = el.clientWidth;
    t.style.left = Math.min(x + 14, w - t.offsetWidth - 4) + "px"; t.style.top = y + 14 + "px";
  }
  const hideTip = (el) => tipOf(el).classList.add("hidden");
  function legend(names) {
    return names.length < 2 ? "" : `<div class="chartlegend">${names.map((n, i) =>
      `<span><i style="background:${cat(i)}"></i>${esc(n)}</span>`).join("")}</div>`;
  }

  // ---- line chart: series [{name, x: [], y: []}], opts {xlabel, ylabel, marks: [{x, label}], points}
  function line(el, series, opts = {}) {
    const { W, H } = frame(el, opts.height);
    const fs = rem() * 0.78, m = { l: 4.2 * fs, r: 1.2 * fs, t: 1.0 * fs, b: 3.0 * fs };
    const xs = series.flatMap((s) => s.x.filter((_, i) => s.y[i] !== null && isFinite(s.y[i])));
    const ys = series.flatMap((s) => s.y.filter((v) => v !== null && isFinite(v)));
    if (!xs.length) { el.innerHTML = `<p class="hint">No data.</p>`; return; }
    const xt = nice(Math.min(...xs), Math.max(...xs)), yt = nice(Math.min(...ys), Math.max(...ys));
    const x0 = Math.min(xt[0], ...xs), x1 = Math.max(xt[xt.length - 1], ...xs), y0 = yt[0], y1 = yt[yt.length - 1];
    const X = (v) => m.l + (v - x0) / (x1 - x0 || 1) * (W - m.l - m.r), Y = (v) => H - m.b - (v - y0) / (y1 - y0 || 1) * (H - m.t - m.b);
    let g = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" style="font-size:${fs}px">`;
    for (const v of yt) g += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text class="ax" x="${m.l - 6}" y="${Y(v) + fs * 0.35}" text-anchor="end">${+v.toPrecision(6)}</text>`;
    for (const v of xt) if (v >= x0 && v <= x1) g += `<text class="ax" x="${X(v)}" y="${H - m.b + fs * 1.3}" text-anchor="middle">${+v.toPrecision(6)}</text>`;
    g += `<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/>`;
    for (const mk of opts.marks || []) g += `<line class="mark" x1="${X(mk.x)}" x2="${X(mk.x)}" y1="${m.t}" y2="${H - m.b}"/><text class="ax" x="${X(mk.x) + 4}" y="${m.t + fs}">${esc(mk.label || "")}</text>`;
    series.forEach((s, k) => {
      let d = "", pen = false;
      s.x.forEach((xv, i) => { const yv = s.y[i]; if (yv === null || !isFinite(yv)) { pen = false; return; } d += (pen ? "L" : "M") + X(xv).toFixed(1) + "," + Y(yv).toFixed(1); pen = true; });
      g += `<path d="${d}" fill="none" stroke="${cat(k)}" stroke-width="2" stroke-linejoin="round"/>`;
      if (opts.points) s.x.forEach((xv, i) => { if (s.y[i] !== null) g += `<circle cx="${X(xv)}" cy="${Y(s.y[i])}" r="4" fill="${cat(k)}" stroke="var(--panel)" stroke-width="2"/>`; });
    });
    if (opts.xlabel) g += `<text class="lab" x="${(m.l + W - m.r) / 2}" y="${H - fs * 0.3}" text-anchor="middle">${esc(opts.xlabel)}</text>`;
    if (opts.ylabel) g += `<text class="lab" transform="translate(${fs},${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">${esc(opts.ylabel)}</text>`;
    g += `<line class="cross hidden" y1="${m.t}" y2="${H - m.b}"/></svg>`;
    el.innerHTML = g + legend(series.map((s) => s.name));
    const svg = el.querySelector("svg"), cross = svg.querySelector(".cross");
    svg.onmousemove = (ev) => {
      const r = svg.getBoundingClientRect(), px = ev.clientX - r.left;
      const xv = x0 + (px - m.l) / (W - m.l - m.r) * (x1 - x0);
      if (px < m.l || px > W - m.r) { cross.classList.add("hidden"); hideTip(el); return; }
      cross.classList.remove("hidden"); cross.setAttribute("x1", px); cross.setAttribute("x2", px);
      const rows = series.map((s, k) => {
        let bi = 0, bd = Infinity; s.x.forEach((v, i) => { const d = Math.abs(v - xv); if (d < bd) { bd = d; bi = i; } });
        return `<div><i style="background:${cat(k)}"></i>${esc(s.name)} <b>${num(s.y[bi], opts.digits ?? 2)}</b>${opts.yunit ? " " + esc(opts.yunit) : ""}</div>`;
      });
      showTip(el, `<div class="hint">${esc(opts.xlabel || "x")} ${num(xv, opts.xdigits ?? 2)}</div>` + rows.join(""), px, ev.clientY - r.top);
    };
    svg.onmouseleave = () => { cross.classList.add("hidden"); hideTip(el); };
  }

  // ---- bars: categories [], series [{name, values}], opts {ylabel, stacked, horizontal, unit, base}
  function bars(el, categories, series, opts = {}) {
    const horiz = !!opts.horizontal;
    const n = categories.length;
    const { W } = frame(el, 1);
    const fs = rem() * 0.78;
    const H = opts.height || (horiz ? Math.max(8 * fs, n * (opts.stacked ? 2.4 : 1.6 * series.length + 0.8) * fs + 4 * fs) : Math.round(Math.max(240, Math.min(W * 0.45, 26 * rem()))));
    const labW = horiz ? Math.min(W * 0.35, Math.max(...categories.map((c) => String(c).length)) * fs * 0.62 + fs) : 0;
    const m = horiz ? { l: labW, r: 1.5 * fs, t: 0.6 * fs, b: 2.6 * fs } : { l: 4.2 * fs, r: 1 * fs, t: 1 * fs, b: 3 * fs };
    const totals = categories.map((_, i) => opts.stacked ? series.reduce((a, s) => a + Math.max(0, s.values[i] || 0), 0) : Math.max(...series.map((s) => s.values[i] ?? -Infinity)));
    const lows = categories.map((_, i) => opts.stacked ? 0 : Math.min(...series.map((s) => s.values[i] ?? Infinity)));
    const base = opts.base ?? 0;
    const vt = nice(Math.min(base, ...lows), Math.max(...totals));
    const v0 = vt[0], v1 = vt[vt.length - 1];
    const len = horiz ? W - m.l - m.r : H - m.t - m.b;
    const V = (v) => (v - v0) / (v1 - v0 || 1) * len;
    const band = (horiz ? H - m.t - m.b : W - m.l - m.r) / n;
    let g = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" style="font-size:${fs}px">`;
    for (const v of vt) {
      if (horiz) g += `<line class="grid" x1="${m.l + V(v)}" x2="${m.l + V(v)}" y1="${m.t}" y2="${H - m.b}"/><text class="ax" x="${m.l + V(v)}" y="${H - m.b + fs * 1.3}" text-anchor="middle">${+v.toPrecision(6)}</text>`;
      else g += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b - V(v)}" y2="${H - m.b - V(v)}"/><text class="ax" x="${m.l - 6}" y="${H - m.b - V(v) + fs * 0.35}" text-anchor="end">${+v.toPrecision(6)}</text>`;
    }
    const rects = [];
    categories.forEach((c, i) => {
      const b0 = (horiz ? m.t : m.l) + i * band;
      if (horiz) g += `<text class="ax" x="${m.l - 6}" y="${b0 + band / 2 + fs * 0.35}" text-anchor="end">${esc(c)}</text>`;
      else if (i % Math.max(1, Math.ceil(n * fs * 3.2 / (W - m.l - m.r))) === 0)         // labels that fit
        g += `<text class="ax" x="${b0 + band / 2}" y="${H - m.b + fs * 1.3}" text-anchor="middle">${esc(c)}</text>`;
      let acc = 0;
      const nb = opts.stacked ? 1 : series.length, bw = band * 0.72 / nb;
      series.forEach((s, k) => {
        const v = s.values[i]; if (v === null || v === undefined) return;
        const from = opts.stacked ? acc : Math.max(base, v0), to = opts.stacked ? acc + v : v;
        acc += opts.stacked ? v : 0;
        const p0 = V(Math.min(from, to)), p1 = V(Math.max(from, to));
        const off = b0 + band * 0.14 + (opts.stacked ? 0 : k * bw), th = opts.stacked ? band * 0.72 : bw - 2;
        const r = horiz ? { x: m.l + p0, y: off, w: Math.max(0, p1 - p0 - (opts.stacked ? 2 : 0)), h: th } : { x: off, y: H - m.b - p1, w: th, h: Math.max(0, p1 - p0 - (opts.stacked ? 2 : 0)) };
        rects.push({ r, c, s: s.name, v, k });
        g += `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" rx="${Math.min(4, r.w / 2, r.h / 2)}" fill="${cat(k)}" data-i="${rects.length - 1}"/>`;
      });
    });
    if (opts.ylabel) g += horiz ? `<text class="lab" x="${(m.l + W - m.r) / 2}" y="${H - fs * 0.2}" text-anchor="middle">${esc(opts.ylabel)}</text>`
      : `<text class="lab" transform="translate(${fs},${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">${esc(opts.ylabel)}</text>`;
    el.innerHTML = g + "</svg>" + legend(series.map((s) => s.name));
    el.querySelectorAll("rect[data-i]").forEach((rc) => {
      rc.onmousemove = (ev) => {
        const q = rects[+rc.dataset.i], bb = el.getBoundingClientRect();
        showTip(el, `<div class="hint">${esc(q.c)}</div><div><i style="background:${cat(q.k)}"></i>${esc(q.s)} <b>${num(q.v, opts.digits ?? 3)}</b>${opts.unit ? " " + esc(opts.unit) : ""}</div>`, ev.clientX - bb.left, ev.clientY - bb.top);
      };
      rc.onmouseleave = () => hideTip(el);
    });
  }

  // ---- heatmap with values: rows [], cols [], values[r][c], opts {fmt, xlabel, ylabel, unit}
  function heatmap(el, rows, cols, values, opts = {}) {
    const { W } = frame(el, 1);
    const fs = rem() * 0.85;
    const labW = Math.max(...rows.map((r) => String(r).length)) * fs * 0.65 + 2.6 * fs;
    const cell = Math.min(5.5 * fs, (W - labW - fs) / cols.length);
    const H = 2.2 * fs + cell * rows.length + 2.6 * fs;
    const all = values.flat().filter((v) => isFinite(v));
    const lo = Math.min(0, ...all), hi = Math.max(...all);
    let g = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" style="font-size:${fs}px">`;
    cols.forEach((c, j) => (g += `<text class="ax" x="${labW + (j + 0.5) * cell}" y="${1.5 * fs}" text-anchor="middle">${esc(c)}</text>`));
    rows.forEach((r, i) => {
      const y = 2.2 * fs + i * cell;
      g += `<text class="ax" x="${labW - 6}" y="${y + cell / 2 + fs * 0.35}" text-anchor="end">${esc(r)}</text>`;
      cols.forEach((c, j) => {
        const v = values[i][j], t = (v - lo) / (hi - lo || 1);
        g += `<rect x="${labW + j * cell + 1}" y="${y + 1}" width="${cell - 2}" height="${cell - 2}" rx="4" fill="${seq(t)}" data-i="${i}" data-j="${j}"/>` +
          `<text x="${labW + (j + 0.5) * cell}" y="${y + cell / 2 + fs * 0.35}" text-anchor="middle" style="fill:${t > 0.55 ? "#fff" : "#0b0b0b"}" pointer-events="none">${opts.fmt ? opts.fmt(v) : num(v)}</text>`;
      });
    });
    if (opts.xlabel) g += `<text class="lab" x="${labW + cols.length * cell / 2}" y="${H - fs * 0.4}" text-anchor="middle">${esc(opts.xlabel)}</text>`;
    if (opts.ylabel) g += `<text class="lab" transform="translate(${fs},${2.2 * fs + rows.length * cell / 2}) rotate(-90)" text-anchor="middle">${esc(opts.ylabel)}</text>`;
    el.innerHTML = g + "</svg>";
    el.querySelectorAll("rect[data-i]").forEach((rc) => {
      rc.onmousemove = (ev) => {
        const i = +rc.dataset.i, j = +rc.dataset.j, bb = el.getBoundingClientRect();
        showTip(el, opts.tip ? opts.tip(i, j) : `${esc(rows[i])} · ${esc(cols[j])}: <b>${num(values[i][j])}</b> ${esc(opts.unit || "")}`, ev.clientX - bb.left, ev.clientY - bb.top);
      };
      rc.onmouseleave = () => hideTip(el);
    });
  }

  function csv(name, header, rows) {
    const q = (v) => (v === null || v === undefined ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
    const blob = new Blob([[header, ...rows].map((r) => r.map(q).join(",")).join("\n") + "\n"], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  return { line, bars, heatmap, csv, cat, seq, div };
})();
