// Results step > Analysis: on-demand analyses of the shown case. Nothing runs
// until its Run button is clicked. Server side: analysis.py / report.py.
"use strict";
const AN = {
  open: null,          // the card shown
  data: null,          // stored results for the case (api analysis kind=load)
  case: null,
  lines: [],           // profile lines being drawn: {kind, a, b, axis, pos}
  drawing: false, pending: null,
  hlPart: null,        // footprint outline highlighted on the map
  compare: null,       // last comparison (with maps)
};
const AN_CARDS = [
  ["coupling", "Coupling matrix", "One extra solve per heat source at 1 W (the others off), on the same mesh. Gives each source's self heating and how much it heats the others (K/W), and recomputes every temperature instantly for any mix of powers."],
  ["network", "Thermal network", "A junction-to-ambient resistance ladder for each heat source, from the 3D solution: junction → case, solder, PCB, board surface → ambient (and the part's own surface as a parallel path). Each source is solved on its own at 1 W (the same solves give the coupling matrix); the heating from the other parts is shown separately. Run from the Solve step."],
  ["profile", "Line profiles", "Draw lines on the Top / Bottom map or on a cross-section and plot the temperature along them."],
  ["components", "Component temperatures", "The board temperature under every footprint (heat sources: their modelled body), with a threshold to flag hot parts, and how much of the board is above a temperature."],
  ["compare", "Compare cases", "Another solved case against this one: each source's Tmax side by side, and the temperature difference on the map."],
  ["sweep", "Parameter sweep", "Vary one setting over a list of values and solve each on the same mesh: Tmax of every source against it."],
  ["heatpaths", "Heat paths", "How the heat crosses the board: the heat flowing down through each dielectric layer, carried by vias vs resin, and where it leaves."],
  ["report", "Report", "PNG plots and a PDF of this case and of every analysis above that was run (needs matplotlib)."],
];
const anaWhen = (r) => r ? `made ${new Date(r.created * 1000).toLocaleString()}` + (r.stale ? " · <b class=\"warnc\">the case was solved again since: run it again</b>" : "") : "";

async function anaLoad() {
  const c = $("#caseSel").value;
  if (!c) return;
  if (AN.case !== c) { AN.lines = []; AN.pending = null; AN.hlPart = null; AN.drawing = false; }
  AN.case = c;
  if (S.result && S.result.case === c && S.result.method === "voxel") {      // post-processing reads the mesh: not for voxel cases yet
    AN.data = null; AN.open = null; AN.compare = null;
    $("#anaBtns").innerHTML = `<div class="anagroup"><span class="hint">Post-processing</span><span class="hint" data-keep>Line profiles, component temperatures, compare cases, heat paths and the report work on mesh cases only for now; this case was solved on the voxel grid. Its maps, sections, 3D view and h map above all work.</span></div>`;
    renderAnaCard();
    return;
  }
  try { AN.data = await api("analysis", { project_path: S.path, case: c, kind: "load" }); }
  catch (e) { $("#anaCard").innerHTML = `<p class="hint">${esc(e.message)}</p>`; return; }
  if (AN.compare && AN.compare.case !== c) { AN.compare = null; S.diffMaps = null; }
  renderAnaButtons();
  if (AN.open) renderAnaCard();
}
const STUDIES = ["coupling", "network", "sweep"];       // solved from the Solve step (What to run)
function renderAnaButtons() {
  const btn = ([k, t]) => `<button data-k="${k}" class="${AN.open === k ? "on" : ""}">${t}${AN.data?.results?.[k] ? ' <span class="dot" title="results stored">●</span>' : ""}</button>`;
  const studies = AN_CARDS.filter(([k]) => STUDIES.includes(k) && AN.data?.results?.[k]);
  if (AN.open && STUDIES.includes(AN.open) && !AN.data?.results?.[AN.open]) AN.open = null;
  $("#anaBtns").innerHTML =
    `<div class="anagroup"><span class="hint">Study results</span>` + (studies.length ? studies.map(btn).join("")
      : `<span class="hint">none for this case: coupling matrix, thermal network and parameter sweep are run from the Solve step (<a href="#" id="toSolve">What to run</a>)</span>`) + `</div>` +
    `<div class="anagroup"><span class="hint">Post-processing</span>` + AN_CARDS.filter(([k]) => !STUDIES.includes(k)).map(btn).join("") + `</div>`;
  if ($("#toSolve")) $("#toSolve").onclick = (e) => { e.preventDefault(); setStep(6); };
  $$("#anaBtns button").forEach((b) => (b.onclick = () => { AN.open = AN.open === b.dataset.k ? null : b.dataset.k; AN.drawing = false; renderAnaButtons(); renderAnaCard(); drawMap(); }));
}
function anaShell(k, body) {
  const [, title, desc] = AN_CARDS.find((c) => c[0] === k);
  $("#anaCard").innerHTML = `<div class="anacard"><div class="row tight"><b>${title}</b><span class="grow"></span><button class="anaClose" title="close">×</button></div><p class="hint">${desc}</p>${body}</div>`;
  $("#anaCard .anaClose").onclick = () => { AN.open = null; AN.drawing = false; renderAnaButtons(); renderAnaCard(); drawMap(); };
}
function renderAnaCard() {
  if (!AN.open) { $("#anaCard").innerHTML = ""; return; }
  ({ coupling: cardCoupling, network: cardNetwork, profile: cardProfile, components: cardComponents, compare: cardCompare,
     sweep: cardSweep, heatpaths: cardHeatpaths, report: cardReport })[AN.open]();
}
// a study's results: when they were made, and where to run it again
function studyRow(k, r, extra = "") {
  const name = { coupling: "Coupling matrix", network: "Thermal network", sweep: "Parameter sweep" }[k];
  return `<div class="row tight"><span class="hint">${anaWhen(r)}</span>${extra}<span class="grow"></span>` +
    `<button class="toStudy" data-k="${k}" title="Solve step, What to run: ${name}">Run again in the Solve step ›</button></div>`;
}
function wireStudyRow() {
  $$(".toStudy").forEach((b) => (b.onclick = () => {
    S.proj.solver = S.proj.solver || {};
    S.proj.solver.study = { ...(S.proj.solver.study || {}), type: b.dataset.k };
    if (b.dataset.k === "sweep" && AN.data?.results?.sweep) {
      const sw = AN.data.results.sweep;
      S.proj.solver.study.sweep = { param: sw.param.id, values: sw.rows.map((x) => x.value) };
    }
    changed(); setStep(6);
  }));
}
const jobBox = `<div class="row tight"><button class="anaStop" disabled>Stop</button><span class="hint anaJobState"></span></div><pre class="log small" id="logA"></pre>`;
async function anaStart(kind, extra = {}) {
  clearTimeout(S.saveTimer);
  try { await api("analysis_start", { project_path: S.path, case: AN.case, kind, ...extra }); }
  catch (e) { alert(e.message); return; }
  S.anaJob = kind;
  const lg = $("#logA"); if (lg) lg.textContent = "";
  $$(".anaStop").forEach((b) => { b.disabled = false; b.onclick = async () => { b.disabled = true; try { await api("stop", {}); } catch (e) { alert(e.message); } }; });
  $$(".anaRun").forEach((b) => (b.disabled = true));
  $$(".anaJobState").forEach((s) => (s.textContent = "running…"));
  setRunning(true);
  S.jobSince = 0;
  if (!S.polling) S.polling = setInterval(pollJob, 700);
}
// called by pollJob when a job ends
function anaJobDone(r) {
  if (!S.anaJob) return;
  const k = S.anaJob; S.anaJob = null;
  $$(".anaStop").forEach((b) => (b.disabled = true));
  $$(".anaRun").forEach((b) => (b.disabled = false));
  $$(".anaJobState").forEach((s) => (s.textContent = r.returncode === 0 ? "done" : "stopped or failed: see the log"));
  if (r.returncode === 0) anaLoad();
  else void k;
}

