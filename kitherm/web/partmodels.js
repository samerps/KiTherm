"use strict";
// Step "Part models" (internal step 9): use a heat source's STEP model,
// solid by solid. Shares globals with app.js (S, $, $$, api, esc, fmt, ...).

const ROLE_LABEL = { source: "makes heat", conductor: "carries heat", ignore: "left out" };
S.pmBlobs = {};          // cache name -> {rows: [{id, pos, idx}], bbox}
S.pmInfo = {};           // ref -> last part_info answer
S.pmView = "part"; S.pmColour = "role";

// ---- solid colours: one per group of the solids table, the same in the
// table's swatch and in 3D. "role": a distinct colour per group, in table
// order (solids left out stay faint grey); "model": the STEP model's colours.
const PM_DISTINCT = ["#4e9be6", "#e6c34e", "#d45fa0", "#5ec86a", "#9b7be6", "#e67f4e", "#4ec2e6", "#c8c8c8",
  "#e6574e", "#a3d65c", "#6f7fe6", "#e6a0c8"];
function pmHex(rgb) { return "#" + rgb.map((v) => Math.round(v).toString(16).padStart(2, "0")).join(""); }
function pmSolidColours(rows, mode = S.pmColour) {
  const out = {};
  let k = 0;
  for (const g of pmGroups(rows)) {
    const r = g.members[0];
    const c = mode === "model" ? pmHex(r.rgb || [150, 150, 150])
      : r.role === "ignore" ? "#94a3b8" : PM_DISTINCT[k++ % PM_DISTINCT.length];
    for (const m of g.members) out[m.id] = c;
  }
  return out;
}
// explode layers: the solids of one table group move together
function pmLayers(rows) {
  const out = {};
  pmGroups(rows).forEach((g, i) => { for (const m of g.members) out[m.id] = i; });
  return out;
}

function pmSources() { return S.proj.sources; }
function pmCur() { return pmSources().find((s) => s.ref === S.pmRef) || null; }
function pmTotal(bm) { return (bm?.solids || []).filter((r) => r.role === "source").reduce((a, r) => a + (+r.power || 0), 0); }
function pmActive(s) { return !!(s.body_model && s.body_model.enabled !== false && (s.body_model.solids || []).length); }
function pmStatus(s) {
  const bm = s.body_model;
  if (!bm || bm.enabled === false) return ["box", "box"];
  if (!(bm.solids || []).length) return ["todo", "not set up"];
  const info = S.pmInfo[s.ref];
  if (info && info.ok && (info.key !== bm.key || info.rows.some((r) => !bm.solids.find((x) => x.id === r.id)))) return ["review", "needs review"];
  return ["ok", `3D model · ${fmt(pmTotal(bm), 3)} W`];
}
function pmSync(s) {               // the source's power = sum over its heat-making solids
  if (pmActive(s)) {
    const t = +pmTotal(s.body_model).toFixed(6);
    if (t > 0) (S.pmPower = S.pmPower || {})[s.ref] = t;   // remembered in the page (not saved): a new heat source gets it back
    s.power = t;
  }
}

// ---- data from the server
async function pmLoad(ref, { file, split } = {}) {
  const s = pmSources().find((x) => x.ref === ref);
  const bm = s?.body_model || {};
  const q = { project: S.path, ref, file: file ?? bm.file ?? "", split: JSON.stringify(split ?? bm.split ?? {}) };
  const info = await api("part_info", undefined, q);
  S.pmInfo[ref] = info;
  if (info.ok && !S.pmBlobs[info.cache]) S.pmBlobs[info.cache] = await pmBlob(info.cache);
  return info;
}
async function pmBlob(cache) {
  const r = await fetch("/api/part_mesh?" + new URLSearchParams({ cache }));
  if (!r.ok) throw new Error((await r.json()).error || r.statusText);
  const buf = await r.arrayBuffer();
  const hl = new DataView(buf).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
  let off = 4 + hl;
  const rows = head.rows.map((h) => {
    const pos = new Float32Array(buf, off, h.npts * 3); off += h.npts * 12;
    const idx = new Uint32Array(buf, off, h.ntri * 3); off += h.ntri * 12;
    return { id: h.id, pos, idx };
  });
  return { rows, bbox: head.bbox };
}
// for the board 3D views: ref -> {T, sgn, lift, rows: [{id, pos, idx, rgb, role}]}
function pmBoardParts() {
  const m = new Map();
  let moved = false;
  for (const s of pmSources()) {
    if (!pmActive(s)) continue;
    const info = S.pmInfo[s.ref];
    const blob = info && info.ok && S.pmBlobs[info.cache];
    if (!blob) continue;
    moved = pmBodyFromModel(s, info) || moved;
    const role = Object.fromEntries(s.body_model.solids.map((r) => [r.id, r.role]));
    const cols = pmSolidColours(s.body_model.solids);
    m.set(s.ref, { T: info.place, sgn: info.side === "bottom" ? -1 : 1, lift: +s.attach.t || 0,
      rows: blob.rows.map((b) => ({ ...b, rgb: info.rows.find((r) => r.id === b.id)?.rgb || [150, 150, 150], role: role[b.id] || "ignore", hex: cols[b.id] })) });
  }
  if (moved) changed();       // saves; the next draw finds nothing to change
  return m;
}
let pmPending = null;
function pmEnsureBoardParts(redraw) {     // load missing models in the background, then redraw
  const need = pmSources().filter((s) => pmActive(s) && !(S.pmInfo[s.ref]?.ok && S.pmBlobs[S.pmInfo[s.ref].cache]));
  if (!need.length || pmPending) return;
  pmPending = Promise.all(need.map((s) => pmLoad(s.ref).then((info) => { if (info.ok && pmBodyFromModel(s, info)) changed(); })
    .catch(() => null))).then(() => { pmPending = null; redraw(); });
}

