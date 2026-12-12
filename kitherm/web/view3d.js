// 3D views for the wizard (three.js, vendored in ./vendor).
// Board coordinates: KiCad x -> X, KiCad y -> Z, height -> Y (so a camera
// above the board looking down shows the same orientation as KiCad).
import * as THREE from "./vendor/three.module.min.js";
export { THREE };
import { OrbitControls } from "./vendor/OrbitControls.js";

const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim() || "#888";

export const TYPE_COLORS = {
  bare_die: "#7c3aed", smd_package: "#ea580c", exposed_pad: "#dc2626",
  resistor: "#0891b2", custom: "#ca8a04",
};
// copper layer colours by index from the top: the same palette as the
// stack-up table and the 2D copper views (app.js LCOL)
export const LAYER_COLORS = ["#d97706", "#7c3aed", "#16a34a", "#db2777", "#0891b2", "#ca8a04"];
export const layerColor = (i) => LAYER_COLORS[Math.max(0, i) % LAYER_COLORS.length];

// ------------------------------------------------------------------ viewer
export function createViewer(el, { onPick, onHover, opacity: defaultOpacity = 0.8 } = {}) {
  el.innerHTML = "";
  el.style.position = "relative";
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.localClippingEnabled = true;               // section planes (mesh preview)
  el.appendChild(renderer.domElement);
  const overlay = document.createElement("div");
  overlay.className = "v3d-labels";
  el.appendChild(overlay);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 5000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = false;
  // the wheel zooms only with Ctrl/⌘ (Settings › Appearance; app.js KT_ZOOM):
  // a plain wheel is stopped here, before OrbitControls sees it, and not
  // prevented, so the page scrolls
  const Z = window.KT_ZOOM;
  if (Z) {
    el.addEventListener("wheel", (ev) => {
      if (!Z.allowed(ev)) { ev.stopPropagation(); Z.nudge(el); }
    }, { capture: true });
    Z.decorate(el);
  }
  scene.add(new THREE.AmbientLight(0xffffff, 0.75));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(0.6, 1.4, 0.9);
  scene.add(sun);
  const fill = new THREE.DirectionalLight(0xffffff, 0.5);
  fill.position.set(-1, 0.4, -0.8);
  scene.add(fill);
  let content = null, labels = [], disposed = false;
  // opacity slider (applies to materials flagged with userData.fade)
  const key = "kt_opacity_" + (el.id || "v");
  let opacity = defaultOpacity;
  try { const v = parseFloat(localStorage.getItem(key)); if (v > 0) opacity = v; } catch (e) { /* storage blocked */ }
  const ctl = document.createElement("label");
  ctl.className = "v3d-opacity";
  ctl.innerHTML = `opacity <input type="range" min="0.1" max="1" step="0.05" value="${opacity}">`;
  el.appendChild(ctl);
  function applyOpacity() {
    if (!content) return;
    content.traverse((o) => {
      for (const m of [].concat(o.material || [])) {
        if (m.userData.fade === undefined) continue;
        m.opacity = Math.min(1, opacity * m.userData.fade);
        m.transparent = m.opacity < 0.999;
        m.depthWrite = m.opacity > 0.9;
        m.needsUpdate = true;
      }
    });
  }
  ctl.querySelector("input").addEventListener("input", (e) => {
    opacity = parseFloat(e.target.value);
    try { localStorage.setItem(key, String(opacity)); } catch (err) { /* storage blocked */ }
    applyOpacity(); render();
  });

  function size() {
    const w = el.clientWidth || 600, h = el.clientHeight || 400;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = w + "px";
    renderer.domElement.style.height = h + "px";
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  function render() {
    if (disposed) return;
    renderer.render(scene, camera);
    const w = el.clientWidth, h = el.clientHeight;
    for (const l of labels) {
      const p = l.pos.clone().project(camera);
      const vis = p.z < 1 && Math.abs(p.x) < 1.2 && Math.abs(p.y) < 1.2;
      l.div.style.display = vis ? "" : "none";
      let px = ((p.x + 1) / 2) * w;
      if (l.right) px = Math.max(px, l.div.offsetWidth + 4);     // right-aligned (layer) labels stay inside the box
      l.div.style.left = px + "px";
      l.div.style.top = ((1 - p.y) / 2) * h + "px";
    }
  }
  controls.addEventListener("change", render);
  const ro = new ResizeObserver(() => { size(); render(); });
  ro.observe(el);

  // expand: the same view, filling most of the window (the ResizeObserver
  // resizes the renderer); the button again or Esc puts it back
  const exp = document.createElement("button");
  exp.type = "button";
  exp.className = "v3d-expand";
  el.appendChild(exp);
  const onKey = (e) => { if (e.key === "Escape") setExpanded(false); };
  function setExpanded(on) {
    el.classList.toggle("expanded", on);
    document.body.classList.toggle("v3d-open", !!document.querySelector(".v3d.expanded"));
    exp.textContent = on ? "⤡" : "⤢";
    exp.title = on ? "Back to normal size (Esc)" : "Expand";
    exp.setAttribute("aria-label", exp.title);
    if (on) document.addEventListener("keydown", onKey); else document.removeEventListener("keydown", onKey);
  }
  exp.addEventListener("click", (e) => { e.stopPropagation(); setExpanded(!el.classList.contains("expanded")); });
  setExpanded(false);

  // the content's box for zoom-to-fit, leaving out objects marked noFit
  // (the air box around the board: the board stays the focus)
  function boxOf(obj) {
    const b = new THREE.Box3();
    obj.updateMatrixWorld(true);
    (function walk(o) {
      if (o.userData && o.userData.noFit) return;
      if (o.geometry) {
        if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
        if (o.geometry.boundingBox) b.union(o.geometry.boundingBox.clone().applyMatrix4(o.matrixWorld));
      }
      o.children.forEach(walk);
    })(obj);
    return b.isEmpty() ? new THREE.Box3().setFromObject(obj) : b;
  }

  function fit(box, dir = new THREE.Vector3(0.9, 1.1, 1.4)) {
    const c = box.getCenter(new THREE.Vector3());
    const r = box.getSize(new THREE.Vector3()).length() / 2 || 1;
    const dist = r / Math.sin((camera.fov * Math.PI) / 360) * 1.05;
    camera.position.copy(c).add(dir.normalize().multiplyScalar(dist));
    camera.near = dist / 200; camera.far = dist * 20;
    camera.updateProjectionMatrix();
    controls.target.copy(c);
    controls.update();
  }

  function clearContent() {
    if (!content) return;
    scene.remove(content);
    content.traverse((o) => { o.geometry?.dispose(); if (o.material) [].concat(o.material).forEach((m) => m.dispose()); });
    content = null;
  }

  // picking: a click (not a drag) on an object with userData.ref
  let down = null;
  renderer.domElement.addEventListener("pointerdown", (e) => (down = [e.clientX, e.clientY]));
  renderer.domElement.addEventListener("pointerup", (e) => {
    if (!down || !onPick || !content) return;
    if (Math.abs(e.clientX - down[0]) + Math.abs(e.clientY - down[1]) > 4) return;
    const r = renderer.domElement.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
    const hit = ray.intersectObject(content, true).find((h) => h.object.userData.ref);
    if (hit) onPick(hit.object.userData.ref);
  });

  // hover: raycast at most once per frame, report the hit to onHover
  let hoverPending = null;
  if (onHover) {
    renderer.domElement.addEventListener("pointermove", (e) => {
      if (hoverPending) return;
      hoverPending = requestAnimationFrame(() => {
        hoverPending = null;
        if (!content) return;
        const r = renderer.domElement.getBoundingClientRect();
        const ray = new THREE.Raycaster();
        ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
        const hit = ray.intersectObject(content, true).find((h) => h.object.userData.hover);
        onHover(hit || null, e.clientX - r.left, e.clientY - r.top);
      });
    });
    renderer.domElement.addEventListener("pointerleave", () => onHover(null));
  }
  size();
  return {
    show(group, { refit = true, view } = {}) {
      clearContent();
      content = group;
      scene.add(group);
      applyOpacity();
      overlay.innerHTML = "";
      labels = (group.userData.labels || []).map((l) => {
        const d = document.createElement("div");
        d.className = "v3d-label" + (l.cls ? " " + l.cls : "");
        d.innerHTML = l.html;
        overlay.appendChild(d);
        return { pos: l.pos, div: d, right: (l.cls || "").split(" ").includes("lyr") };
      });
      if (refit || !this._fitted) { fit(boxOf(group), view); this._fitted = true; }
      render();
    },
    view(dir) { if (content) { fit(boxOf(content), dir); render(); } },
    refresh() { applyOpacity(); render(); },
    // straight down, KiCad orientation (board y down the screen, x right)
    top() { if (content) { fit(boxOf(content), new THREE.Vector3(0, 1, 1e-4)); render(); } },
    // straight up from below, mirrored left-right like KiCad's flipped view
    bottom() { if (content) { fit(boxOf(content), new THREE.Vector3(0, -1, -1e-4)); render(); } },
    focus(obj, dir) { fit(new THREE.Box3().setFromObject(obj), dir); render(); },
    get content() { return content; },
    canvas: renderer.domElement,
    render, dispose() { setExpanded(false); disposed = true; ro.disconnect(); clearContent(); renderer.dispose(); el.innerHTML = ""; },
  };
}

// ------------------------------------------------------------------ geometry helpers
function shapeFrom(flat, holes, cx, cy) {
  const s = new THREE.Shape();
  // shape is drawn in the XY plane with (x, -y) so that after rotating
  // -90 deg about X the KiCad y axis points along +Z
  for (let i = 0; i < flat.length; i += 2) {
    const x = flat[i] - cx, y = -(flat[i + 1] - cy);
    i ? s.lineTo(x, y) : s.moveTo(x, y);
  }
  for (const h of holes || []) {
    const p = new THREE.Path();
    for (let i = 0; i < h.length; i += 2) {
      const x = h[i] - cx, y = -(h[i + 1] - cy);
      i ? p.lineTo(x, y) : p.moveTo(x, y);
    }
    s.holes.push(p);
  }
  return s;
}
function slab(shapes, z0, dz, material) {
  if (!shapes.length || dz <= 0) return null;
  const g = new THREE.ExtrudeGeometry(shapes, { depth: dz, bevelEnabled: false, curveSegments: 6 });
  g.rotateX(-Math.PI / 2);             // extrusion (+Z) becomes +Y (up)
  g.translate(0, z0, 0);
  return new THREE.Mesh(g, material);
}
function trackPoly(x0, y0, x1, y1, w) {
  const dx = x1 - x0, dy = y1 - y0, L = Math.hypot(dx, dy) || 1e-9;
  const ux = (dx / L) * w / 2, uy = (dy / L) * w / 2, nx = -uy, ny = ux;
  const ax = x0 - ux, ay = y0 - uy, bx = x1 + ux, by = y1 + uy;
  return [ax + nx, ay + ny, bx + nx, by + ny, bx - nx, by - ny, ax - nx, ay - ny];
}
function circle(x, y, r, n = 16) {
  const out = [];
  for (let i = 0; i < n; i++) out.push(x + r * Math.cos((2 * Math.PI * i) / n), y + r * Math.sin((2 * Math.PI * i) / n));
  return out;
}
function boxFrom(flat) {               // footprint box polygon -> centre, size, angle (board coords)
  const cx = (flat[0] + flat[4]) / 2, cy = (flat[1] + flat[5]) / 2;
  const w = Math.hypot(flat[2] - flat[0], flat[3] - flat[1]), h = Math.hypot(flat[4] - flat[2], flat[5] - flat[3]);
  const a = Math.atan2(flat[3] - flat[1], flat[2] - flat[0]);
  return { cx, cy, w, h, a };
}
function partBox(flat, y0, height, material, ox, oy) {
  const b = boxFrom(flat);
  const g = new THREE.BoxGeometry(Math.max(b.w, 1e-3), Math.max(height, 1e-3), Math.max(b.h, 1e-3));
  const m = new THREE.Mesh(g, material);
  m.position.set(b.cx - ox, y0 + height / 2, b.cy - oy);
  m.rotation.y = -b.a;
  return m;
}
const mat = (color, opts = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.6, metalness: 0.05, ...opts });
// material controlled by the viewer's opacity slider; `rel` scales it (e.g. dimmed parts)
export function fadeMat(color, rel = 1, opts = {}) {
  const m = mat(color, { transparent: true, ...opts });
  m.userData.fade = rel;
  return m;
}