// ---------------------------------------------------------------- coupling
function cardCoupling() {
  const r = AN.data?.results?.coupling;
  anaShell("coupling", studyRow("coupling", r) + `
    ${r ? `<div class="two"><div><h3>K/W: rise of the row's source per W in the column's</h3><div id="cplMap"></div>
      ${r.radiation ? (r.rad_linearised
        ? `<p class="warn">Radiation is on: the unit solves keep the radiation h each surface had in this case (linearised at its temperatures), so the matrix reproduces the case at its own powers. At other powers the what-if is approximate.</p>`
        : `<p class="warn">Radiation is on and this matrix was made before radiation was linearised: the unit solves radiate at their own temperatures, so the what-if overstates the rises. Run it again.</p>`) : ""}
      ${r.natural ? `<p class="warn">Natural convection: the unit solves keep the h each surface had in this case (linearised at its temperatures); at other powers h would change.</p>` : ""}
      <p class="hint">Diagonal: self heating. Off the diagonal: heating by the other parts. Checked against the case at its own powers: within ${fmt(r.check?.max_diff_K, 4)} K. Solved in ${fmt(r.seconds, 0)} s.</p></div>
      <div><h3>What-if powers (instant)</h3><table class="data" id="cplWhat"></table>
      <div class="row tight"><button id="cplReset">Case powers</button><button id="cplCsv">CSV</button></div></div></div>` : ""}`);
  wireStudyRow();
  if (!r) return;
  const refs = r.refs;
  Charts.heatmap($("#cplMap"), refs, refs, refs.map((i) => refs.map((j) => r.theta[i][j])),
    { xlabel: "heat source with 1 W", ylabel: "temperature rise of", unit: "K/W",
      tip: (i, j) => `${esc(refs[j])} at 1 W raises ${esc(refs[i])} by <b>${fmt(r.theta[refs[i]][refs[j]], 3)} K</b>` });
  AN.powers = AN.powers && AN.powers._case === AN.case ? AN.powers : { ...r.powers, _case: AN.case };
  const what = async () => {
    const pw = Object.fromEntries(refs.map((x) => [x, +AN.powers[x] || 0]));
    let w;
    try { w = await api("analysis", { project_path: S.path, case: AN.case, kind: "whatif", powers: pw }); } catch (e) { alert(e.message); return; }
    AN.whatRes = w;
    $("#cplWhat").innerHTML = `<tr><th>Source</th><th>Power W</th><th>Tmax °C</th><th>Rise K</th><th title="share of the rise caused by the other sources">From others</th></tr>` +
      w.sources.map((s) => `<tr><td>${esc(s.ref)}</td><td><input type="number" step="0.05" min="0" data-ref="${esc(s.ref)}" value="${+AN.powers[s.ref] || 0}" style="width:6em"></td>` +
        `<td><b>${fmt(s.T_max_C, 2)}</b></td><td>${fmt(s.rise_K, 2)}</td><td>${fmt(s.from_others_pct, 0)} %</td></tr>`).join("");
    $$("#cplWhat input").forEach((i) => (i.onchange = () => { AN.powers[i.dataset.ref] = parseFloat(i.value) || 0; what(); }));
  };
  $("#cplReset").onclick = () => { AN.powers = { ...r.powers, _case: AN.case }; what(); };
  $("#cplCsv").onclick = () => Charts.csv(`coupling_${AN.case}.csv`, ["rise of \\ per W in", ...refs], refs.map((i) => [i, ...refs.map((j) => r.theta[i][j])]));
  what();
}