// ---- solids <-> project
function pmDefaultSplit(info) {
  const split = {};
  for (const [i, cols] of Object.entries(info.solids || {})) {
    if (cols.length < 2) continue;
    const total = cols.reduce((a, c) => a + c.area, 0);
    const pick = cols.slice(1).filter((c) => c.area / total > 0.05).map((c) => c.hex);   // [0] is the dominant colour
    if (pick.length) split[i] = pick;
  }
  return split;
}
function pmMerge(s, info) {
  // rows from the file; keep what the user set for ids already known
  const bm = s.body_model;
  const old = Object.fromEntries((bm.solids || []).map((r) => [r.id, r]));
  bm.solids = info.rows.map((r) => {
    const o = old[r.id], sg = info.suggest[r.id] || { role: "conductor", material: "Copper" };
    const base = o || { role: sg.role, material: sg.material || "", k: sg.material ? S.data.materials[sg.material] : 1, power: 0 };
    return { id: r.id, name: r.name, rgb: r.rgb, volume_mm3: +r.volume.toFixed(4), role: base.role, material: base.material,
      k: base.k ?? (S.data.materials[base.material] || 1), power: base.power || 0 };
  });
  if (!(bm.solids.some((r) => r.role === "source" && r.power > 0))) pmSplitPower(bm.solids.filter((r) => r.role === "source"), +s.power || 1);
  bm.key = info.key; bm.path = info.path; bm.split = info.split || {};
  pmBodyFromModel(s, info);
  pmSync(s);
}
// share a power among heat-making solids in proportion to their volume
function pmSplitPower(src, total) {
  const v = src.reduce((a, r) => a + (+r.volume_mm3 || 0), 0);
  src.forEach((r) => (r.power = +(total * (v > 0 ? (+r.volume_mm3 || 0) / v : 1 / src.length)).toFixed(4)));
}
// the part's power when nothing carries it yet (it is synced to 0 then)
function pmPartPower(s) { return pmTotal(s.body_model) || +s.power || +(S.pmPower || {})[s.ref] || 1; }
// the outline follows the model (a footprint without courtyard or fab drawing
// otherwise keeps a body guessed from its pads); true if it changed
function pmBodyFromModel(s, info) {
  const b = info?.box;
  if (!b || !(b.w > 0 && b.h > 0)) return false;
  const nb = { w: +b.w.toFixed(4), h: +b.h.toFixed(4), cx: +b.cx.toFixed(4), cy: +b.cy.toFixed(4), t: +b.t.toFixed(4) };
  if (Object.keys(nb).every((k) => Math.abs((+s.body[k] || 0) - nb[k]) < 1e-3)) return false;
  Object.assign(s.body, nb);
  return true;
}
async function pmEnable(s) {
  s.body_model = s.body_model || { enabled: true, file: "", split: {}, solids: [] };
  s.body_model.enabled = true;
  if (!(+s.attach.t > 0)) s.attach = { t: 0.05, k: 58.0 };
  s.contact = "pads";
  if (!(s.body_model.solids || []).length) {
    pmBusy(`Reading the 3D model of ${s.ref}…`);
    try {
      let info = await pmLoad(s.ref, { split: s.body_model.split });
      if (info.ok && !Object.keys(s.body_model.split || {}).length) {
        const sp = pmDefaultSplit(info);
        if (Object.keys(sp).length) info = await pmLoad(s.ref, { split: sp });
      }
      if (info.ok) pmMerge(s, info);
    } catch (e) { $("#pmNote").textContent = e.message; }
  }
  changed();
}