// ------------------------------------------------------------------ board scene
/** opts: zScale (thickness exaggeration), explode (mm gap between layers),
 *  showParts, partFilter (f => bool: which of the other parts to show), layers (Set of copper layer names to show, or null = all),
 *  sources (Map ref -> {color, label, body:{t}, attach:{t}, contact, preset}),
 *  dimOthers (bool), sourceRefs for labels, obstacles (Map ref -> height mm: the
 *  airflow's parts in the air's way, drawn as in Results even with showParts false). */
export function boardScene(board, opts = {}) {
  const [bx0, by0, bx1, by1] = board.bbox;
  const diag = Math.hypot(bx1 - bx0, by1 - by0);
  const zs = opts.zScale ?? 1, ex = (opts.explode ?? 0) * diag / 30;   // explode gap scales with the board
  const cx = (bx0 + bx1) / 2, cy = (by0 + by1) / 2;
  const group = new THREE.Group();
  const labels = [];
  const st = [...board.stackup].reverse();                 // bottom -> top
  const ncu = board.copper_layers.length;
  const cuIndex = Object.fromEntries(board.copper_layers.map((n, i) => [n, i]));
  // visual z of each layer: thickness * zs, plus an explode gap per layer
  const zmap = {};
  let z = 0;
  st.forEach((l, i) => { const t = l.thickness * zs; zmap[l.name] = [z, z + t]; z += t + (i < st.length - 1 ? ex : 0); });
  const top = z;
  const outline = shapeFrom(board.outline[0], board.outline.slice(1), cx, cy);
  for (const l of st) {
    const [z0, z1] = zmap[l.name];
    // labels at the board corner on the left of the default view, text running outwards
    const lab = (html, cls) => { if (ex > 0) labels.push({ pos: new THREE.Vector3(bx0 - cx - diag / 60, (z0 + z1) / 2, by1 - cy), html, cls }); };
    if (l.type === "dielectric") {
      const m = slab([outline], z0, z1 - z0, fadeMat("#5f8f6b", ex > 0 ? 0.7 : 1));
      if (m) group.add(m);
      lab(l.name, "lyr diel");
      continue;
    }
    if (opts.layers && !opts.layers.has(l.name)) { lab(`<span class="sw" style="background:${layerColor(cuIndex[l.name])}"></span>${l.name} <span>(hidden)</span>`, "lyr off"); continue; }
    const shapes = [];
    const on = (n) => !opts.netKeep || opts.netKeep.has(n);      // copper nets modelled (Materials & geometry)
    for (const zn of board.zones3[l.name] || []) if (on(zn.n)) shapes.push(shapeFrom(zn.o, zn.h, cx, cy));
    for (const t of board.tracks[l.name] || []) if (on(t[5])) shapes.push(shapeFrom(trackPoly(t[0], t[1], t[2], t[3], t[4]), [], cx, cy));
    for (const f of board.footprints) for (const p of f.pads) if (p.layers.includes(l.name) && on(p.net)) shapes.push(shapeFrom(p.pts, [], cx, cy));
    for (const v of board.vias) if (on(v[6])) shapes.push(shapeFrom(circle(v[0], v[1], v[2] / 2), [], cx, cy));
    const col = ex > 0 || opts.layerColors ? layerColor(cuIndex[l.name], ncu) : "#c8834a";
    const m = slab(shapes, z0, Math.max(z1 - z0, 0.004), mat(col, { metalness: 0.35, roughness: 0.4 }));
    if (m) group.add(m);
    lab(`<span class="sw" style="background:${layerColor(cuIndex[l.name])}"></span>${l.name}`, "lyr");
  }
  // vias as thin cylinders through the stack
  if (board.vias.length && board.vias.length < 5000) {
    const g = new THREE.CylinderGeometry(1, 1, 1, 10);
    const im = new THREE.InstancedMesh(g, mat("#b7793f", { metalness: 0.4 }), board.vias.length);
    const M = new THREE.Matrix4();
    board.vias.forEach((v, i) => {
      if (opts.netKeep && !opts.netKeep.has(v[6])) { M.makeScale(0, 0, 0); im.setMatrixAt(i, M); return; }
      const za = zmap[v[4]] || zmap[board.copper_layers[0]], zb = zmap[v[5]] || zmap[board.copper_layers[ncu - 1]];
      const lo = Math.min(za[0], zb[0]), hi = Math.max(za[1], zb[1]);
      M.compose(new THREE.Vector3(v[0] - cx, (lo + hi) / 2, v[1] - cy), new THREE.Quaternion(), new THREE.Vector3(v[3] / 2, hi - lo, v[3] / 2));
      im.setMatrixAt(i, M);
    });
    group.add(im);
  }
  // components
  const src = opts.sources || new Map();
  {
    const other = fadeMat("#9aa3b2", opts.dimOthers ? 0.6 : 1);
    for (const f of board.footprints) {
      if (!f.ref) continue;
      const s = src.get(f.ref);
      const bottom = f.side === "bottom";
      const sp = opts.stepParts?.get(f.ref);
      if (s && sp) {                       // the real STEP model, solid by solid
        const ta = s.attach.t || 0;
        const vis = (t) => Math.max(t * zs, 0.02);
        const base = bottom ? 0 : top;
        if (ta > 0) {
          const pl = f.pads.filter((p) => p.layers.includes(bottom ? "B.Cu" : "F.Cu")).map((p) => shapeFrom(p.pts, [], cx, cy));
          const m = pl.length ? slab(pl, bottom ? base - vis(ta) : base, vis(ta), mat("#a3a3a3", { metalness: 0.3 })) : null;
          if (m) { m.userData.ref = f.ref; group.add(m); }
        }
        const sub = new THREE.Group();
        const T = sp.T, ps = opts.partScale ?? 1, y0 = base + sp.sgn * vis(ta);
        for (const r of sp.rows) {
          if (r.role === "ignore" && f.ref !== opts.focusRef) continue;
          const n = r.pos.length / 3, out = new Float32Array(n * 3);
          for (let i = 0; i < n; i++) {
            const x = r.pos[3 * i], y = r.pos[3 * i + 1], z = r.pos[3 * i + 2];
            out[3 * i] = T[0] * x + T[1] * y + T[2] * z + T[3] - cx;
            out[3 * i + 2] = T[4] * x + T[5] * y + T[6] * z + T[7] - cy;
            out[3 * i + 1] = y0 + (T[8] * x + T[9] * y + T[10] * z + T[11]) * ps;
          }
          const g = new THREE.BufferGeometry();
          g.setAttribute("position", new THREE.BufferAttribute(out, 3));
          g.setIndex(new THREE.BufferAttribute(r.idx, 1));
          g.computeVertexNormals();
          const m = new THREE.Mesh(g, solidMat(r, opts.stepColour || "model", f.ref === opts.focusRef ? opts.selected : null));
          m.userData.ref = f.ref === opts.focusRef ? r.id : f.ref;
          sub.add(m);
        }
        group.add(sub);
        if (f.ref === opts.focusRef) {
          group.userData.focus = sub;
          if (opts.padMarks?.length) group.add(padRings(opts.padMarks, (x, y) => new THREE.Vector3(x - cx, bottom ? -0.01 : top + 0.01, y - cy)));
        }
        const b = boxFrom(s.outline);
        if (opts.sourceLabels) labels.push({ pos: new THREE.Vector3(b.cx - cx, bottom ? -0.3 : top + 0.3 + (sub.children.length ? new THREE.Box3().setFromObject(sub).max.y - top : 0), b.cy - cy), html: `<b>${f.ref}</b> ${s.label}`, cls: "src" });
      } else if (s) {
        const ta = s.attach.t || 0, tb = s.body.t;
        const vis = (t) => Math.max(t * zs, 0.02);          // attach is a thin layer: exaggerate like the board
        const real = (t) => Math.max(t * (opts.partScale ?? 1), 0.02);   // bodies at their real height
        const base = bottom ? 0 : top;
        if (ta > 0) {
          const attM = mat("#a3a3a3", { metalness: 0.3 });
          const pl = s.contact === "pads" ? f.pads.filter((p) => p.layers.includes(bottom ? "B.Cu" : "F.Cu")).map((p) => shapeFrom(p.pts, [], cx, cy)) : [shapeFrom(s.outline, [], cx, cy)];
          const m = slab(pl.length ? pl : [shapeFrom(s.outline, [], cx, cy)], bottom ? base - vis(ta) : base, vis(ta), attM);
          if (m) { m.userData.ref = f.ref; group.add(m); }
        }
        const y0 = bottom ? base - vis(ta) - real(tb) : base + vis(ta);
        const m = partBox(s.outline, y0, real(tb), mat(s.color, { roughness: 0.45 }), cx, cy);
        m.userData.ref = f.ref;
        group.add(m);
        const yl = bottom ? y0 - 0.3 : y0 + real(tb) + 0.3;
        const b = boxFrom(s.outline);
        if (opts.sourceLabels) labels.push({ pos: new THREE.Vector3(b.cx - cx, yl, b.cy - cy), html: `<b>${f.ref}</b> ${s.label}`, cls: "src" });
      } else if (opts.obstacles && opts.obstacles.has(f.ref)) {
        const h = Math.max((opts.obstacles.get(f.ref) || f.body_h || f.height || 0) * (opts.partScale ?? 1), 0.02);
        const y0 = bottom ? -h : top;
        const mats = obstacleMaterials(0.55);
        const m = partBox(f.body_box || f.box, y0, h, mats.fill, cx, cy);
        m.userData = { ref: f.ref, obstacleFill: 0.55 };
        group.add(m);
        const e = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), mats.edge);
        e.position.copy(m.position); e.rotation.copy(m.rotation); e.scale.copy(m.scale);
        e.userData = { obstacleEdge: true };
        group.add(e);
      } else if ((f.body_h ?? f.height) > 0 && opts.showParts !== false && (!opts.partFilter || opts.partFilter(f))) {
        const h = Math.max((f.body_h ?? f.height) * (opts.partScale ?? 1), 0.02);
        const y0 = bottom ? -h : top;
        const m = partBox(f.body_box || f.box, y0, h, other, cx, cy);
        m.userData.ref = f.ref;
        group.add(m);
      }
    }
  }
  group.userData.labels = labels;
  group.userData.top = top;
  return group;
}