// ---------------------------------------------------------------- thermal network
const NET_COL = { jc: 0, solder: 1, pcb: 2, exit: 3 };
function cardNetwork() {
  const r = AN.data?.results?.network;
  const refs = r?.refs || [];
  AN.netRef = refs.includes(AN.netRef) ? AN.netRef : refs[0];
  anaShell("network", studyRow("network", r) + `
    ${r ? `<div class="two"><div><h3>All sources, K/W</h3><table class="data" id="netAll"></table><div id="netBars"></div></div>
      <div><div class="row tight"><h3 style="margin:0">Network of</h3><select id="netRef">${refs.map((x) => `<option ${x === AN.netRef ? "selected" : ""}>${esc(x)}</option>`).join("")}</select><span class="grow"></span><button id="netCsv">CSV</button></div>
      <div id="netDiagram"></div><table class="data" id="netTable"></table><p class="hint" id="netNote"></p></div></div>` : ""}`);
  wireStudyRow();
  if (!r) return;
  const R = (x, key) => (x.elements.series.find((e) => e.key === key) || {}).R;
  $("#netAll").innerHTML = `<tr><th>Source</th><th>Rth ja</th><th>j → case</th><th>solder</th><th>PCB</th><th>board → amb.</th><th title="via the part's own top / sides">parallel</th><th title="at the case's powers">from others</th></tr>` +
    refs.map((ref) => { const x = r.sources[ref], e = x.elements, oth = Object.values(x.from_others_K || {}).reduce((a, b) => a + b, 0);
      return `<tr data-ref="${esc(ref)}" class="${ref === AN.netRef ? "sel" : ""}"><td>${esc(ref)}</td><td><b>${fmt(e.R_ja, 2)}</b></td><td>${fmt(R(x, "jc"), 2)}</td><td>${fmt(R(x, "solder"), 2)}</td><td>${fmt(R(x, "pcb"), 2)}</td><td>${fmt(Math.abs(R(x, "exit") || 0) < 5e-4 ? 0 : R(x, "exit"), 2)}</td><td>${e.parallel ? fmt(e.parallel.R, 1) : "–"}</td><td>${Object.keys(x.from_others_K || {}).length ? "+" + fmt(oth, 2) + " K" : "–"}</td></tr>`; }).join("");
  $$("#netAll tr[data-ref]").forEach((tr) => (tr.onclick = () => { AN.netRef = tr.dataset.ref; cardNetwork(); }));
  const keys = [["jc", "junction → case"], ["solder", "solder"], ["pcb", "PCB"], ["exit", "board → ambient"]].filter(([k]) => refs.some((ref) => Math.abs(R(r.sources[ref], k) || 0) > 1e-3));
  Charts.bars($("#netBars"), refs, keys.map(([k, l]) => ({ name: l, values: refs.map((ref) => Math.max(0, R(r.sources[ref], k) || 0)) })),
    { horizontal: true, stacked: true, ylabel: "K/W along the path into the board", unit: "K/W", digits: 2 });
  $("#netRef").onchange = (e) => { AN.netRef = e.target.value; cardNetwork(); };
  const x = r.sources[AN.netRef];
  netDiagram($("#netDiagram"), x, r);
  const e = x.elements, P = x.power_W || 0;
  $("#netTable").innerHTML = `<tr><th>Element</th><th>R K/W</th><th>Share</th><th title="this source alone at its power in the case">ΔT at ${fmt(P, 3)} W</th></tr>` +
    e.series.map((el) => `<tr><td>${esc(el.label)}</td><td><b>${fmt(el.R, 3)}</b></td><td>${fmt(100 * el.R / (e.R_series || 1), 0)} %</td><td>${fmt(el.R * x.unit.Q_down * P, 2)} K</td></tr>`).join("") +
    `<tr><td><b>junction → ambient (series path)</b></td><td><b>${fmt(e.R_series, 3)}</b></td><td>100 %</td><td>${fmt(e.R_series * x.unit.Q_down * P, 2)} K</td></tr>` +
    (e.parallel ? `<tr><td>${esc(e.parallel.label)}</td><td>${fmt(e.parallel.R, 2)}</td><td colspan="2" class="hint">${fmt(100 * e.Q_top_share, 1)} % of the heat; surface → ambient ${fmt(e.parallel.R_surface, 2)} K/W</td></tr>` : "") +
    `<tr><td><b>Rth ja (all paths)</b></td><td><b>${fmt(e.R_ja, 3)}</b></td><td></td><td>${fmt(e.R_ja * P, 2)} K</td></tr>` +
    (Object.keys(x.from_others_K || {}).length ? `<tr><td>heating from the other sources (at the case's powers)</td><td></td><td></td><td>${Object.entries(x.from_others_K).map(([k, v]) => `${esc(k)} +${fmt(v, 2)}`).join(", ")} K</td></tr>` : "");
  const bc = r.boundaries.map((b) => b.type).join(", ");
  $("#netNote").innerHTML = `Temperatures on an interface are flux-weighted means; the junction is the hottest point of the heat-making solid(s) (mean ${fmt(x.unit.Tj_mean - r.T_ref_C, 2)} K/W above ambient at 1 W). ` +
    `The path into the board carries ${fmt(100 * e.Q_down_share, 1)} % of the heat. The network ends at the model's boundary (${esc(bc)})` +
    (r.boundaries.some((b) => b.type === "fixed") ? ": a fixed temperature is an ideal cold plate, so nothing beyond it (TIM, heat sink) is included." : ".") +
    (r.radiation ? " <b>Radiation is on</b>: the radiation h is kept at this case's values (linearised at its temperatures), so these values hold near its temperatures." : "") +
    (r.natural ? " <b>Natural convection</b>: h is kept at this case's values, so these values hold near its temperatures." : "");
  $("#netCsv").onclick = () => Charts.csv(`network_${AN.case}.csv`, ["source", "Rth_ja", "R_jc", "R_solder", "R_pcb", "R_exit", "R_parallel", "Q_down_share", "Tj_1W", "Tc_1W", "Tb_1W", "Tx_1W"],
    refs.map((ref) => { const y = r.sources[ref], u = y.unit; return [ref, y.elements.R_ja, R(y, "jc"), R(y, "solder"), R(y, "pcb"), R(y, "exit"), y.elements.parallel?.R, y.elements.Q_down_share, u.Tj, u.Tc, u.Tb, u.Tx]; }));
}
// the figure: a schematic stack on the left, the resistor ladder on the right
function netDiagram(el, x, r) {
  const W = Math.max(520, el.clientWidth || 700), fs = remPx() * 0.8;
  const e = x.elements, u = x.unit, P = x.power_W || 0, Ta = r.T_ref_C, ins = x.insitu;
  const ser = e.series, n = ser.length;
  const top = 3.2 * fs, step = 5.8 * fs, H = top + step * n + 4.5 * fs;
  const lx = W * 0.45, rw = 1.1 * fs, rh = 2.6 * fs, tx = lx + 1.4 * fs;
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const ink = css("--ink"), mut = css("--muted"), acc = css("--accent");
  const res = "#e34948";
  let g = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" style="font-size:${fs}px">`;
  // ---- stack (left)
  const sx = W * 0.03, sw = W * 0.3, cx0 = sx + sw / 2;
  const y = { pkg: top + 0.6 * step, sol: top + 1.55 * step, pcb: top + 1.9 * step, bot: top + 3.0 * step, amb: top + step * n + 1.2 * fs };
  g += `<rect x="${cx0 - sw * 0.28}" y="${y.pkg - 1.2 * fs}" width="${sw * 0.56}" height="${y.sol - y.pkg + 0.8 * fs}" rx="3" fill="#2b2b33"/>`;
  g += `<rect x="${cx0 - sw * 0.16}" y="${y.pkg + 0.3 * fs}" width="${sw * 0.32}" height="${0.7 * fs}" fill="#9aa3b2"/>`;
  g += `<rect x="${cx0 - sw * 0.3}" y="${y.sol - 0.4 * fs}" width="${sw * 0.6}" height="${0.55 * fs}" fill="#b8bcc4"/>`;
  g += `<rect x="${sx}" y="${y.pcb}" width="${sw}" height="${y.bot - y.pcb}" fill="#4ca34c" opacity=".85"/>`;
  for (let i = -2; i <= 2; i++) g += `<rect x="${cx0 + i * sw * 0.09 - 0.25 * fs}" y="${y.pcb}" width="${0.5 * fs}" height="${y.bot - y.pcb}" fill="#e8a24a"/>`;
  for (const f of [0.25, 0.75]) g += `<rect x="${sx + sw * 0.08}" y="${y.pcb + (y.bot - y.pcb) * f - 0.15 * fs}" width="${sw * 0.84}" height="${0.3 * fs}" fill="#e8a24a"/>`;
  const fixed = r.boundaries.some((b) => b.type === "fixed");
  if (fixed) g += `<rect x="${sx - 0.5 * fs}" y="${y.bot}" width="${sw + fs}" height="${0.8 * fs}" fill="#2a78d6"/><text x="${sx}" y="${y.bot + 2.2 * fs}" fill="${mut}">cold plate ${fmt(Ta, 1)} °C (fixed)</text>`;
  else { for (let i = 0; i < 5; i++) g += `<path d="M${sx + sw * (0.1 + 0.2 * i)} ${y.bot + 0.4 * fs} q ${0.4 * fs} ${0.6 * fs} 0 ${1.2 * fs} q ${-0.4 * fs} ${0.6 * fs} 0 ${1.2 * fs}" stroke="${mut}" fill="none"/>`;
         g += `<text x="${sx}" y="${y.bot + 3.4 * fs}" fill="${mut}">air ${fmt(Ta, 1)} °C (convection${r.radiation ? " + radiation" : ""})</text>`; }
  g += `<text x="${cx0 + sw * 0.32}" y="${y.pkg - 0.4 * fs}" fill="${ink}">${esc(x.ref)}</text>`;
  // ---- ladder (right)
  const nodes = [{ T1: u.Tj, Ti: ins.Tj, name: "junction", at: y.pkg + 0.65 * fs }];
  const atY = { jc: y.sol - 0.45 * fs, solder: y.pcb, pcb: y.bot, exit: y.amb };
  ser.forEach((s_) => nodes.push({ key: s_.key, name: { jc: "case (bottom)", solder: "board top (pads)", pcb: "board where the heat leaves", exit: "ambient" }[s_.key],
    T1: { jc: u.Tc, solder: u.Tb, pcb: u.Tx ?? Ta, exit: Ta }[s_.key], Ti: { jc: ins.Tc, solder: ins.Tb, pcb: ins.Tx ?? Ta, exit: Ta }[s_.key], at: atY[s_.key] }));
  g += `<text x="${lx}" y="${top - 2.0 * fs}" text-anchor="middle" fill="${ink}">dissipated power ${fmt(P, 3)} W</text><line x1="${lx}" y1="${top - 1.4 * fs}" x2="${lx}" y2="${top}" stroke="${res}" stroke-width="2"/>`;
  nodes.forEach((nd, i) => {
    const ny = top + i * step;
    g += `<circle cx="${lx}" cy="${ny}" r="${0.32 * fs}" fill="#facc15" stroke="${ink}" stroke-width="1"/>`;
    g += `<line x1="${cx0 + (i === 0 ? sw * 0.12 : sw * 0.3)}" y1="${nd.at}" x2="${lx - 0.6 * fs}" y2="${ny}" stroke="#22a6c8" stroke-width="1.2"/><circle cx="${cx0 + (i === 0 ? sw * 0.12 : sw * 0.3)}" cy="${nd.at}" r="${0.25 * fs}" fill="#facc15"/>`;
    g += `<text x="${tx}" y="${ny - 0.25 * fs}" fill="${mut}" font-size="${0.85 * fs}">${esc(nd.name)}</text>` +
      `<text x="${tx}" y="${ny + 0.95 * fs}" fill="${ink}"><tspan font-weight="600">${fmt(nd.Ti, 2)} °C</tspan><tspan fill="${mut}"> · +${fmt(Math.abs(nd.T1 - Ta) < 5e-4 ? 0 : nd.T1 - Ta, 2)} K/W alone</tspan></text>`;
    if (i < n) {
      const el_ = ser[i], y0 = ny + 0.6 * fs, y1 = ny + step - 0.6 * fs, ym = (y0 + y1) / 2;
      g += `<line x1="${lx}" y1="${ny + 0.32 * fs}" x2="${lx}" y2="${ym - rh / 2}" stroke="${res}" stroke-width="2"/><rect x="${lx - rw / 2}" y="${ym - rh / 2}" width="${rw}" height="${rh}" fill="none" stroke="${res}" stroke-width="2.5"/><line x1="${lx}" y1="${ym + rh / 2}" x2="${lx}" y2="${ny + step - 0.32 * fs}" stroke="${res}" stroke-width="2"/>`;
      g += `<text x="${tx}" y="${ym - 0.2 * fs}" fill="${res}">R<tspan font-size="${0.75 * fs}" dy="3">th ${esc({ jc: "junction-case", solder: "solder joint", pcb: "PCB", exit: fixed ? "board-cold plate" : "board-ambient" }[el_.key])}</tspan></text>`;
      g += `<text x="${tx}" y="${ym + 1.1 * fs}" fill="${ink}" font-weight="600">${fmt(Math.abs(el_.R) < 5e-4 ? 0 : el_.R, 2)} K/W</text>`;
    }
  });
  const gy = top + n * step;
  const gg = gy + 1.8 * fs;      // ground symbol, below the ambient label
  g += `<line x1="${lx - 1.4 * fs}" y1="${gg}" x2="${lx + 1.4 * fs}" y2="${gg}" stroke="${res}" stroke-width="2.5"/><line x1="${lx - 0.8 * fs}" y1="${gg + 0.5 * fs}" x2="${lx + 0.8 * fs}" y2="${gg + 0.5 * fs}" stroke="${res}" stroke-width="2"/><line x1="${lx}" y1="${gy + 0.32 * fs}" x2="${lx}" y2="${gg}" stroke="${res}" stroke-width="2"/>`;
  if (e.parallel) {     // the part's own surface to ambient, beside the ladder
    const px = W - 2 * fs, ym = top + (n - 0.5) * step;
    g += `<path d="M${lx} ${top - 1.3 * fs} H${px} V${ym - rh / 2}" fill="none" stroke="${res}" stroke-width="2" stroke-dasharray="5 3"/><rect x="${px - rw / 2}" y="${ym - rh / 2}" width="${rw}" height="${rh}" fill="none" stroke="${res}" stroke-width="2.5"/><path d="M${px} ${ym + rh / 2} V${gg} H${lx + 1.4 * fs}" fill="none" stroke="${res}" stroke-width="2" stroke-dasharray="5 3"/>`;
    g += `<text x="${px - rw}" y="${ym - 1.2 * fs}" text-anchor="end" fill="${res}">via the part's</text><text x="${px - rw}" y="${ym}" text-anchor="end" fill="${res}">surface → air</text>` +
      `<text x="${px - rw}" y="${ym + 1.3 * fs}" text-anchor="end" fill="${ink}" font-weight="600">${fmt(e.parallel.R, 1)} K/W</text><text x="${px - rw}" y="${ym + 2.5 * fs}" text-anchor="end" fill="${mut}">${fmt(100 * e.Q_top_share, 0)} % of the heat</text>`;
  }
  const oth = Object.entries(x.from_others_K || {});
  if (oth.length) {      // coupling into the shared board
    const k = nodes.findIndex((nd) => nd.key === "solder") >= 0 ? nodes.findIndex((nd) => nd.key === "solder") : 1, ny = top + k * step;
    const tot = oth.reduce((a, [, v]) => a + v, 0);
    g += `<line x1="${W - 1.5 * fs}" y1="${ny + 1.6 * fs}" x2="${lx + 0.4 * fs}" y2="${ny + 1.6 * fs}" stroke="${acc}" stroke-width="1.5" marker-end="url(#netArr)"/>` +
      `<text x="${W - 1.5 * fs}" y="${ny + 3.0 * fs}" text-anchor="end" fill="${acc}">+${fmt(tot, 2)} K from ${oth.map(([k_]) => esc(k_)).join(", ")}</text>` +
      `<text x="${W - 1.5 * fs}" y="${ny + 4.2 * fs}" text-anchor="end" fill="${mut}" font-size="${0.85 * fs}">at the case's powers</text>`;
    g = g.replace("<svg ", `<svg `) + `<defs><marker id="netArr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="${acc}"/></marker></defs>`;
  }
  el.innerHTML = g + "</svg>";
}