// ---- render
function renderStep9() {
  const src = pmSources();
  if (!src.length) {
    $("#pmList").innerHTML = `<p class="hint">No heat sources yet: pick them in step 2.</p>`;
    $("#pmMain").classList.add("hidden");
    return;
  }
  $("#pmMain").classList.remove("hidden");
  if (!pmCur()) S.pmRef = src[0].ref;
  $("#pmList").innerHTML = src.map((s) => {
    const f = fpByRef(s.ref) || {};
    const [cls, txt] = pmStatus(s);
    return `<button class="pmitem${s.ref === S.pmRef ? " on" : ""}" data-ref="${esc(s.ref)}"><b>${esc(s.ref)}</b><span class="hint">${esc(f.value || "")}</span><span class="pmst ${cls}">${esc(txt)}</span></button>`;
  }).join("");
  $$("#pmList .pmitem").forEach((b) => (b.onclick = () => { S.pmRef = b.dataset.ref; renderStep9(); }));
  const i = src.indexOf(pmCur());
  $("#pmPrev").disabled = i <= 0; $("#pmNext").disabled = i >= src.length - 1;
  pmRenderPart();
}
function pmBusy(msg) { $("#pmNote").innerHTML = `<span class="spin"></span> ${esc(msg)}`; }
async function pmRenderPart() {
  const s = pmCur(); if (!s) return;
  const f = fpByRef(s.ref) || { value: "", lib: "", side: "" };
  $("#pmRef").textContent = s.ref;
  $("#pmDesc").textContent = `${f.value} · ${f.lib} · ${f.side}`;
  const on = s.body_model && s.body_model.enabled !== false;
  $$("#pmMode button").forEach((b) => b.classList.toggle("on", (b.dataset.m === "step") === !!on));
  $$("#pmStep, #pmMain .pmstep").forEach((e) => e.classList.toggle("hidden", !on));
  $("#pmBox").innerHTML = on ? "" : `This part is a box ${fmt(s.body.w, 2)} × ${fmt(s.body.h, 2)} × ${fmt(s.body.t, 2)} mm (k ${s.body.k} W/mK, ${fmt(s.power, 3)} W), set in step 2. Choose <b>3D model</b> to build it from its STEP model instead.`;
  if (!on) { viewers.v3dPart?.dispose(); delete viewers.v3dPart; return; }
  const bm = s.body_model;
  $("#pmFile").value = bm.file || "";
  $("#pmSolderT").value = s.attach.t; $("#pmSolderK").value = s.attach.k;
  $("#pmSolderMat").innerHTML = matOptions(s.attach.k);
  $("#pmMesh").value = bm.mesh_size || "";
  $("#pmFill").value = bm.fill_gap ?? 0.2;
  let info = S.pmInfo[s.ref];
  if (!info || (info.ok && JSON.stringify(info.split || {}) !== JSON.stringify(bm.split || {}))) {
    pmBusy(`Reading the 3D model of ${s.ref}… (the first time takes a few seconds)`);
    try { info = await pmLoad(s.ref); } catch (e) { $("#pmNote").textContent = e.message; return; }
    if (pmCur() !== s) return;
  }
  if (!info.ok) {
    $("#pmNote").innerHTML = `<b>No STEP model:</b> ${esc(info.note)}`;
    $("#pmTable").innerHTML = ""; $("#pmSplit").innerHTML = ""; $("#pmTotal").textContent = "";
    viewers.v3dPart?.dispose(); delete viewers.v3dPart;
    return;
  }
  if (!(bm.solids || []).length) pmMerge(s, info);
  else if (pmBodyFromModel(s, info)) changed();
  const [cls] = pmStatus(s);
  $("#pmNote").innerHTML = `${esc(info.file.split(/[\\/]/).pop())} · ${info.rows.length} solid group${info.rows.length > 1 ? "s" : ""}` +
    (info.path && info.path !== info.file ? ` · from <code>${esc(info.path)}</code>` : "") +
    (cls === "review" ? ` · <b class="warn">the model file changed since this part was set up: check the table</b> <button id="pmAccept">Done reviewing</button>` : "");
  const acc = $("#pmAccept"); if (acc) acc.onclick = () => { pmMerge(s, info); changed(); renderStep9(); };
  pmRenderPads(s, info);
  pmRenderSplit(s, info);
  pmRenderDie(s, info);
  pmRenderTable(s, info);
  pmDraw(true);
}
function pmRenderPads(s, info) {
  // pads the solder cannot reach: say why, and whether "fill gaps" closes it
  const fill = s.body_model.fill_gap ?? 0.2;
  const reach = 2 * (+s.attach.t || 0);
  const bad = (info.pads || []).filter((p) => !p.contact);
  if (!bad.length) { $("#pmPads").innerHTML = (info.pads || []).length ? `<p class="hint">All ${info.pads.length} pads touch the model through the solder.</p>` : ""; return; }
  const um = (v) => `${Math.round(v * 1000)} µm`;
  const items = bad.map((p) => {
    const what = p.gap_mm === null ? "nothing of the model is above it" : `the lowest solid above it (${esc(p.solid)}) is ${um(p.gap_mm)} above the board`;
    const closes = p.gap_mm !== null && fill > 0 && p.gap_mm <= reach + fill;
    return `<li>Pad ${esc(p.pad || "?")} (${fmt(p.w, 2)} × ${fmt(p.h, 2)} mm): ${what}; the solder reaches ${um(reach)}. ` +
      (closes ? `<b>Filled</b>: the solder rises to meet it (fill gaps up to ${fmt(fill, 2)} mm).` : `<b class="warn">No contact</b>: this pad carries no heat from the part.`) + `</li>`;
  }).join("");
  const big = bad.some((p) => p.area > 1);
  $("#pmPads").innerHTML = `<p class="hint"><b class="warn">Pads without contact</b> <span class="sw" style="background:${PAD_RED}"></span>red ring in 3D: no contact <span class="sw" style="background:${PAD_AMBER}"></span>amber: the solder fills the gap</p><ul class="hint pmpads">${items}</ul>` +
    (big ? `<p class="hint">A large pad under the body is usually an <b>exposed (thermal) pad</b>. If the footprint has one but the 3D model does not (a model without "1EP" / "EP…" in its name, whose body stands off the board), the real package's pad is missing from the model. Either pick a STEP model with the exposed pad (STEP file field above; split it by colour so the pad becomes its own solid), or let the solder fill the gap: that joins the pad to the body, an approximation of the exposed pad.</p>` : "");
}
function pmRenderSplit(s, info) {
  const blocks = Object.entries(info.solids || {}).filter(([, c]) => c.length > 1);
  const split = s.body_model.split || {};
  const splitIds = Object.keys(split).filter((k) => k !== "die");      // "die": the added die, not a colour split
  if (!blocks.length && !splitIds.length) { $("#pmSplit").innerHTML = ""; return; }
  // solids already split are not in info.solids; show their chosen colours so they can be un-split
  const name = (i) => info.rows.find((r) => String(r.src_solid) === String(i))?.name || `solid ${i}`;
  let h = `<h3>Split by colour</h3><p class="hint">This model has solids whose faces have several colours (KiCad library models are one solid: a dark body with silver leads). Tick a colour to make the parts of that colour a separate solid group.</p>`;
  for (const [i, cols] of blocks) {
    const total = cols.reduce((a, c) => a + c.area, 0);
    h += `<div class="pmsplit"><span>${esc(name(i))}:</span>` + cols.map((c, k) =>
      `<label class="chk"><input type="checkbox" data-solid="${i}" data-hex="${c.hex}" ${k === 0 ? "disabled title='the main colour stays the body'" : ""}><span class="sw" style="background:rgb(${c.rgb})"></span>${esc(c.name)} ${fmt(100 * c.area / total, 0)} %</label>`).join("") + `</div>`;
  }
  for (const i of splitIds) {
    h += `<div class="pmsplit"><span>${esc(name(i))}:</span>` + split[i].map((hex) =>
      `<label class="chk"><input type="checkbox" data-solid="${i}" data-hex="${hex}" checked><span class="sw" style="background:#${hex}"></span>split off</label>`).join("") + `</div>`;
  }
  $("#pmSplit").innerHTML = h;
  $$("#pmSplit input[data-hex]").forEach((inp) => (inp.onchange = async () => {
    const sp = JSON.parse(JSON.stringify(s.body_model.split || {}));
    const a = new Set(sp[inp.dataset.solid] || []);
    if (inp.checked) a.add(inp.dataset.hex); else a.delete(inp.dataset.hex);
    if (a.size) sp[inp.dataset.solid] = [...a]; else delete sp[inp.dataset.solid];
    pmBusy("Splitting…");
    try { const inf = await pmLoad(s.ref, { split: sp }); if (inf.ok) { pmMerge(s, inf); changed(); } } catch (e) { alert(e.message); }
    pmRenderPart();
  }));
}
// ---- a die inside the package (parts3d.add_die): split.die = {host, w, l, t, attach_t, on, z, dx, dy}
function pmRenderDie(s, info) {
  const bm = s.body_model, d = (bm.split || {}).die;
  const die = info.rows.find((r) => r.added === "die"), att = info.rows.find((r) => r.added === "attach");
  const hosts = info.rows.filter((r) => !r.added).sort((a, b) => b.volume - a.volume);
  const num = (k, v, ph, step = "0.01") => `<input type="number" step="${step}" min="0" data-die="${k}" value="${v ?? ""}" placeholder="${ph ?? "auto"}">`;
  let h = `<h3>Die inside</h3><p class="hint">KiCad's 3D models have no die, so the heat is spread through the whole package body (an effective k). A die puts the heat where it is made: a silicon block on a die attach, cut out of the package body, which then becomes moulding (0.8 W/mK). Take the die size from the datasheet if it gives it; otherwise the default (about 45 % × 40 % of the body) is an estimate.</p>
<div class="vform"><span class="vl">Die</span><span class="vc"><label class="chk"><input type="checkbox" id="pmDieOn" ${d ? "checked" : ""}> add a die inside the package</label></span>`;
  if (d && die) {
    const asz = att ? (att.bbox[5] - att.bbox[2]) : 0;
    const arow = (bm.solids || []).find((r) => r.id === "die_attach");
    h += fr("Inside", `<select data-die="host">${hosts.map((r) => `<option value="${esc(r.id)}" ${r.id === die.host ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select>`) +
      fr("Width", num("w", d.w, fmt(die.size[0], 3)) + " mm") + fr("Length", num("l", d.l, fmt(die.size[1], 3)) + " mm") +
      fr("Thickness", num("t", d.t, fmt(die.size[2], 3)) + " mm") +
      fr("Sits on", `<select data-die="on"><option value="pad" ${!d.on || d.on === "pad" ? "selected" : ""}>the exposed pad / paddle under it (auto)</option><option value="height" ${d.on === "height" ? "selected" : ""}>a height above the body's bottom</option><option value="tab" ${d.on === "tab" ? "selected" : ""}>the side of a tab standing up (TO-220, TO-247…)</option></select>`) +
      (d.on === "height" ? fr("Height", num("z", d.z, "0.1") + " mm above the body's bottom") : "") +
      (arow ? fr("Die attach", `<select id="pmDieAttMat">${pmMatOptions(arow.material)}</select>`) : "") +
      fr("Attach thickness", num("attach_t", d.attach_t !== undefined ? +(d.attach_t * 1000).toFixed(1) : "", "25", "1") + " µm") +
      (d.on === "tab" ? `<span class="vl">Centre offset</span><span class="vc"><label>along the tab ${num("dx", d.dx, "0")}</label><label>up ${num("dy", d.dy, "0")}</label> mm</span>`
        : `<span class="vl">Centre offset</span><span class="vc"><label>x ${num("dx", d.dx, "0")}</label><label>y ${num("dy", d.dy, "0")}</label> mm</span>`);
    if (d.on === "tab") h += `</div><p class="hint">On a tab standing up, the width runs along the tab, the length up it and the thickness into the moulding in front of it. The tab must be its own solid: split its colour off the body first.</p><div class="vform">`;
    h += `</div><p class="hint">Placed ${esc(die.place)}: ${fmt(die.size[0], 2)} × ${fmt(die.size[1], 2)} × ${fmt(die.size[2], 3)} mm on ${fmt(asz * 1000, 0)} µm of attach. The die and its attach are the rows <i>die (added)</i> and <i>die attach (added)</i> in the table below (material, k, power).</p>`;
  } else h += `</div>`;
  if (S.pmDieErr) h += `<p class="hint warnc">${esc(S.pmDieErr)}</p>`;
  $("#pmDie").innerHTML = h;
  $("#pmDieOn").onchange = (e) => pmSetDie(s, e.target.checked ? {} : null);
  $$("#pmDie [data-die]").forEach((inp) => (inp.onchange = () => {
    const nd = { ...(bm.split || {}).die }, k = inp.dataset.die;
    const keep = (o, ks) => Object.fromEntries(Object.entries(o).filter(([q]) => !ks.includes(q)));
    let out;
    if (k === "host") out = { ...keep(nd, ["w", "l", "t", "dx", "dy"]), host: inp.value };   // sizes follow the new host
    else if (k === "on") out = { ...keep(nd, ["w", "l", "t", "dx", "dy"]), on: inp.value };   // sizes and offsets mean other things per placement
    else if (inp.value === "") out = keep(nd, [k]);
    else out = { ...nd, [k]: k === "attach_t" ? parseFloat(inp.value) / 1000 : parseFloat(inp.value) };
    pmSetDie(s, out);
  }));
  const am = $("#pmDieAttMat");
  if (am) am.onchange = () => {
    const r = bm.solids.find((x) => x.id === "die_attach");
    if (!r || !am.value) return;
    r.material = am.value; r.k = S.data.materials[am.value]; changed(); pmRenderTable(s, info);
  };
}
// add, change or take away (nd null) the die. The die takes the heat of the
// solid it is cut from, which becomes moulding; without the die that solid
// gets its suggestion (and the heat) back.
async function pmSetDie(s, nd) {
  const bm = s.body_model, had = !!(bm.split || {}).die;
  const sp = JSON.parse(JSON.stringify(bm.split || {}));
  const rest = Object.fromEntries(Object.entries(sp).filter(([q]) => q !== "die"));
  const next = nd ? { ...rest, die: nd } : rest;
  const before = Object.fromEntries((bm.solids || []).map((r) => [r.id, { ...r }]));
  const oldHost = (S.pmInfo[s.ref]?.rows || []).find((r) => r.added === "die")?.host;
  pmBusy(nd ? "Placing the die…" : "Taking the die out…");
  let inf;
  try { inf = await pmLoad(s.ref, { split: next }); } catch (e) { S.pmDieErr = e.message; pmRenderPart(); return; }
  S.pmDieErr = null;
  if (!inf.ok) { pmRenderPart(); return; }
  pmMerge(s, inf);
  const rows = bm.solids, get = (id) => rows.find((r) => r.id === id);
  const take = (r, sg) => { if (r && sg) { r.role = sg.role; r.material = sg.material || ""; if (sg.material) r.k = S.data.materials[sg.material]; } };
  if (nd && !had) {
    const die = inf.rows.find((r) => r.added === "die"), host = get(die?.host), dr = get("die");
    const p = (before[die?.host]?.role === "source" ? +before[die.host].power : 0) || pmPartPower(s);
    take(host, inf.suggest[die?.host]); if (host) host.power = 0;
    take(dr, inf.suggest.die); if (dr) dr.power = +p.toFixed(4);
    take(get("die_attach"), inf.suggest.die_attach);
  } else if (nd && had) {
    const host = inf.rows.find((r) => r.added === "die")?.host;
    if (host && oldHost && host !== oldHost) {        // moved to another solid: that one becomes moulding, the old one gets its suggestion
      take(get(oldHost), inf.suggest[oldHost]); if (get(oldHost)?.role === "source") get(oldHost).power = 0;
      take(get(host), inf.suggest[host]); get(host).power = 0;
    }
  } else if (!nd && had) {
    const host = get(oldHost), p = +(before.die?.power || 0);
    if (host) { take(host, inf.suggest[host.id]); host.power = host.role === "source" ? +(p || pmPartPower(s)).toFixed(4) : 0; }
  }
  pmSync(s); changed();
  pmRenderPart();
}
function pmMatOptions(sel) {
  return `<option value="">custom</option>` + matOptionsHtml((n, v) => `<option value="${esc(n)}" ${n === sel ? "selected" : ""}>${esc(n)} (${v})</option>`);
}
// ---- solids table: similar solids grouped, checkboxes, bulk edit
const pmStem = (name) => String(name).replace(/[\s_\-.]*\(?\d+\)?$/, "") || String(name);
function pmGroups(rows) {
  // solids with the same name stem, colour, role, material and k form a group
  const m = new Map();
  for (const r of rows) {
    const key = [pmStem(r.name), String(r.rgb), r.role, r.material, r.k].join("|");
    if (!m.has(key)) m.set(key, { key, stem: pmStem(r.name), members: [] });
    m.get(key).members.push(r);
  }
  return [...m.values()];
}
function pmSetField(s, members, fld, value) {
  const hadPower = s.body_model.solids.some((r) => r.role === "source" && r.power > 0);
  for (const r of members) {
    if (fld === "role") { r.role = value; if (value !== "source") r.power = 0; }
    else if (fld === "material") { r.material = value; if (value) r.k = S.data.materials[value]; }
    else if (fld === "k") { r.k = +value || 0; r.material = Object.entries(S.data.materials).find(([, v]) => Math.abs(v - r.k) < 1e-9)?.[0] || ""; }
  }
  // a solid that now makes heat, where nothing did before, gets the part's power
  if (fld === "role" && value === "source" && !hadPower) pmSplitPower(members, pmPartPower(s));
}
function pmRenderTable(s, info) {
  const bm = s.body_model;
  const rows = bm.solids;
  if (S.pmTableRef !== s.ref) { S.pmTableRef = s.ref; S.pmChecked = new Set(); S.pmOpen = new Set(); }
  const nm = Object.fromEntries(rows.map((r) => [r.id, r.name]));
  const warn = {};
  for (const id of info.floating || []) warn[id] = "Touches nothing that leads to the board (air gaps or line contacts in the model): it is left out when meshing.";
  for (const [a, b] of info.conflicts || []) {
    for (const [x, y] of [[a, b], [b, a]]) warn[x] = (warn[x] ? warn[x] + " " : "") + `Touches ${nm[y]} only along curved faces, which the CAD booleans cannot merge: one of the two (the one that makes no heat) is left out when meshing.`;
  }
  const roleSel = (v) => `<select data-f="role">${Object.entries(ROLE_LABEL).map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const editors = (r, n) => `<td>${roleSel(r.role)}</td>
      <td><select data-f="material" ${r.role === "ignore" ? "disabled" : ""}>${pmMatOptions(r.material)}</select></td>
      <td><input type="number" step="0.1" min="0" data-f="k" value="${r.k}" ${r.role === "ignore" ? "disabled" : ""} style="width:5em"></td>
      <td><input type="number" step="0.01" min="0" data-f="power" value="${+(n.reduce((a, x) => a + (+x.power || 0), 0)).toFixed(4)}" ${r.role !== "source" ? "disabled" : ""} style="width:5em" ${n.length > 1 ? 'title="total of the group, shared by volume"' : ""}></td>`;
  const cols = pmSolidColours(rows);
  const order = [];          // visible rows, for shift-click ranges: [{ids}]
  let html = `<tr><th><input type="checkbox" id="pmAll" title="select all"></th><th></th><th>Solid</th><th>Volume mm³</th><th>Role</th><th>Material</th><th>k W/mK</th><th>W</th></tr>`;
  for (const g of pmGroups(rows)) {
    const r = g.members[0], many = g.members.length > 1, open = S.pmOpen.has(g.key);
    const ids = g.members.map((x) => x.id);
    const chk = ids.every((id) => S.pmChecked.has(id)), part = !chk && ids.some((id) => S.pmChecked.has(id));
    const sel = ids.includes(S.pmSel);
    const w = ids.some((id) => warn[id]) && r.role !== "ignore";
    order.push(ids);
    html += `<tr data-g="${esc(g.key)}" data-ids="${esc(ids.join(","))}" class="${sel ? "sel" : ""} ${r.role} ${many ? "grp" : ""}">
      <td><input type="checkbox" class="pmck" ${chk ? "checked" : ""} ${part ? 'data-part="1"' : ""}></td>
      <td><span class="sw" style="background:${cols[r.id]}"></span></td>
      <td class="nm" title="${esc(ids.join(", ") + (w ? " — " + warn[ids.find((id) => warn[id])] : ""))}">${many ? `<button class="pmtog" title="show / hide the ${g.members.length} solids">${open ? "▾" : "▸"}</button> ` : ""}${w ? `<span class="pmwarn">⚠</span> ` : ""}${esc(many ? g.stem : r.name)}${many ? ` <span class="pmcount">×${g.members.length}</span>` : ""}</td>
      <td>${fmt(g.members.reduce((a, x) => a + (+x.volume_mm3 || 0), 0), 3)}</td>${editors(r, g.members)}</tr>`;
    if (many && open) for (const m of g.members) {
      order.push([m.id]);
      html += `<tr data-ids="${esc(m.id)}" class="member ${m.id === S.pmSel ? "sel" : ""} ${m.role}">
        <td><input type="checkbox" class="pmck" ${S.pmChecked.has(m.id) ? "checked" : ""}></td><td></td>
        <td class="nm" title="${esc(m.id + (warn[m.id] ? " — " + warn[m.id] : ""))}">↳ ${esc(m.name)}</td><td>${fmt(m.volume_mm3, 3)}</td>${editors(m, [m])}</tr>`;
    }
  }
  $("#pmTable").innerHTML = html;
  $$("#pmTable input.pmck[data-part]").forEach((c) => (c.indeterminate = true));
  $("#pmAll").checked = rows.length > 0 && rows.every((r) => S.pmChecked.has(r.id));
  $("#pmTotal").textContent = `${fmt(pmTotal(bm), 3)} W total`;
  const why = info.suggest[S.pmSel];
  const ww = S.pmSel && warn[S.pmSel] ? ` <b class="warn">${esc(warn[S.pmSel])}</b>` : "";
  $("#pmWhy").innerHTML = (S.pmSel && why ? `Suggestion for <b>${esc(rows.find((r) => r.id === S.pmSel)?.name)}</b>: ${esc(ROLE_LABEL[why.role])}${why.material ? ", " + esc(why.material) : ""} (${esc(why.why)})` : "Click a row or a solid to see why it was suggested. Tick rows (shift-click for a range) to edit several at once.") + ww;
  const after = () => {
    pmSync(s); changed();
    setTimeout(() => { pmRenderTable(s, info); pmRecolour(); }, 0);      // not inside the blur
    const st = pmStatus(s); const it = $(`#pmList .pmitem[data-ref="${CSS.escape(s.ref)}"] .pmst`); if (it) { it.className = "pmst " + st[0]; it.textContent = st[1]; }
  };
  $("#pmAll").onchange = (e) => { S.pmChecked = e.target.checked ? new Set(rows.map((r) => r.id)) : new Set(); pmRenderTable(s, info); };
  $$("#pmTable tr[data-ids]").forEach((tr, vi) => {
    const ids = tr.dataset.ids.split(","), members = ids.map((id) => rows.find((x) => x.id === id));
    tr.onclick = (e) => {
      if (e.target.closest("select,input,button")) return;
      S.pmSel = ids[0]; pmRenderTable(s, info); pmHighlight();
    };
    const tog = $(".pmtog", tr);
    if (tog) tog.onclick = () => { const k = tr.dataset.g; if (S.pmOpen.has(k)) S.pmOpen.delete(k); else S.pmOpen.add(k); pmRenderTable(s, info); };
    $(".pmck", tr).onclick = (e) => {
      const on = e.target.checked;
      const span = e.shiftKey && S.pmLastCk !== undefined ? order.slice(Math.min(S.pmLastCk, vi), Math.max(S.pmLastCk, vi) + 1).flat() : ids;
      span.forEach((id) => (on ? S.pmChecked.add(id) : S.pmChecked.delete(id)));
      S.pmLastCk = vi;
      setTimeout(() => pmRenderTable(s, info), 0);
    };
    $$("[data-f]", tr).forEach((inp) => (inp.onchange = () => {
      const fld = inp.dataset.f;
      if (fld === "power") pmSplitPower(members, parseFloat(inp.value) || 0);
      else pmSetField(s, members, fld, inp.value);
      S.pmSel = ids[0];
      after();
    }));
  });
  // bulk edit bar
  const n = S.pmChecked.size;
  $("#pmBulk").classList.toggle("hidden", n < 2);
  $("#pmBulkN").textContent = `${n} solids selected`;
  if (n >= 2 && !$("#pmBulkMat").options.length) $("#pmBulkMat").innerHTML = `<option value="">material: keep</option>` + pmMatOptions(null).replace('<option value="">custom</option>', "");
  $("#pmBulkApply").onclick = () => {
    const members = rows.filter((r) => S.pmChecked.has(r.id));
    const role = $("#pmBulkRole").value, mat = $("#pmBulkMat").value, k = $("#pmBulkK").value, wv = $("#pmBulkW").value;
    if (role) pmSetField(s, members, "role", role);
    if (mat) pmSetField(s, members, "material", mat);
    if (k !== "") pmSetField(s, members, "k", k);
    if (wv !== "") pmSplitPower(members.filter((r) => r.role === "source"), parseFloat(wv) || 0);
    ["#pmBulkRole", "#pmBulkMat"].forEach((id) => ($(id).value = "")); $("#pmBulkK").value = ""; $("#pmBulkW").value = "";
    after();
  };
  $("#pmBulkClear").onclick = () => { S.pmChecked = new Set(); pmRenderTable(s, info); };
  $("#pmBulkSimilar").onclick = () => {
    // everything that looks like the ticked solids: same name stem or same colour
    const picked = rows.filter((r) => S.pmChecked.has(r.id));
    const stems = new Set(picked.map((r) => pmStem(r.name))), cols = new Set(picked.map((r) => String(r.rgb)));
    rows.forEach((r) => { if (stems.has(pmStem(r.name)) || cols.has(String(r.rgb))) S.pmChecked.add(r.id); });
    pmRenderTable(s, info);
  };
  // copy to the other heat sources that use the same 3D model
  $("#pmCopy").onclick = async () => {
    const msg = $("#pmSuggestMsg");
    msg.textContent = "Looking for parts with the same 3D model…";
    const others = pmSources().filter((x) => x !== s);
    const done = [];
    for (const o of others) {
      let oi = S.pmInfo[o.ref];
      try { if (!oi) oi = await pmLoad(o.ref); } catch (e) { continue; }
      if (!oi?.ok || oi.key !== info.key) continue;
      o.body_model = JSON.parse(JSON.stringify({ ...bm, enabled: true }));
      o.attach = { ...s.attach }; o.contact = "pads";
      pmSync(o); done.push(o.ref);
    }
    msg.textContent = done.length ? `Copied to ${done.join(", ")}` : "No other heat source uses this 3D model";
    if (done.length) { changed(); renderStep9(); }
  };
}

// ---- pad marks: rings around pads the solder cannot reach
const PAD_RED = "#ef4444", PAD_AMBER = "#f59e0b";
function pmPadMarks(s, info) {
  const fill = s.body_model.fill_gap ?? 0.2, reach = 2 * (+s.attach.t || 0);
  return (info.pads || []).filter((p) => !p.contact && p.x !== undefined).map((p) => {
    const filled = p.gap_mm !== null && fill > 0 && p.gap_mm <= reach + fill;
    return { x: p.x, y: p.y, r: 0.5 * Math.hypot(p.w, p.h) + 0.05, color: filled ? PAD_AMBER : PAD_RED };
  });
}
// board (x, y, on the board surface) -> STEP model coordinates: inverse of info.place
function pmToModel(T) {
  const a = T[0], b = T[1], c = T[2], d = T[4], e = T[5], f = T[6], g = T[8], h = T[9], i = T[10];
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const det = a * A + b * B + c * C;
  const inv = [[A, -(b * i - c * h), b * f - c * e], [B, a * i - c * g, -(a * f - c * d)], [C, -(a * h - b * g), a * e - b * d]]
    .map((r) => r.map((v) => v / det));
  return (bx, by) => {
    const q = [bx - T[3], by - T[7], 0 - T[11]];
    return inv.map((r) => r[0] * q[0] + r[1] * q[1] + r[2] * q[2]);
  };
}

// ---- 3D
async function pmDraw(refit = false) {
  const s = pmCur(); if (!s || !pmActive(s)) return;
  const info = S.pmInfo[s.ref]; if (!info?.ok) return;
  const blob = S.pmBlobs[info.cache]; if (!blob) return;
  const V = await v3();
  const vw = await viewer("v3dPart", { onPick: (id) => { S.pmSel = id; pmRenderTable(s, info); pmHighlight(); } });
  const roles = Object.fromEntries(s.body_model.solids.map((r) => [r.id, r.role]));
  const rows = blob.rows.map((b) => ({ ...b, rgb: info.rows.find((r) => r.id === b.id)?.rgb || [150, 150, 150], name: info.rows.find((r) => r.id === b.id)?.name }));
  if (S.pmView === "part") {
    const g = V.partScene(rows, { roles, colours: pmSolidColours(s.body_model.solids), layers: pmLayers(s.body_model.solids), explode: parseFloat($("#pmExplode").value) || 0, selected: S.pmSel,
      marks: pmPadMarks(s, info), toModel: pmToModel(info.place), local: info.local });
    vw.show(g, { refit: refit || vw._pmMode !== "part" });
  } else {
    const parts = pmBoardParts();
    const g = V.boardScene(withBodies(S.data.board), { netKeep: netKeep(), zScale: 1, explode: 0, showParts: true, sources: sourceMap(V), dimOthers: true,
      stepParts: parts, stepColour: S.pmColour, focusRef: s.ref, selected: S.pmSel, padMarks: pmPadMarks(s, info) });
    vw.show(g, { refit: false });
    if (refit || vw._pmMode !== "board") vw.focus(g.userData.focus || g);
    pmEnsureBoardParts(() => { if (S.pmView === "board") pmDraw(false); });   // the other 3D-model parts
  }
  vw._pmMode = S.pmView;
}
function pmHighlight() { pmRecolour(); }
function pmRecolour() {
  const vw = viewers.v3dPart; if (!vw) return;
  const s = pmCur(); if (!s) return;
  const roles = Object.fromEntries(s.body_model.solids.map((r) => [r.id, r.role]));
  if (S.pmView === "part" && vw.content?.userData.update) { vw.content.userData.update({ roles, colours: pmSolidColours(s.body_model.solids), layers: pmLayers(s.body_model.solids), selected: S.pmSel }); vw.refresh(); }
  else pmDraw(false);
}

// ---- wiring
(function pmWire() {
  $$("#pmMode button").forEach((b) => (b.onclick = async () => {
    const s = pmCur(); if (!s) return;
    if (b.dataset.m === "step") await pmEnable(s);
    else if (s.body_model) { s.body_model.enabled = false; changed(); }
    renderStep9();
  }));
  $("#pmPrev").onclick = () => { const src = pmSources(), i = src.indexOf(pmCur()); if (i > 0) { S.pmRef = src[i - 1].ref; S.pmSel = null; renderStep9(); } };
  $("#pmNext").onclick = () => { const src = pmSources(), i = src.indexOf(pmCur()); if (i < src.length - 1) { S.pmRef = src[i + 1].ref; S.pmSel = null; renderStep9(); } };
  $("#pmLoad").onclick = async () => {
    const s = pmCur(); if (!s) return;
    s.body_model = s.body_model || { enabled: true, split: {}, solids: [] };
    s.body_model.file = $("#pmFile").value.trim();
    s.body_model.split = {}; s.body_model.solids = [];
    delete S.pmInfo[s.ref];
    changed();
    await pmEnable(s);
    renderStep9();
  };
  $("#pmSuggest").onclick = () => {
    const s = pmCur(), info = S.pmInfo[s?.ref]; if (!info?.ok) return;
    const total = pmTotal(s.body_model) || +s.power || 1;
    const before = Object.fromEntries(s.body_model.solids.map((r) => [r.id, [r.role, r.material, +r.k, +r.power].join("|")]));
    for (const r of s.body_model.solids) {
      const sg = info.suggest[r.id]; if (!sg) continue;
      r.role = sg.role; r.material = sg.material || ""; if (sg.material) r.k = S.data.materials[sg.material];
      r.power = 0;
    }
    pmSplitPower(s.body_model.solids.filter((r) => r.role === "source"), total);
    pmSync(s); changed(); pmRenderTable(s, info); pmRecolour();
    // say what happened: the table often already matches the suggestions
    const diff = s.body_model.solids.filter((r) => before[r.id] !== [r.role, r.material, +r.k, +r.power].join("|"));
    const msg = $("#pmSuggestMsg");
    msg.textContent = diff.length ? `Applied: ${diff.length} solid${diff.length > 1 ? "s" : ""} changed` : "Already as suggested: nothing to change";
    msg.classList.remove("flash"); void msg.offsetWidth; msg.classList.add("flash");
    for (const r of diff) $(`#pmTable tr[data-id="${CSS.escape(r.id)}"]`)?.classList.add("changed");
    clearTimeout(msg._t);
    msg._t = setTimeout(() => { msg.textContent = ""; $$("#pmTable tr.changed").forEach((tr) => tr.classList.remove("changed")); }, 4000);
  };
  $("#pmSolderT").onchange = (e) => { const s = pmCur(); s.attach.t = parseFloat(e.target.value) || 0; changed(); if (S.pmView === "board") pmDraw(); };
  $("#pmSolderK").onchange = (e) => { const s = pmCur(); s.attach.k = parseFloat(e.target.value) || 0; changed(); $("#pmSolderMat").innerHTML = matOptions(s.attach.k); };
  $("#pmSolderMat").onchange = (e) => { if (!e.target.value) return; const s = pmCur(); s.attach.k = parseFloat(e.target.value); $("#pmSolderK").value = s.attach.k; changed(); };
  $("#pmFill").onchange = (e) => { const s = pmCur(); const v = parseFloat(e.target.value); s.body_model.fill_gap = v >= 0 ? v : 0; changed(); const info = S.pmInfo[s.ref]; if (info?.ok) { pmRenderPads(s, info); pmDraw(); } };
  $("#pmSolderT").addEventListener("change", () => { const s = pmCur(); const info = S.pmInfo[s?.ref]; if (info?.ok) { pmRenderPads(s, info); pmDraw(); } });
  $("#pmMesh").onchange = (e) => { const s = pmCur(); const v = parseFloat(e.target.value); if (v > 0) s.body_model.mesh_size = v; else delete s.body_model.mesh_size; changed(); };
  $$("#pmView button").forEach((b) => (b.onclick = () => { S.pmView = b.dataset.v; $$("#pmView button").forEach((x) => x.classList.toggle("on", x === b)); pmDraw(true); }));
  $$("#pmColour button").forEach((b) => (b.onclick = () => { S.pmColour = b.dataset.c; $$("#pmColour button").forEach((x) => x.classList.toggle("on", x === b)); pmRecolour(); }));
  $("#pmExplode").addEventListener("input", () => {
    const vw = viewers.v3dPart;
    if (S.pmView === "part" && vw?.content?.userData.update) { vw.content.userData.update({ explode: parseFloat($("#pmExplode").value) || 0 }); vw.refresh(); }
  });
  const dir = async (x, y, z) => { const T = await import("./vendor/three.module.min.js"); viewers.v3dPart?.view(new T.Vector3(x, y, z)); };
  $("#pmTop").onclick = () => viewers.v3dPart?.top();
  $("#pmSide").onclick = () => dir(0.0001, 0.05, 1);
  $("#pmIso").onclick = () => dir(0.9, 1.1, 1.4);
})();