// ------------------------------------------------------------------ pad marks
/** Flat rings around pads (e.g. pads without contact), drawn on top of
 *  everything so they show through the part body. marks: [{x, y, r, color}]
 *  in board mm; map(bx, by) -> THREE.Vector3 puts a board point in the scene. */
export function padRings(marks, map) {
  const g = new THREE.Group();
  for (const mk of marks || []) {
    const n = 48, w = Math.max(0.03, mk.r * 0.18), pos = [];
    for (let i = 0; i < n; i++) {
      const a0 = (2 * Math.PI * i) / n, a1 = (2 * Math.PI * (i + 1)) / n;
      const P = (a, r) => map(mk.x + r * Math.cos(a), mk.y + r * Math.sin(a));
      const p0 = P(a0, mk.r), p1 = P(a1, mk.r), q0 = P(a0, mk.r + w), q1 = P(a1, mk.r + w);
      for (const v of [p0, q0, p1, p1, q0, q1]) pos.push(v.x, v.y, v.z);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: mk.color, side: THREE.DoubleSide, depthTest: false, transparent: true, opacity: 0.95 }));
    m.renderOrder = 10;
    g.add(m);
  }
  return g;
}

// ------------------------------------------------------------------ part models
const ROLE_COLORS = ["#ea580c", "#f97316", "#c2410c", "#fb923c", "#9a3412"];
function solidMat(r, colour, selected, k = 0) {
  let c;
  if (r.hex) c = new THREE.Color(r.hex);                 // the solids table's colour (partmodels.js)
  else if (colour === "model") c = new THREE.Color(r.rgb[0] / 255, r.rgb[1] / 255, r.rgb[2] / 255);
  else c = new THREE.Color(r.role === "source" ? ROLE_COLORS[k % ROLE_COLORS.length] : r.role === "conductor" ? "#9aa5b4" : "#cbd5e1");
  const metal = colour === "role" ? r.role === "conductor" : (Math.max(...r.rgb) - Math.min(...r.rgb) < 30 && Math.max(...r.rgb) > 120);
  const m = r.role === "ignore"
    ? new THREE.MeshStandardMaterial({ color: c, transparent: true, opacity: 0.12, depthWrite: false, roughness: 0.8 })
    : fadeMat(c, 1, { metalness: metal ? 0.45 : 0.05, roughness: metal ? 0.35 : 0.6, side: THREE.DoubleSide });
  if (selected && r.id === selected) { m.emissive = new THREE.Color("#2563eb"); m.emissiveIntensity = 0.45; }
  return m;
}
/** One STEP part on its own. rows: [{id, pos (STEP mm, z up), idx, rgb}];
 *  STEP (x, y, z) is drawn as three (x, z, -y). group.userData.update()
 *  changes roles / colours / selection / explode in place. */