// ---------------------------------------------------------------- profiles
function cardProfile() {
  const r = AN.data?.results?.profile;
  if (r && r.lines && !AN.lines.length) AN.lines = r.lines.map(({ kind, a, b, axis, pos }) => ({ kind, a, b, axis, pos }));
  anaShell("profile", `<div class="row tight"><button id="prDraw" class="${AN.drawing ? "primary" : ""}">${AN.drawing ? "Drawing: click two points on the map" : "Draw a line"}</button>
    <button id="prClear">Clear lines</button><button id="prCsv" ${r ? "" : "disabled"}>CSV</button>
    <span class="hint">${AN.lines.length} line(s) · works on the Top, Bottom and Cross-section views</span></div>
    <div id="prChart"></div>`);
  $("#prDraw").onclick = () => {
    if (S.view === "3d") { alert("Switch the map to Top, Bottom or Cross-section first."); return; }
    AN.drawing = !AN.drawing; AN.pending = null; cardProfile(); drawMap();
  };
  $("#prClear").onclick = () => { AN.lines = []; AN.pending = null; AN.data.results.profile = null; cardProfile(); drawMap(); };
  if (r && r.lines.length) {
    const ser = r.lines.map((ln, n) => ({ name: `line ${n + 1} (${ln.kind === "section" ? "section" : ln.kind})`, x: ln.dist, y: ln.T }));
    Charts.line($("#prChart"), ser, { xlabel: "distance along the line, mm", ylabel: "°C", yunit: "°C" });
    $("#prCsv").onclick = () => {
      const n = Math.max(...r.lines.map((l) => l.dist.length));
      Charts.csv(`profiles_${AN.case}.csv`, r.lines.flatMap((_, k) => [`line${k + 1}_mm`, `line${k + 1}_C`]),
        [...Array(n).keys()].map((i) => r.lines.flatMap((l) => [l.dist[i], l.T[i]])));
    };
  }
}
async function profileRun() {
  try { const r = await api("analysis", { project_path: S.path, case: AN.case, kind: "profile", lines: AN.lines });
    AN.data.results.profile = r; } catch (e) { alert(e.message); return; }
  renderAnaButtons(); cardProfile(); drawMap();
}
function mapClick(ev) {
  if (AN.open !== "profile" || !AN.drawing || !S.mapXf || S.view === "3d") return;
  const X = S.mapXf, r = $("#map").getBoundingClientRect();
  const px = ((ev.clientX - r.left) * X.dpr - X.ox) / X.s, py = ((ev.clientY - r.top) * X.dpr - X.oy) / X.s;
  const pt = S.view === "slice" ? [px, -py / X.zs] : [px, py];
  if (!AN.pending) { AN.pending = pt; drawMap(); return; }
  const ln = S.view === "slice" ? { kind: "section", axis: S.sliceAx, pos: S.viewData.pos, a: AN.pending, b: pt } : { kind: S.view, a: AN.pending, b: pt };
  AN.lines.push(ln); AN.pending = null; AN.drawing = false;
  profileRun();
}

