"use strict";
// Compact explanations. The steps carry a lot of useful text: the right-hand
// column of the form tables and long notes under the boxes. By default the
// long ones are hidden behind a small ⓘ that opens them in a popover;
// "Show explanations" (Settings › Appearance, or ⓘ in the top bar) shows them
// all in place, as before. Remembered per browser (localStorage "kt_explain").
//
// Nothing is moved: long hints only get the class "long" (hidden by CSS in the
// compact view) and their row or box gets an ⓘ. The popover copies the hint's
// current HTML when it opens, so hints the code rewrites stay right.
(() => {
  const LONG_CELL = 60;       // a form row's hint longer than this hides behind ⓘ
  const LONG_PARA = 160;      // a box's note longer than this hides behind the box's ⓘ
  // live status lines: always visible
  const KEEP = new Set(["solverInfo", "spartaInfo", "runPlan", "meshState", "swInfo6", "mAutoWhy", "mpInfo",
    "studyHint", "r3dNote", "voxSolver"]);
  const skip = (el) => !!(el.id && KEEP.has(el.id)) || el.closest(".warnc, .joberr, .problems, .log, [data-keep], #infoPop, .tip");
  const text = (el) => (el.textContent || "").replace(/ⓘ/g, "").replace(/\s+/g, " ").trim();

  // ---- the mode
  const explainNow = () => { try { return localStorage.getItem("kt_explain") === "1"; } catch (e) { return false; } };
  function setExplain(on, save = true) {
    document.body.classList.toggle("explain", on);
    if (save) { try { localStorage.setItem("kt_explain", on ? "1" : "0"); } catch (e) { /* no storage */ } }
    const cb = document.getElementById("explainOn");
    if (cb) cb.checked = on;
    const b = document.getElementById("explainBtn");
    if (b) { b.setAttribute("aria-pressed", on ? "true" : "false"); b.title = on ? "Hide the explanations (ⓘ opens each one)" : "Show all explanations"; }
    closePop();
  }

  // ---- marking
  const infoBtn = (label) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "info"; b.textContent = "ⓘ";
    b.setAttribute("aria-label", "About: " + label); b.setAttribute("aria-expanded", "false");
    return b;
  };
  function markCell(td) {
    if (skip(td)) return;
    const long = td.classList.contains("why") || text(td).length > LONG_CELL;
    td.classList.toggle("long", long);
    const tr = td.parentElement, first = tr && tr.cells[0];
    if (!first || first === td) return;
    let b = first.querySelector("button.info[data-for='row']");
    if (long && !b) {
      b = infoBtn(text(first) || "this setting");
      b.dataset.for = "row";
      // keep the ⓘ on the line of the label's last word
      const last = first.lastChild;
      if (last && last.nodeType === 3 && last.textContent.trim()) {
        const m = last.textContent.match(/^([\s\S]*?)(\S+)\s*$/);
        const span = document.createElement("span");
        span.className = "nowrap";
        last.textContent = m[1];
        span.append(m[2], b);
        first.appendChild(span);
      } else first.appendChild(b);
    }
    if (b) b.hidden = !long;
  }
  function markBox(box) {
    const paras = [...box.querySelectorAll(":scope > p.hint, :scope > div > p.hint, :scope > .vform ~ p.hint")]
      .filter((p) => !p.id && !skip(p) && p.closest(".box") === box);
    let any = false;
    for (const p of paras) {
      const long = text(p).length > LONG_PARA;
      p.classList.toggle("long", long);
      any = any || long;
    }
    const head = box.querySelector(":scope > h3, :scope > .row > h3, :scope > summary");
    if (!head) return;
    let b = head.querySelector(":scope > button.info[data-for='box']");
    if (any && !b) {
      b = infoBtn(text(head) || "this box");
      b.dataset.for = "box";
      head.appendChild(b);
    }
    if (b) b.hidden = !any;
  }
  // a long hint anywhere else (cards, the forced-air form, results): an ⓘ in
  // its place. Not one that holds controls (hiding it would hide them)
  function markLoose(el) {
    if (el.id || skip(el) || el.closest("table.form, table.data") || el.querySelector("input, select, textarea, button")) return;
    const box = el.closest(".box");
    if (el.matches("p.hint") && box && el.parentElement && (el.parentElement === box || el.parentElement.parentElement === box)) return;  // the box's ⓘ
    const long = text(el).length > LONG_PARA;
    el.classList.toggle("long", long);
    const h2 = el.previousElementSibling && el.previousElementSibling.tagName === "H2" ? el.previousElementSibling : null;
    let b = h2 ? h2.querySelector(":scope > button.info[data-for='h2next']") : el.previousElementSibling;
    if (!(b && b.matches("button.info[data-for='next'], button.info[data-for='h2next']"))) b = null;
    if (long && !b) {
      b = infoBtn(h2 ? text(h2) : "this note");
      if (h2) { b.dataset.for = "h2next"; h2.appendChild(b); }     // a step's introduction: ⓘ by the step's title
      else { b.dataset.for = "next"; el.before(b); }
    }
    if (b) b.hidden = !long;
  }
  function hintify(root) {
    if (!root || root.nodeType !== 1) return;
    const cells = root.matches?.("table.form td.hint, td.hint.why") ? [root] : root.querySelectorAll("table.form td.hint, table.data td.hint.why");
    cells.forEach(markCell);
    const boxes = new Set();
    const b0 = root.closest?.(".box");
    if (b0) boxes.add(b0);
    root.querySelectorAll?.(".box").forEach((b) => boxes.add(b));
    boxes.forEach(markBox);
    const loose = root.matches?.(".hint") ? [root] : root.querySelectorAll?.(".step .hint:not(td)") || [];
    loose.forEach(markLoose);
    document.querySelectorAll("button.info[data-src]").forEach((b) => { b.hidden = !document.querySelector(b.dataset.src); });
  }

  // ---- the popover
  let pop = null, owner = null;
  function ensurePop() {
    if (pop) return pop;
    pop = document.createElement("div");
    pop.id = "infoPop"; pop.className = "infopop"; pop.hidden = true;
    pop.setAttribute("role", "dialog"); pop.setAttribute("aria-modal", "false");
    document.body.appendChild(pop);
    pop.addEventListener("click", (e) => {
      const go = e.target.closest("[data-go]");
      if (go) { e.preventDefault(); closePop(); if (typeof setStep === "function") setStep(+go.dataset.go); }
    });
    return pop;
  }
  function sourceHtml(btn) {
    if (btn.dataset.for === "row") {
      const tr = btn.closest("tr");
      const td = tr && [...tr.cells].reverse().find((c) => c.classList.contains("hint"));
      return td ? td.innerHTML : "";
    }
    if (btn.dataset.for === "box") {
      const box = btn.closest(".box, details");
      return box ? [...box.querySelectorAll("p.hint.long")].filter((p) => p.closest(".box, details") === box)
        .map((p) => `<p>${p.innerHTML}</p>`).join("") : "";
    }
    if (btn.dataset.for === "h2next") return btn.parentElement.nextElementSibling ? btn.parentElement.nextElementSibling.innerHTML : "";
    if (btn.dataset.for === "next") return btn.nextElementSibling ? btn.nextElementSibling.innerHTML : "";
    if (btn.dataset.src) {        // a part of a live line (e.g. the run plan's detail)
      const el = document.querySelector(btn.dataset.src);
      return el ? el.innerHTML.replace(/^\s*·\s*/, "") : "";
    }
    if (btn.dataset.html) return btn.dataset.html;
    const t = btn.dataset.tip || btn.closest("[title]")?.getAttribute("title") || "";
    return t.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  }
  function place(btn) {
    const r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = window.innerHeight;
    pop.style.left = "0px"; pop.style.top = "0px";
    const w = pop.offsetWidth, h = pop.offsetHeight, m = 8;
    let x = Math.min(Math.max(m, r.left - 12), vw - w - m);
    let y = r.bottom + 6;
    if (y + h > vh - m && r.top - h - 6 > m) y = r.top - h - 6;
    pop.style.left = `${x + window.scrollX}px`; pop.style.top = `${y + window.scrollY}px`;
  }
  function openPop(btn) {
    ensurePop();
    if (owner === btn) { closePop(); return; }
    closePop();
    const html = sourceHtml(btn);
    if (!html) return;
    pop.innerHTML = html;
    pop.hidden = false;
    owner = btn; btn.setAttribute("aria-expanded", "true");
    place(btn);
    const a = pop.querySelector("a[href], button");
    if (a) a.focus({ preventScroll: true });
  }
  function closePop(refocus) {
    if (!pop || pop.hidden) return;
    pop.hidden = true; pop.innerHTML = "";
    if (owner) { owner.setAttribute("aria-expanded", "false"); if (refocus) owner.focus({ preventScroll: true }); }
    owner = null;
  }

  // ---- wiring
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button.info");
    if (b) { e.preventDefault(); e.stopPropagation(); openPop(b); return; }
    if (pop && !pop.hidden && !pop.contains(e.target)) closePop();
    if (e.target.closest("#steps button")) closePop();
  }, true);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePop(true); });
  window.addEventListener("resize", () => closePop());
  window.addEventListener("scroll", () => { if (owner) place(owner); }, { passive: true });

  let queued = new Set(), raf = 0;
  const flush = () => { raf = 0; const q = queued; queued = new Set(); q.forEach((n) => { if (n.isConnected) hintify(n); }); };
  const mo = new MutationObserver((recs) => {
    for (const r of recs) {
      let n = r.type === "characterData" ? r.target.parentElement : r.target;
      if (!n || n.nodeType !== 1 || n.closest?.("#infoPop")) continue;
      if (r.type === "childList" && [...r.addedNodes].every((x) => x.nodeType === 1 && x.matches?.("button.info"))) continue;
      queued.add(n.closest("td.hint") || n);
    }
    if (queued.size && !raf) raf = requestAnimationFrame(flush);
  });
  function start() {
    setExplain(explainNow(), false);
    const cb = document.getElementById("explainOn");
    if (cb) cb.onchange = () => setExplain(cb.checked);
    const b = document.getElementById("explainBtn");
    if (b) b.onclick = () => setExplain(!document.body.classList.contains("explain"));
    hintify(document.body);
    mo.observe(document.querySelector(".layout") || document.body, { childList: true, subtree: true, characterData: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  window.KT_HINTS = { hintify, setExplain, openPop, closePop };
})();