export function partScene(rows, { roles = {}, colour = "role", colours = {}, layers = {}, explode = 0, selected = null, marks = null, toModel = null,
  local = null } = {}) {
  const group = new THREE.Group();
  const all = new THREE.Box3();
  // local: the footprint's model transform (scale, rotate, offset) so the part
  // stands as KiCad places it; without it, the raw STEP frame (z up)
  const M = local?.M || [[1, 0, 0], [0, 1, 0], [0, 0, 1]], o = local?.off || [0, 0, 0];
  // STEP point -> footprint frame (M, o) -> scene (X, Z, -Y); shared by the solids and the pad marks
  const xf = (x, y, z) => {
    const X = M[0][0] * x + M[0][1] * y + M[0][2] * z + o[0];
    const Y = M[1][0] * x + M[1][1] * y + M[1][2] * z + o[1];
    const Z = M[2][0] * x + M[2][1] * y + M[2][2] * z + o[2];
    return [X, Z, -Y];
  };
  const meshes = rows.map((r) => {
    const n = r.pos.length / 3, out = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const p = xf(r.pos[3 * i], r.pos[3 * i + 1], r.pos[3 * i + 2]);
      out[3 * i] = p[0]; out[3 * i + 1] = p[1]; out[3 * i + 2] = p[2];
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(out, 3));
    g.setIndex(new THREE.BufferAttribute(r.idx, 1));
    g.computeVertexNormals();
    g.computeBoundingBox();
    all.union(g.boundingBox);
    const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial());
    m.userData.ref = r.id; m.userData.row = r;
    group.add(m);
    return m;
  });
  const centre = all.getCenter(new THREE.Vector3());
  const size = all.getSize(new THREE.Vector3()).length() || 1;
  // a faint board plane at z = 0 of the model
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(size * 1.3, size * 1.3), new THREE.MeshBasicMaterial({ color: "#5f8f6b", transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }));
  plane.rotation.x = -Math.PI / 2; plane.position.set(centre.x, 0, centre.z);
  group.add(plane);
  // pad marks: board point -> STEP model point (toModel) -> same transform as the solids
  if (marks?.length && toModel) group.add(padRings(marks, (bx, by) => { const p = xf(...toModel(bx, by)); return new THREE.Vector3(p[0], p[1], p[2]); }));
  const state = { roles, colour, colours, layers, explode, selected };
  const H = Math.max(all.max.y - all.min.y, 1e-6), span = Math.max(all.max.x - all.min.x, all.max.z - all.min.z, H);
  // explode: the solids lift apart in a stack, ordered by their tops (lead
  // frame, attach, die, then the moulding over them), each table group (the
  // leads, say) as one layer; the members of a group also spread out a little.
  function layout() {
    const tops = new Map();
    for (const m of meshes) {
      const L = state.layers[m.userData.row.id] ?? m.userData.row.id;
      tops.set(L, Math.max(tops.get(L) ?? -Infinity, m.geometry.boundingBox.max.y));
    }
    const order = [...tops.entries()].sort((a, b) => a[1] - b[1]).map(([L]) => L);
    // at explode 1 each layer's bottom clears the top of the layer below by gap
    const lo = new Map();
    for (const m of meshes) {
      const L = state.layers[m.userData.row.id] ?? m.userData.row.id;
      lo.set(L, Math.min(lo.get(L) ?? Infinity, m.geometry.boundingBox.min.y));
    }
    const gap = 0.5 * Math.max(H, 0.25 * span), lift = new Map();
    let top = -Infinity;
    for (const L of order) {
      const d = top === -Infinity ? 0 : Math.max(0, top + gap - lo.get(L));
      lift.set(L, d); top = tops.get(L) + d;
    }
    const e = state.explode, most = Math.max(0, ...lift.values());
    for (const m of meshes) {
      const L = state.layers[m.userData.row.id] ?? m.userData.row.id;
      const c = m.geometry.boundingBox.getCenter(new THREE.Vector3()).sub(centre);
      m.position.set(c.x * 0.25 * e, lift.get(L) * e, c.z * 0.25 * e);
    }
    group.position.y = -0.5 * most * e;     // keep the stack in view as it grows
  }
  group.userData.update = (o = {}) => {
    Object.assign(state, o);
    let k = 0;
    for (const m of meshes) {
      const id = m.userData.row.id;
      const r = { ...m.userData.row, role: state.roles[id] || "ignore", hex: state.colours[id] };
      m.material.dispose();
      m.material = solidMat(r, state.colour, state.selected, r.role === "source" ? k++ : 0);
    }
    layout();
  };
  group.userData.update();
  return group;
}

// ------------------------------------------------------------------ full mesh (painted)
const PART_SHADES = ["#ea580c", "#f97316", "#c2410c", "#fb923c", "#9a3412", "#fdba74"];
/** The whole mesh as one shell per body with its edges (like the Blender
 *  viewer). buffer: /api/mesh3d. Model frame x right, y up (board), z up;
 *  drawn as three (x, z_vis, -y). Thin layers are exaggerated by zScale;
 *  parts above / below the board keep their real height.
 *  group.userData.set({zScale, explode, edges, show: {kind: bool}, clip: {axis, t}}) */