// drawn on top of the map by drawMap
function anaOverlay(ctx, X) {
  const P = (p) => (S.view === "slice" ? [X.ox + p[0] * X.s, X.oy - p[1] * X.zs * X.s] : [X.ox + p[0] * X.s, X.oy + p[1] * X.s]);
  if (AN.open === "profile") {
    AN.lines.forEach((ln, k) => {
      const here = S.view === "slice" ? ln.kind === "section" && ln.axis === S.sliceAx && Math.abs((ln.pos ?? 0) - (S.viewData?.pos ?? 0)) < 1e-6 : ln.kind === S.view;
      if (!here) return;
      const a = P(ln.a), b = P(ln.b);
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 5 * X.dpr; ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
      ctx.strokeStyle = Charts.cat(k); ctx.lineWidth = 2.5 * X.dpr; ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
      ctx.fillStyle = Charts.cat(k); ctx.font = `${0.85 * remPx() * X.dpr}px system-ui`; ctx.fillText(String(k + 1), b[0] + 5 * X.dpr, b[1] - 5 * X.dpr);
    });
    if (AN.pending) { const a = P(AN.pending); ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(a[0], a[1], 5 * X.dpr, 0, 7); ctx.fill(); }
  }
  if (AN.open === "components" && AN.hlPart && S.view === AN.hlPart.side) {
    ctx.strokeStyle = "#22d3ee"; ctx.lineWidth = 3 * X.dpr; ctx.beginPath();
    AN.hlPart.outline.forEach((p, i) => (i ? ctx.lineTo(...P(p)) : ctx.moveTo(...P(p)))); ctx.closePath(); ctx.stroke();
  }
}