export function meshScene(buffer, opts = {}) {
  const dv = new DataView(buffer);
  const hl = dv.getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, hl)));
  let off = 4 + hl;
  const X = new Float32Array(buffer, off, head.nodes * 3); off += head.nodes * 12;
  const T = new Uint32Array(buffer, off, head.triangles * 3); off += head.triangles * 12;
  const E = new Uint32Array(buffer, off, head.edges * 2);
  const t = head.thickness;
  const levels = head.levels || [];
  const rgb = (c) => new THREE.Color(c[0] / 255, c[1] / 255, c[2] / 255);
  const col = { copper: rgb(head.colors.copper), via: rgb(head.colors.via), dielectric: rgb(head.colors.dielectric),
    attach: rgb(head.colors.attach), source: rgb(head.colors.source) };
  const st = { zScale: 1, explode: 0, edges: true, show: {}, clip: null, ...opts };
  const plane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
  const group = new THREE.Group();
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < head.nodes; i++) { const x = X[3 * i], y = X[3 * i + 1]; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  const diag = Math.hypot(x1 - x0, y1 - y0);
  let k = 0;
  const map = new Int32Array(head.nodes).fill(-1);
  const parts = head.bodies.map((b) => {
    // rank in the stack-up for explode: the layer the body starts in; parts outside the board above/below
    let rank = 0;
    if (b.zmin >= t - 1e-6) rank = levels.length;
    else if (b.zmax <= 1e-6) rank = -1;
    else levels.forEach((l, i) => { if (l.z0 <= b.zmin + 1e-6) rank = i; });
    // compact vertex set of this body
    const verts = [];
    const idx = new Uint32Array(b.ntri * 3);
    for (let i = 0; i < idx.length; i++) {
      const v = T[b.tri0 * 3 + i];
      if (map[v] < 0) { map[v] = verts.length; verts.push(v); }
      idx[i] = map[v];
    }
    const eidx = new Uint32Array(b.ne * 2);
    for (let i = 0; i < eidx.length; i++) eidx[i] = map[E[b.e0 * 2 + i]];
    for (const v of verts) map[v] = -1;
    const src = Uint32Array.from(verts);
    const pos = new Float32Array(verts.length * 3);
    const c = b.kind === "part" ? new THREE.Color(PART_SHADES[k++ % PART_SHADES.length]) : col[b.kind] || col.dielectric;
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setIndex(new THREE.BufferAttribute(idx, 1));
    const m = fadeMat(c, b.kind === "dielectric" ? 0.85 : 1, { flatShading: true, side: THREE.DoubleSide,
      metalness: b.kind === "copper" || b.kind === "via" ? 0.3 : 0.05, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    m.clippingPlanes = [plane];
    const mesh = new THREE.Mesh(g, m);
    mesh.userData = { hover: true, body: b };
    const lg = new THREE.BufferGeometry();
    lg.setAttribute("position", g.attributes.position);
    lg.setIndex(new THREE.BufferAttribute(eidx, 1));
    const lm = new THREE.LineBasicMaterial({ color: c.clone().multiplyScalar(0.35), transparent: true, opacity: 0.55 });
    lm.clippingPlanes = [plane];
    const lines = new THREE.LineSegments(lg, lm);
    group.add(mesh); group.add(lines);
    return { b, rank, mesh, lines, pos, src, g, lg };
  });
  const zv = (z) => (z <= 0 ? z : z <= t ? z * st.zScale : t * st.zScale + (z - t));
  let air = null;                            // forced air: the air box (opts.air, /api/airbox)
  let airMesh = null;                        // the air mesh (opts.airMesh: {shell, cut} payloads, /api/air3d)
  function layoutAir() {
    if (air) { group.remove(air); air.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); }); air = null; }
    if (st.air && st.air.box) { air = airBoxGroup(st.air, zv); group.add(air); }
    if (airMesh) { group.remove(airMesh); airMesh.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); }); airMesh = null; }
    if (st.airMesh && (st.airMesh.shell || st.airMesh.cut)) { airMesh = airMeshGroup(st.airMesh, zv); group.add(airMesh); }
  }
  function layout() {
    layoutAir();
    const gap = st.explode * diag / 30;
    for (const p of parts) {
      const dz = p.rank * gap;
      for (let i = 0; i < p.src.length; i++) {
        const v = p.src[i];
        p.pos[3 * i] = X[3 * v]; p.pos[3 * i + 1] = zv(X[3 * v + 2]) + dz; p.pos[3 * i + 2] = -X[3 * v + 1];
      }
      p.g.attributes.position.needsUpdate = true;
      p.g.computeBoundingBox(); p.g.computeBoundingSphere();
      p.lg.computeBoundingSphere();
    }
  }
  function apply() {
    for (const p of parts) {
      const vis = st.show[p.b.kind] !== false;
      p.mesh.visible = vis; p.lines.visible = vis && st.edges;
    }
    if (air) air.visible = st.show.air !== false;
    if (airMesh) airMesh.visible = st.show.airmesh === true;
    // keep x <= c (x section) or model y <= c, i.e. three z >= -c (y section)
    if (st.clip && st.clip.axis === "x") { plane.normal.set(-1, 0, 0); plane.constant = x0 + (st.clip.t ?? 0.5) * (x1 - x0); }
    else if (st.clip && st.clip.axis === "y") { plane.normal.set(0, 0, 1); plane.constant = y0 + (st.clip.t ?? 0.5) * (y1 - y0); }
    else { plane.normal.set(-1, 0, 0); plane.constant = 1e9; }
  }
  let lastZ = null, lastEx = null;
  group.userData.set = (o = {}) => {
    Object.assign(st, o);
    if (st.zScale !== lastZ || st.explode !== lastEx) { layout(); lastZ = st.zScale; lastEx = st.explode; }
    apply();
  };
  group.userData.head = head;
  group.userData.labels = [];
  group.userData.bbox = { x0, x1, y0, y1 };
  // a new air-mesh cut (the section moved) without rebuilding the board
  group.userData.setAirMesh = (am) => { st.airMesh = { ...(st.airMesh || {}), ...am }; layoutAir(); apply(); };
  group.userData.set();
  return group;
}

// ------------------------------------------------------------------ air box (forced air)
/** The forced-air box around the board (GET /api/airbox: model mm), drawn
 *  in the mesh preview's frame (x, zv(z), -y): the box's edges, the inlet
 *  face (translucent) and arrows along the flow. Marked noFit: zoom-to-fit
 *  stays on the board. */
export function airBoxGroup(info, zv = (z) => z) {
  const g = new THREE.Group();
  g.userData.noFit = true;
  const [x0, y0, z0, x1, y1, z1] = info.box;
  const P = (x, y, z) => new THREE.Vector3(x, zv(z), -y);
  const C = [P(x0, y0, z0), P(x1, y0, z0), P(x1, y1, z0), P(x0, y1, z0), P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1)];
  const E = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]];
  const blue = 0x38bdf8;
  const lg = new THREE.BufferGeometry().setFromPoints(E.flatMap(([a, b]) => [C[a], C[b]]));
  g.add(new THREE.LineSegments(lg, new THREE.LineDashedMaterial({ color: blue, dashSize: 2, gapSize: 1.2, transparent: true, opacity: 0.8 })));
  g.children[0].computeLineDistances();
  const ax = info.axis, sg = info.sign;
  const at = sg > 0 ? info.box[ax] : info.box[ax + 3];           // the inlet face
  const o = 1 - ax;
  const q = (u, z) => (ax === 0 ? P(at, u, z) : P(u, at, z));
  const u0 = info.box[o], u1 = info.box[o + 3];
  const fg = new THREE.BufferGeometry().setFromPoints([q(u0, z0), q(u1, z0), q(u1, z1), q(u0, z0), q(u1, z1), q(u0, z1)]);
  g.add(new THREE.Mesh(fg, new THREE.MeshBasicMaterial({ color: blue, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false })));
  const dir = ax === 0 ? new THREE.Vector3(sg, 0, 0) : new THREE.Vector3(0, 0, -sg);
  // parts that make no heat but block the air: translucent grey boxes
  for (const ob of info.obstacles || []) {
    const [a0, b0, c0, a1, b1, c1] = ob.box;
    const bp = [P(a0, b0, c0), P(a1, b0, c0), P(a1, b1, c0), P(a0, b1, c0), P(a0, b0, c1), P(a1, b0, c1), P(a1, b1, c1), P(a0, b1, c1)];
    const F = [[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6], [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2], [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0]];
    const og = new THREE.BufferGeometry().setFromPoints(F.flat().map((i) => bp[i]));
    og.computeVertexNormals();
    const mats = obstacleMaterials(0.55);
    const om = new THREE.Mesh(og, mats.fill);
    om.userData = { hover: true, obstacle: ob, obstacleFill: 0.55 };
    g.add(om);
    const oe = new THREE.LineSegments(new THREE.EdgesGeometry(og), mats.edge);
    oe.userData = { obstacleEdge: true };
    g.add(oe);
  }
  // arrows from the inlet face to just short of the board's leading edge
  const lead = info.board ? (sg > 0 ? info.board[ax] : info.board[ax + 2]) : at + sg * 0.35 * (info.box[ax + 3] - info.box[ax]);
  const len = Math.max(0.85 * Math.abs(lead - at), 1);
  const head = Math.min(0.25 * len, 0.06 * (info.L || len));
  const zm = (info.thickness || 0) + 0.3 * (z1 - (info.thickness || 0));
  for (const f of [0.25, 0.5, 0.75]) {
    const a = new THREE.ArrowHelper(dir, q(u0 + f * (u1 - u0), zm), len, blue, head, 0.5 * head);
    g.add(a);
  }
  return g;
}

// ------------------------------------------------------------------ air mesh and air sections (airview.py payloads)
/** Parse an /api/air3d payload: header, positions, values, triangles, line
 *  segments and arrow segments (see kitherm/airview.py). */
export function parseAir(buffer) {
  const dv = new DataView(buffer);
  const hl = dv.getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, hl)));
  let off = 4 + hl;
  const pos = new Float32Array(buffer, off, head.nodes * 3); off += head.nodes * 12;
  let vals = null;
  if (head.values) { vals = new Float32Array(buffer, off, head.nodes); off += head.nodes * 4; }
  const tris = new Uint32Array(buffer, off, head.triangles * 3); off += head.triangles * 12;
  const lines = new Float32Array(buffer, off, head.lines * 6); off += head.lines * 24;
  const arrows = new Float32Array(buffer, off, head.arrows * 6);
  return { head, pos, vals, tris, lines, arrows };
}
const AIRMESH_COLORS = { walls: 0x94a3b8, board: 0x0d9488, parts: 0xea580c, cut: 0x2563eb };
/** The air mesh in the mesh preview (frame (x, zv(z), -y)): the box walls,
 *  the faces shared with the board and the parts (shell) and a cut through
 *  the volume (cut), as wireframes. Marked noFit. */
export function airMeshGroup({ shell, cut }, zv = (z) => z) {
  const g = new THREE.Group();
  g.userData.noFit = true;
  const seg = (arr, i0, i1, color, opacity) => {
    const n = i1 - i0, P = new Float32Array(n * 6);
    for (let i = 0; i < n * 2; i++) {
      const k = 3 * (2 * i0 + i);
      P[3 * i] = arr[k]; P[3 * i + 1] = zv(arr[k + 2]); P[3 * i + 2] = -arr[k + 1];
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(P, 3));
    const ls = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false }));
    ls.userData.noFit = true;
    return ls;
  };
  if (shell) {
    const a = parseAir(shell);
    for (const [k, [i0, i1]] of Object.entries(a.head.groups || {}))
      g.add(seg(a.lines, i0, i1, AIRMESH_COLORS[k] || 0x888888, k === "walls" ? 0.22 : 0.5));
  }
  if (cut) {
    const a = parseAir(cut);
    g.add(seg(a.lines, 0, a.head.lines, AIRMESH_COLORS.cut, 0.55));
    g.userData.cutHead = a.head;
  }
  return g;
}
/** A section of the air (temperature or speed) with in-plane velocity
 *  arrows, in the results frame (x - cx, z * zScale, y - cy). opts: cx, cy,
 *  zScale, lo, hi (colour range), field. Marked noFit; hover through
 *  hitAirValue. */
export function airSliceGroup(buffer, { cx = 0, cy = 0, zScale = 1, lo = null, hi = null, arrows = true, opacity = 0.9 } = {}) {
  const a = parseAir(buffer);
  const { head, pos, vals, tris } = a;
  const n = head.nodes;
  const paint = head.field === "speed" ? viridis3 : cmap3;
  const l = lo ?? head.T_min, h = hi ?? head.T_max;
  // air temperature: the air at the inlet temperature nearly see-through, the
  // warm air opaque (the board and the plume stay visible); speed: even
  const P = new Float32Array(n * 3), C = new Float32Array(n * 4), rgb = new Float32Array(3);
  const fade = head.field !== "speed";
  // colour (and, for temperature, opacity) on the range l..h: kept so the
  // section can follow the board's colour range (recolor below)
  const colour = (l_, h_) => {
    const tl = head.T_in_C ?? l_;
    for (let i = 0; i < n; i++) {
      paint(Math.min(Math.max((vals[i] - l_) / Math.max(h_ - l_, 1e-12), 0), 1), rgb, 0);
      C[4 * i] = rgb[0]; C[4 * i + 1] = rgb[1]; C[4 * i + 2] = rgb[2];
      const w = Math.min(Math.max((vals[i] - tl) / Math.max(h_ - tl, 1e-12), 0), 1);
      C[4 * i + 3] = fade ? 0.12 + 0.88 * Math.sqrt(w) : opacity;
    }
  };
  for (let i = 0; i < n; i++) {
    P[3 * i] = pos[3 * i] - cx; P[3 * i + 1] = pos[3 * i + 2] * zScale; P[3 * i + 2] = pos[3 * i + 1] - cy;
  }
  colour(l, h);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(P, 3));
  geo.setAttribute("color", new THREE.BufferAttribute(C, 4));
  geo.setIndex(new THREE.BufferAttribute(tris, 1));
  const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true,
    depthWrite: false, polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 }));
  mesh.userData = { hover: true, air: true, vals, field: head.field, unit: head.unit, noFit: true };
  const g = new THREE.Group();
  g.userData = { noFit: true, head, lo: l, hi: h };
  // recolour in place for a new colour range (the board's, when it changes)
  g.userData.recolor = (l_, h_) => {
    colour(l_, h_);
    geo.attributes.color.needsUpdate = true;
    g.userData.lo = l_; g.userData.hi = h_;
  };
  g.add(mesh);
  if (arrows && head.arrows) {
    const A = a.arrows, m = head.arrows, L = new Float32Array(m * 18);
    for (let i = 0; i < m; i++) {
      const p0 = new THREE.Vector3(A[6 * i] - cx, A[6 * i + 2] * zScale, A[6 * i + 1] - cy);
      const p1 = new THREE.Vector3(A[6 * i + 3] - cx, A[6 * i + 5] * zScale, A[6 * i + 4] - cy);
      const d = p1.clone().sub(p0), len = d.length();
      const side = new THREE.Vector3().crossVectors(d, Math.abs(d.y) > 0.9 * len ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0)).normalize().multiplyScalar(0.18 * len);
      const back = p1.clone().sub(d.clone().multiplyScalar(0.3));
      const pts = [p0, p1, p1, back.clone().add(side), p1, back.clone().sub(side)];
      pts.forEach((q, k) => { L[18 * i + 3 * k] = q.x; L[18 * i + 3 * k + 1] = q.y; L[18 * i + 3 * k + 2] = q.z; });
    }
    // each arrow dark or light against what is under its tail: the section's
    // colour there (with its transparency) over the view's background
    const under = new Float32Array(m * 4);
    for (let i = 0; i < m; i++) {
      const x = L[18 * i], y = L[18 * i + 1], z = L[18 * i + 2];
      let best = Infinity, bi = 0;
      for (let j = 0; j < n; j++) {
        const dx = P[3 * j] - x, dy = P[3 * j + 1] - y, dz = P[3 * j + 2] - z, d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < best) { best = d2; bi = j; }
      }
      under.set(C.subarray(4 * bi, 4 * bi + 4), 4 * i);
    }
    const ag = new THREE.BufferGeometry();
    ag.setAttribute("position", new THREE.BufferAttribute(L, 3));
    ag.setAttribute("color", new THREE.BufferAttribute(new Float32Array(m * 18), 3));
    const ls = new THREE.LineSegments(ag, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.85 }));
    ls.userData = { noFit: true, airArrows: true, under };
    inkArrows(ls);
    g.add(ls);
  }
  return g;
}
// the theme: <html data-theme>, else the computer's setting (as charts.js)
export function darkTheme() {
  const t = document.documentElement.dataset.theme;
  return t ? t === "dark" : !!window.matchMedia?.("(prefers-color-scheme: dark)").matches;
}
// the parts in the air's way: light grey see-through boxes with dark edges in the
// light theme; in the dark one a solid slate with light edges (light grey over a dark
// background turns milky, and dark edges vanish)
function obstacleLook(lightOpacity) {
  return darkTheme() ? { fill: 0x475569, opacity: 0.85, edge: 0xcbd5e1 } : { fill: 0x9ca3af, opacity: lightOpacity, edge: 0x4b5563 };
}
export function obstacleMaterials(lightOpacity = 0.7) {
  const k = obstacleLook(lightOpacity);
  return { fill: new THREE.MeshStandardMaterial({ color: k.fill, transparent: true, opacity: k.opacity, roughness: 0.9 }),
    edge: new THREE.LineBasicMaterial({ color: k.edge }) };
}
/** Re-apply the obstacle boxes' theme colours in a group (no rebuild). */
export function recolorObstacles(group) {
  group?.traverse((o) => {
    const u = o.userData || {};
    if (u.obstacleFill) { const k = obstacleLook(u.obstacleFill); o.material.color.setHex(k.fill); o.material.opacity = k.opacity; }
    else if (u.obstacleEdge) o.material.color.setHex(obstacleLook(0.7).edge);
  });
}
// the 3D views' background (--inset) as linear-ish 0..1 RGB
function insetRGB() {
  const v = css("--inset"), m = /^#?([0-9a-f]{6})$/i.exec(v);
  if (!m) return [0.96, 0.96, 0.97];
  const k = parseInt(m[1], 16);
  return [(k >> 16 & 255) / 255, (k >> 8 & 255) / 255, (k & 255) / 255];
}
const INK_DARK = [0.067, 0.094, 0.153], INK_LIGHT = [0.953, 0.957, 0.965];     // #111827, #f3f4f6
function inkArrows(ls) {
  const u = ls.userData.under, col = ls.geometry.attributes.color, bg = insetRGB(), m = u.length / 4;
  for (let i = 0; i < m; i++) {
    const a = u[4 * i + 3], r = u[4 * i] * a + bg[0] * (1 - a), gg = u[4 * i + 1] * a + bg[1] * (1 - a), b = u[4 * i + 2] * a + bg[2] * (1 - a);
    const ink = 0.2126 * r + 0.7152 * gg + 0.0722 * b > 0.5 ? INK_DARK : INK_LIGHT;
    for (let k = 0; k < 6; k++) col.array.set(ink, 18 * i + 3 * k);
  }
  col.needsUpdate = true;
}
/** Recolour the air sections' arrows in a group after a theme change (no rebuild). */
export function recolorAirArrows(group) {
  group?.traverse((o) => { if (o.userData && o.userData.airArrows) inkArrows(o); });
}
/** The air's value at a raycast hit on an air section (barycentric). */
export function hitAirValue(hit) {
  const o = hit.object, f = hit.face, p = o.geometry.attributes.position, v = o.userData.vals;
  const tri = new THREE.Triangle(new THREE.Vector3().fromBufferAttribute(p, f.a), new THREE.Vector3().fromBufferAttribute(p, f.b), new THREE.Vector3().fromBufferAttribute(p, f.c));
  const w = tri.getBarycoord(o.worldToLocal(hit.point.clone()), new THREE.Vector3());
  return w.x * v[f.a] + w.y * v[f.b] + w.z * v[f.c];
}