// ---------------------------------------------------------------- components
function cardComponents() {
  const r = AN.data?.results?.components;
  AN.thr = AN.thr ?? (S.result ? Math.round(S.result.T_ref_C + 0.6 * (Math.max(...S.result.sources.map((s) => s.T_max_C)) - S.result.T_ref_C)) : 50);
  anaShell("components", `<div class="row tight"><button class="primary anaRun">${r ? "Run again" : "Run"}</button>
    <label>flag parts above <input type="number" id="cmThr" step="1" value="${AN.thr}" style="width:5em"> °C</label>
    <button id="cmCsv" ${r ? "" : "disabled"}>CSV</button><span class="hint">${anaWhen(r)}</span></div>
    ${r ? `<div class="two"><div><div class="tablewrap"><table class="data" id="cmTable"></table></div>
      <p class="hint">Parts other than the heat sources are not modelled (no body): their value is the board surface under them, which is what their pads and leads sit on. Click a row to show the part on the map.</p></div>
      <div><h3>Board area by temperature</h3><div class="seg" id="cmSide"><button data-s="top" class="on">Top</button><button data-s="bottom">Bottom</button></div><div id="cmHist"></div><p class="hint" id="cmAbove"></p></div></div>` : ""}`);
  $(".anaRun").onclick = async () => {
    $(".anaRun").disabled = true; $(".anaRun").textContent = "Working…";
    try { AN.data.results.components = await api("analysis", { project_path: S.path, case: AN.case, kind: "components" }); } catch (e) { alert(e.message); }
    renderAnaButtons(); cardComponents();
  };
  if (!r) return;
  AN.cmSort = AN.cmSort || ["T_max_C", -1];
  const side0 = AN.cmSide || "top";
  const table = () => {
    const [key, dir] = AN.cmSort;
    const rows = r.parts.filter((p) => p.T_max_C !== undefined).sort((a, b) => (a[key] > b[key] ? 1 : a[key] < b[key] ? -1 : 0) * dir);
    const H = [["ref", "Ref"], ["value", "Value"], ["side", "Side"], ["T_max_C", "Tmax °C"], ["T_mean_C", "Mean °C"]];
    $("#cmTable").innerHTML = `<tr>${H.map(([k, t]) => `<th data-k="${k}" class="sortable">${t}${k === key ? (dir > 0 ? " ▲" : " ▼") : ""}</th>`).join("")}</tr>` +
      rows.map((p) => `<tr data-ref="${esc(p.ref)}" class="${p.T_max_C > AN.thr ? "hot" : ""} ${AN.hlPart?.ref === p.ref ? "sel" : ""}"><td>${esc(p.ref)}${p.source ? ' <span class="pill">source</span>' : ""}</td><td>${esc(p.value)}</td><td>${p.side}</td><td><b>${fmt(p.T_max_C, 2)}</b></td><td>${fmt(p.T_mean_C, 2)}</td></tr>`).join("");
    $$("#cmTable th.sortable").forEach((th) => (th.onclick = () => { AN.cmSort = [th.dataset.k, AN.cmSort[0] === th.dataset.k ? -AN.cmSort[1] : -1]; table(); }));
    $$("#cmTable tr[data-ref]").forEach((tr) => (tr.onclick = () => {
      const p = r.parts.find((x) => x.ref === tr.dataset.ref);
      AN.hlPart = p; if (S.view !== p.side) $(`#viewSeg button[data-view="${p.side}"]`).click(); else drawMap(); table();
    }));
  };
  const hist = (side) => {
    AN.cmSide = side;
    $$("#cmSide button").forEach((b) => b.classList.toggle("on", b.dataset.s === side));
    const h = r.hist[side]; if (!h) { $("#cmHist").innerHTML = `<p class="hint">No ${side} surface.</p>`; return; }
    const cats = h.area_mm2.map((_, i) => fmt((h.edges[i] + h.edges[i + 1]) / 2, 1));
    Charts.bars($("#cmHist"), cats, [{ name: "area", values: h.area_mm2 }], { ylabel: "board area, mm² (bins in °C)", unit: "mm²", digits: 1 });
    let a = 0; for (let i = 0; i < h.T_sorted.length; i++) { if (h.T_sorted[i] > AN.thr) a = h.A_cum[i]; else break; }
    $("#cmAbove").textContent = `${fmt(a, 0)} mm² of the board's ${side} surface (${fmt(100 * a / h.total_mm2, 1)} %) is above ${AN.thr} °C.`;
  };
  $("#cmThr").onchange = (e) => { AN.thr = parseFloat(e.target.value) || 0; table(); hist(AN.cmSide || "top"); };
  $$("#cmSide button").forEach((b) => (b.onclick = () => hist(b.dataset.s)));
  $("#cmCsv").onclick = () => Charts.csv(`components_${AN.case}.csv`, ["ref", "value", "footprint", "side", "x_mm", "y_mm", "Tmax_C", "Tmean_C", "heat_source"],
    r.parts.map((p) => [p.ref, p.value, p.footprint, p.side, p.x, p.y, p.T_max_C, p.T_mean_C, p.source ? "yes" : ""]));
  table(); hist(side0);
}