// ------------------------------------------------------------------ stack-up scene
/** Layer cake, not to scale (thin layers drawn thicker so they can be read).
 *  layers: [{name, type, thickness, material, k}] top -> bottom;
 *  extra: optional heat-source {body:{t,k}, attach:{t,k}, label, color}. */
export function stackScene(layers, extra, { toScale = false, vias = [] } = {}) {
  const group = new THREE.Group();
  const labels = [], side = [];   // side: the layer labels on the right, spread apart below
  const W = 10, D = 6;
  const tmax = Math.max(...layers.map((l) => l.thickness));
  const vis = (t) => (toScale ? (t / tmax) * 3 : 0.75 + 1.25 * Math.sqrt(t / tmax));
  let y = 0;
  const rows = [...layers].reverse();                       // bottom -> top
  const add = (h, color, x0, x1, label, opts = {}) => {
    const g = new THREE.BoxGeometry(x1 - x0, h, D);
    const m = new THREE.Mesh(g, fadeMat(color, 1, opts));   // follows the opacity slider
    m.position.set((x0 + x1) / 2, y + h / 2, 0);
    group.add(m);
    const e = new THREE.LineSegments(new THREE.EdgesGeometry(g), new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.25 }));
    e.position.copy(m.position);
    group.add(e);
    const lb = { pos: new THREE.Vector3(W / 2 + 0.45, y + h / 2, D / 2), html: label, cls: "stk", y0: y + h / 2, xe: x1 };
    labels.push(lb); side.push(lb);
    y += h;
  };
  const cuY = {};   // copper layer name -> [bottom, top] in the scene
  for (const l of rows) {
    const h = vis(l.thickness);
    if (l.type === "copper") cuY[l.name] = [y, y + h];
    const copper = l.type === "copper";
    add(h, copper ? "#c8834a" : "#5f8f6b", -W / 2, W / 2,
      `<b>${l.name}</b> · ${fmtT(l.thickness)} · ${l.material || (copper ? "copper" : "dielectric")} · <b>${l.k}</b> W/mK`,
      copper ? { metalness: 0.4, roughness: 0.35 } : {});
  }
  const boardTop = y;
  // each via type (drill + layer span) as a cross-section cut at the front face: copper barrel
  // walls, the fill (or empty hole) between them; the model treats it as a solid prism with k_eff
  const dmax = Math.max(...vias.map((v) => v.drill), 0.01), boardTopY = y;
  let xNext = -W / 2 + 0.25;   // left edge of the next via's pad: types side by side, pads apart
  vias.forEach((v, i) => {
    const a = cuY[v.from], c = cuY[v.to];
    if (!a || !c) return;
    const yTop = Math.max(a[1], c[1]), yBot = Math.min(a[0], c[0]), h = yTop - yBot;
    const r = 0.25 + 0.3 * (v.drill / dmax), x = xNext + r * 1.9, z = D / 2 + 0.004;
    xNext = x + r * 1.9 + 0.35;
    const wall = Math.max(0.05, Math.min(r, (v.plating / v.drill) * 2 * r));
    const face = (w, cx, color) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide }));
      m.position.set(cx, yBot + h / 2, z); group.add(m);
    };
    face(wall, x - r + wall / 2, "#e2a35c");
    face(wall, x + r - wall / 2, "#e2a35c");
    const core = 2 * r - 2 * wall;
    if (core > 0) face(core, x, v.fill >= 100 ? "#e2a35c" : v.fill > 0 ? "#8b8f96" : "#15181d");
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(2 * r, h)), new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.5 }));
    edge.position.set(x, yBot + h / 2, z + 0.001); group.add(edge);
    // the back half of the round 8-sided barrel (seen from above and through the faded board)
    const cu = mat("#e2a35c", { metalness: 0.55, roughness: 0.3 });
    const half = (rad, hh, yc, mtl) => {
      const g = new THREE.CylinderGeometry(rad, rad, hh, 4, 1, false, Math.PI / 2, Math.PI);   // 8-sided, back half
      const m = new THREE.Mesh(g, mtl); m.position.set(x, yc, D / 2); group.add(m);
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(g), new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.35 }));
      e.position.copy(m.position); group.add(e);
    };
    half(r, h + 0.01, yBot + h / 2, cu);
    // pads (annular rings) on every copper layer the via connects, cut at the front face too
    const rp = r * 1.9;
    for (const [nm, [y0, y1]] of Object.entries(cuY)) {
      if (y0 < yBot - 1e-6 || y1 > yTop + 1e-6) continue;
      const ph = y1 - y0, yc = (y0 + y1) / 2;   // the pad lies in its copper layer
      half(rp, ph, yc, cu);
      for (const s of [-1, 1]) {
        const m = new THREE.Mesh(new THREE.PlaneGeometry(rp - r, ph), new THREE.MeshBasicMaterial({ color: "#e2a35c", side: THREE.DoubleSide }));
        m.position.set(x + s * (r + (rp - r) / 2), yc, z); group.add(m);
      }
    }
    labels.push({ pos: new THREE.Vector3(-1.5, -0.9 - i * 0.75, D / 2), cls: "stk",
      html: `<b>${v.label || v.kind + " via"}</b> ${v.from}–${v.to} · ⌀${v.drill.toFixed(2)} mm · ${v.n}× · k<sub>eff</sub> <b>${Math.round(v.k)}</b> W/mK` });
    if (i === vias.length - 1) labels.push({ pos: new THREE.Vector3(-1.5, -0.9 - (i + 1) * 0.75, D / 2), cls: "stk",
      html: `cut as built (${Math.round(v.plating * 1000)} µm plating, ${v.fill > 0 ? `fill ${v.fill} W/mK` : "empty"}); ${typeof isVoxel === "function" && isVoxel() ? "filling their share of each grid cell (voxel method)" : "modelled as solid 8-sided prisms"}` });
  });
  if (extra) {
    const x0 = -2.2, x1 = 2.2;
    if (extra.attach && extra.attach.t > 0) add(vis(extra.attach.t), "#a3a3a3", x0, x1,
      `<b>attach</b> (${extra.ref}) · ${fmtT(extra.attach.t)} · <b>${extra.attach.k}</b> W/mK`, { metalness: 0.3 });
    add(vis(extra.body.t), extra.color, x0 + 0.4, x1 - 0.4,
      `<b>${extra.ref}</b> body · ${fmtT(extra.body.t)} · <b>${extra.body.k}</b> W/mK · ${extra.power} W`);
  }
  // spread the layer labels so no two overlap (thin layers drawn to scale), with a leader line
  // from each layer's real height to its label
  const gap = 0.8;
  side.sort((a, b) => a.y0 - b.y0);
  const ys = side.map((l) => l.y0);
  for (let i = 1; i < ys.length; i++) ys[i] = Math.max(ys[i], ys[i - 1] + gap);
  const shift = (side.length ? (side[0].y0 + side[side.length - 1].y0) / 2 - (ys[0] + ys[ys.length - 1]) / 2 : 0);
  const pts = [];
  side.forEach((l, i) => {
    l.pos.y = ys[i] + shift;
    if (Math.abs(l.pos.y - l.y0) > 0.02) pts.push(l.xe + 0.05, l.y0, D / 2, l.pos.x - 0.08, l.pos.y, D / 2);
  });
  if (pts.length) {
    const lg = new THREE.BufferGeometry(); lg.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    group.add(new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: 0x9aa4b2, transparent: true, opacity: 0.7 })));
  }
  for (const l of side) { delete l.y0; delete l.xe; }
  // invisible spacer so the camera fit leaves room for the labels on the right
  const spacer = new THREE.Mesh(new THREE.BoxGeometry(11, 0.01, 0.01), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }));
  spacer.position.set(W / 2 + 5.5, y / 2, D / 2);
  group.add(spacer);
  group.userData.labels = labels;
  return group;
}
function fmtT(t) { return t < 1 ? `${Math.round(t * 1000)} µm` : `${t.toFixed(2)} mm`; }