// ---------------------------------------------------------------- compare
function cardCompare() {
  const others = (AN.data?.cases || []).filter((c) => c !== AN.case);
  const r = AN.compare;
  anaShell("compare", others.length ? `<div class="row tight"><label>against <select id="coOther">${others.map((c) => `<option ${r?.other === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></label>
    <button class="primary anaRun">Compare</button>
    ${r ? `<label class="chk"><input type="checkbox" id="coMap" ${S.diffMaps ? "checked" : ""}> show the difference on the map (${esc(r.other)} − ${esc(r.case)})</label>` : ""}</div>
    ${r ? `<div class="two"><div><table class="data" id="coTable"></table>
      <p class="hint">${r.same_mesh ? "Same mesh: the difference is node by node." : "Different meshes: the other case is interpolated onto this one's nodes."} Difference on the board: ${fmt(r.d_min, 2)} to ${fmt(r.d_max, 2)} K.</p></div>
      <div id="coChart"></div></div>` : ""}` : `<p class="hint">Solve another case first (Solve step, another case name): e.g. with other powers, materials or boundaries.</p>`);
  if (!others.length) return;
  $(".anaRun").onclick = async () => {
    $(".anaRun").disabled = true; $(".anaRun").textContent = "Working…";
    try { AN.compare = await api("analysis", { project_path: S.path, case: AN.case, kind: "compare", other: $("#coOther").value }); }
    catch (e) { alert(e.message); }
    S.diffMaps = AN.compare ? AN.compare.maps : null;
    renderAnaButtons(); cardCompare(); if (S.view === "slice" || S.view === "3d") $('#viewSeg button[data-view="top"]').click(); else drawMap();
  };
  if (!r) return;
  $("#coMap").onchange = (e) => { S.diffMaps = e.target.checked ? r.maps : null; drawMap(); };
  $("#coTable").innerHTML = `<tr><th>Source</th><th>${esc(r.case)} °C</th><th>${esc(r.other)} °C</th><th>Δ K</th></tr>` +
    r.sources.map((s) => `<tr><td>${esc(s.ref)}</td><td>${fmt(s.A_T_max_C, 2)}</td><td>${fmt(s.B_T_max_C, 2)}</td><td><b>${s.diff_K === null ? "–" : (s.diff_K >= 0 ? "+" : "") + fmt(s.diff_K, 2)}</b></td></tr>`).join("");
  const rows = r.sources.filter((s) => s.A_T_max_C !== null && s.B_T_max_C !== null);
  Charts.bars($("#coChart"), rows.map((s) => s.ref), [{ name: r.case, values: rows.map((s) => s.A_T_max_C) }, { name: r.other, values: rows.map((s) => s.B_T_max_C) }],
    { ylabel: "Tmax °C", unit: "°C", digits: 2, base: Math.floor(Math.min(...rows.map((s) => Math.min(s.A_T_max_C, s.B_T_max_C))) - 1) });
}

// ---------------------------------------------------------------- sweep
function cardSweep() {
  const r = AN.data?.results?.sweep;
  if (!r) { anaShell("sweep", studyRow("sweep", r)); wireStudyRow(); return; }
  const par = r.param;
  const coupling = AN.data?.results?.coupling && !AN.data.results.coupling.stale;
  anaShell("sweep", studyRow("sweep", r, `<button id="swCsv">CSV</button>` +
      (par.id.startsWith("power:") && coupling ? `<button id="swPredict" title="linear: uses the coupling matrix, no solves">Predict from the coupling matrix</button>` : "")) +
    `<p class="hint">${esc(par.label)}: ${r.rows.map((x) => +x.value.toPrecision(6)).join(", ")} ${esc(par.unit)} (the case: ${+par.value.toPrecision(6)}); ${r.rows.length} solve(s) in ${fmt(r.seconds, 0)} s.</p>
    <div id="swChart"></div><table class="data" id="swTable"></table>`);
  wireStudyRow();
  const show = (rows, predicted) => {
    const refs = Object.keys(rows[0].T_max_C);
    Charts.line($("#swChart"), refs.map((ref) => ({ name: ref, x: rows.map((x) => x.value), y: rows.map((x) => x.T_max_C[ref]) })),
      { xlabel: `${par.label} (${par.unit})`, ylabel: "Tmax °C", yunit: "°C", points: true, marks: [{ x: par.value, label: "case" }] });
    $("#swTable").innerHTML = `<tr><th>${esc(par.label)} ${esc(par.unit)}</th>${refs.map((x) => `<th>${esc(x)} °C</th>`).join("")}</tr>` +
      rows.map((x) => `<tr><td>${+x.value.toPrecision(6)}</td>${refs.map((ref) => `<td>${fmt(x.T_max_C[ref], 2)}</td>`).join("")}</tr>`).join("") +
      (predicted ? `<tr><td colspan="${refs.length + 1}" class="hint">predicted from the coupling matrix (no solves)</td></tr>` : "");
    $("#swCsv").onclick = () => Charts.csv(`sweep_${AN.case}.csv`, [`${par.label} (${par.unit})`, ...refs.map((x) => `${x}_Tmax_C`)], rows.map((x) => [x.value, ...refs.map((ref) => x.T_max_C[ref])]));
  };
  if ($("#swPredict")) $("#swPredict").onclick = async () => {
    const ref = par.id.slice(6), base = AN.data.results.coupling.powers, rows = [];
    for (const x of r.rows) {
      const w = await api("analysis", { project_path: S.path, case: AN.case, kind: "whatif", powers: { ...base, [ref]: x.value } });
      rows.push({ value: x.value, T_max_C: Object.fromEntries(w.sources.map((q) => [q.ref, q.T_max_C])) });
    }
    show(rows, true);
  };
  show(r.rows, false);
}

// ---------------------------------------------------------------- heat paths
function cardHeatpaths() {
  const r = AN.data?.results?.heatpaths;
  anaShell("heatpaths", `<div class="row tight"><button class="primary anaRun">${r ? "Run again" : "Run"}</button><span class="hint">${anaWhen(r)}</span></div>
    ${r ? `<div class="two"><div><h3>Heat flowing down through each layer, W</h3><div id="hpChart"></div>
      <p class="hint">The average over 10 planes through each layer of the heat crossing them (exact for this mesh's field; the total matched the heat crossing within 0.05 % on the 4-layer buck DC-DC board). Heat flowing up is negative.</p></div>
      <div><h3>Where it leaves</h3><table class="data" id="hpOut"></table></div></div>` : ""}`);
  $(".anaRun").onclick = async () => {
    $(".anaRun").disabled = true; $(".anaRun").textContent = "Working…";
    try { AN.data.results.heatpaths = await api("analysis", { project_path: S.path, case: AN.case, kind: "heatpaths" }); } catch (e) { alert(e.message); }
    renderAnaButtons(); cardHeatpaths();
  };
  if (!r) return;
  const cats = [...new Set(r.layers.flatMap((l) => Object.keys(l.by)))].sort();
  Charts.bars($("#hpChart"), r.layers.map((l) => l.name), cats.map((c) => ({ name: c, values: r.layers.map((l) => l.by[c] ?? 0) })),
    { horizontal: true, stacked: true, ylabel: `W (power in ${fmt(r.power_in_W, 3)} W)`, unit: "W", digits: 3 });
  $("#hpOut").innerHTML = `<tr><th>Boundary</th><th>Heat out W</th><th>Share</th></tr>` +
    r.boundaries.map((b) => `<tr><td>${esc(b.name)}</td><td>${fmt(b.heat_out_W, 3)}</td><td>${fmt(100 * b.heat_out_W / (r.power_in_W || 1), 1)} %</td></tr>`).join("") +
    `<tr><th colspan="3">by surface</th></tr>` + Object.entries(r.surfaces).sort((a, b) => b[1] - a[1]).map(([g, w]) => `<tr><td>${esc(g)}</td><td>${fmt(w, 3)}</td><td>${fmt(100 * w / (r.power_in_W || 1), 1)} %</td></tr>`).join("") +
    r.layers.map((l) => `<tr><td colspan="3" class="hint">${esc(l.name)}: ${fmt(l.down_W, 3)} W down, ${Object.entries(l.by).map(([k, v]) => `${esc(k)} ${fmt(100 * v / (l.down_W || 1), 0)} %`).join(", ")}</td></tr>`).join("");
}

// ---------------------------------------------------------------- report
function cardReport() {
  const ok = AN.data?.matplotlib, rep = AN.data?.results?.report;
  const url = (n) => "/api/report_file?" + new URLSearchParams({ project: S.path, case: AN.case, name: n });
  anaShell("report", (ok ? `<div class="row tight"><button class="primary anaRun">${rep ? "Export again" : "Export report"}</button>
      <span class="hint">writes <code>thermal_sim/${esc(AN.case)}/report/</code>${rep ? " · " + anaWhen(rep) : ""}</span></div>${jobBox}`
    : `<p class="warn">matplotlib is not installed for the Python running this tool. Install it with <code>python -m pip install matplotlib</code> (the same Python), then reload this page.</p>`) +
    (rep ? `<div class="row tight">${rep.files.filter((f) => f.endsWith(".pdf")).map((f) => `<a href="${url(f)}" target="_blank" rel="noopener">${esc(f)}</a>`).join(" ")}</div>
      <div class="thumbs">${rep.files.filter((f) => f.endsWith(".png")).map((f) => `<a href="${url(f)}" target="_blank" rel="noopener" title="${esc(f)}"><img src="${url(f)}&t=${rep.created}" alt="${esc(f)}"></a>`).join("")}</div>` : ""));
  if (ok) $(".anaRun").onclick = () => anaStart("report-pdf");
}

$("#map").addEventListener("click", mapClick);