// ------------------------------------------------------------------ colour map
const CMAP = [[0, 0, 4], [40, 11, 84], [101, 21, 110], [159, 42, 99], [212, 72, 66], [245, 125, 21], [250, 193, 39], [252, 255, 164]];
// the heat-transfer coefficient map (Results > h): viridis, as the natural-convection deck
const VIRIDIS = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
export function viridis(t) {
  t = Math.max(0, Math.min(1, t)) * (VIRIDIS.length - 1);
  const i = Math.min(VIRIDIS.length - 2, Math.floor(t)), f = t - i, a = VIRIDIS[i], b = VIRIDIS[i + 1];
  return [0, 1, 2].map((k) => a[k] + (b[k] - a[k]) * f);
}
function viridis3(t, out, o) {
  if (!Number.isFinite(t)) { out[o] = out[o + 1] = out[o + 2] = Math.pow(0.55, 2.2); return; }   // no convection here: grey
  const c = viridis(t);
  for (let k = 0; k < 3; k++) out[o + k] = Math.pow(c[k] / 255, 2.2);
}
function cmap3(t, out, o) {
  t = Math.max(0, Math.min(1, t)) * (CMAP.length - 1);
  const i = Math.min(CMAP.length - 2, Math.floor(t)), f = t - i, a = CMAP[i], b = CMAP[i + 1];
  // three.js vertex colours are linear; convert from sRGB so the map matches the 2D view
  for (let k = 0; k < 3; k++) out[o + k] = Math.pow((a[k] + (b[k] - a[k]) * f) / 255, 2.2);
}

// ------------------------------------------------------------------ results scene
/** Boundary surface coloured by temperature, from the binary /api/view3d payload. */
export function resultsScene(buffer, { zScale = 1, range = null } = {}) {
  const head0 = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, new DataView(buffer).getUint32(0, true))));
  const paint = head0.field === "h" ? viridis3 : cmap3;
  const dv = new DataView(buffer);
  const hl = dv.getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, hl)));
  let off = 4 + hl;
  const n = head.nodes, m = head.triangles;
  const pos = new Float32Array(buffer, off, n * 3); off += n * 12;
  const T = new Float32Array(buffer, off, n); off += n * 4;
  const idx = new Uint32Array(buffer, off, m * 3);
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) { const x = pos[3 * i], y = pos[3 * i + 1]; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const P = new Float32Array(n * 3), C = new Float32Array(n * 3);
  let lo = head.T_min, hi = head.T_max > head.T_min ? head.T_max : head.T_min + 1e-9;
  if (range && range.lo !== undefined && range.hi > range.lo) { lo = range.lo; hi = range.hi; }
  for (let i = 0; i < n; i++) {
    P[3 * i] = pos[3 * i] - cx; P[3 * i + 1] = pos[3 * i + 2] * zScale; P[3 * i + 2] = pos[3 * i + 1] - cy;
    paint((T[i] - lo) / (hi - lo), C, 3 * i);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(P, 3));
  g.setAttribute("color", new THREE.BufferAttribute(C, 3));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  g.computeVertexNormals();
  const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.8, metalness: 0, side: THREE.DoubleSide }));
  mesh.material.userData.fade = 1;
  mesh.userData.hover = true;
  const group = new THREE.Group();
  group.add(mesh);
  group.userData = { labels: [], head, T, cx, cy, zScale, lo, hi };
  // recolour in place for a new colour range (no reload, no rebuild)
  group.userData.recolor = (l, h) => {
    const c = g.attributes.color.array;
    for (let i = 0; i < n; i++) paint((T[i] - l) / Math.max(h - l, 1e-12), c, 3 * i);
    g.attributes.color.needsUpdate = true;
    group.userData.lo = l; group.userData.hi = h;
  };
  return group;
}
/** Temperature at a raycast hit on the results surface (barycentric). */
export function hitTemperature(group, hit) {
  const { T } = group.userData;
  const f = hit.face, g = hit.object.geometry, p = g.attributes.position;
  const tri = new THREE.Triangle(new THREE.Vector3().fromBufferAttribute(p, f.a), new THREE.Vector3().fromBufferAttribute(p, f.b), new THREE.Vector3().fromBufferAttribute(p, f.c));
  const local = hit.object.worldToLocal(hit.point.clone());
  const w = tri.getBarycoord(local, new THREE.Vector3());
  return w.x * T[f.a] + w.y * T[f.b] + w.z * T[f.c];
}
