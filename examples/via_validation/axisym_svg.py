"""Inline SVG diagrams for axisym_slides.py: the thermal-resistance ladder of a
via cell, the 2D-cell workflow, the decision flowchart and the via-block
concept. Plain strings; every number is passed in by the caller."""
from __future__ import annotations

FONT = 'font-family="Inter,system-ui,sans-serif"'
INK, INK2, MUTED = "#1d2330", "#5b6472", "#98a2b3"
ORANGE, PURPLE, BLUE, GREEN, ACCENT = "#eb6834", "#6250d6", "#2a78d6", "#1baf7a", "#c2410c"
CU, FR4, LID = "#c97b2b", "#4ca34c", "#9aa0aa"


def _box(x, y, w, h, fill, text, sub="", tc=INK, stroke="none", rx=10, fs=15):
    s = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
    lines = text.split("\n")
    ty = y + h / 2 - (len(lines) - 1) * fs * 0.6 - (fs * 0.55 if sub else 0) + fs * 0.35
    for i, t in enumerate(lines):
        s += f'<text x="{x + w / 2}" y="{ty + i * fs * 1.2}" text-anchor="middle" font-size="{fs}" font-weight="700" fill="{tc}">{t}</text>'
    if sub:
        for i, t in enumerate(sub.split("\n")):
            s += (f'<text x="{x + w / 2}" y="{ty + len(lines) * fs * 1.2 + i * 14 + 2}" text-anchor="middle" '
                  f'font-size="12.5" fill="{INK2 if tc == INK else tc}">{t}</text>')
    return s


def _arrow(x1, y1, x2, y2, color=INK2, label="", lx=None, ly=None, w=2):
    s = f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{w}" marker-end="url(#ah)"/>'
    if label:
        s += f'<text x="{lx if lx is not None else (x1 + x2) / 2 + 6}" y="{ly if ly is not None else (y1 + y2) / 2 - 6}" font-size="13" font-weight="700" fill="{color}">{label}</text>'
    return s


DEFS = (f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{INK2}"/></marker></defs>')


def _res(x, y, w, h, color, label, value):
    """A resistor drawn as a box on a vertical wire, label left, value right."""
    return (f'<rect x="{x - w / 2}" y="{y}" width="{w}" height="{h}" rx="4" fill="#fff" stroke="{color}" stroke-width="2.5"/>'
            f'<text x="{x}" y="{y + h / 2 + 5}" text-anchor="middle" font-size="13" font-weight="700" fill="{color}">{value}</text>'
            f'<text x="{x - w / 2 - 8}" y="{y + h / 2 + 5}" text-anchor="end" font-size="13" fill="{INK2}">{label}</text>')


def ladder(v: dict) -> str:
    """Thermal-resistance network of the baseline via cell, and the totals.
    v: R_lid, R_cu, R_barrel, R_fr4, R_par, R_ladder, R_ref, R_area, R_cal (K/W)."""
    W, H = 1130, 400
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" {FONT}>{DEFS}']
    x = 190
    s.append(f'<text x="{x}" y="22" text-anchor="middle" font-size="14" font-weight="700" fill="{INK}">1 W into the pad ↓</text>')
    s.append(f'<line x1="{x}" y1="30" x2="{x}" y2="60" stroke="{INK}" stroke-width="2"/>')
    s.append(_res(x, 60, 92, 32, LID, "solder pad", f"{v['R_lid']:.2f}"))
    s.append(f'<line x1="{x}" y1="92" x2="{x}" y2="110" stroke="{INK}" stroke-width="2"/>')
    s.append(_res(x, 110, 92, 26, CU, "top plane", f"{v['R_cu']:.2f}"))
    # parallel branch: barrel | FR4
    s.append(f'<line x1="{x}" y1="136" x2="{x}" y2="152" stroke="{INK}" stroke-width="2"/>')
    s.append(f'<line x1="{x - 80}" y1="152" x2="{x + 80}" y2="152" stroke="{INK}" stroke-width="2"/>')
    for dx, col, lab, val in ((-80, CU, "barrel", v["R_barrel"]), (80, FR4, "", v["R_fr4"])):
        s.append(f'<line x1="{x + dx}" y1="152" x2="{x + dx}" y2="172" stroke="{INK}" stroke-width="2"/>')
        s.append(f'<rect x="{x + dx - 44}" y="172" width="88" height="60" rx="4" fill="#fff" stroke="{col}" stroke-width="2.5"/>')
        s.append(f'<text x="{x + dx}" y="207" text-anchor="middle" font-size="13" font-weight="700" fill="{col}">{val:,.0f}</text>')
        s.append(f'<line x1="{x + dx}" y1="232" x2="{x + dx}" y2="252" stroke="{INK}" stroke-width="2"/>')
    s.append(f'<text x="{x - 130}" y="207" text-anchor="end" font-size="13" fill="{INK2}">barrel</text>')
    s.append(f'<text x="{x + 130}" y="207" font-size="13" fill="{INK2}">FR4 beside it</text>')
    s.append(f'<line x1="{x - 80}" y1="252" x2="{x + 80}" y2="252" stroke="{INK}" stroke-width="2"/>')
    s.append(f'<text x="{x}" y="270" text-anchor="middle" font-size="12" fill="{INK2}">in parallel: {v["R_par"]:.1f}</text>')
    s.append(f'<line x1="{x}" y1="252" x2="{x}" y2="285" stroke="{INK}" stroke-width="2"/>')
    s.append(_res(x, 285, 92, 26, CU, "bottom plane", f"{v['R_cu']:.2f}"))
    s.append(f'<line x1="{x}" y1="311" x2="{x}" y2="335" stroke="{INK}" stroke-width="2"/>')
    for i, wdt in enumerate((60, 40, 20)):
        s.append(f'<line x1="{x - wdt / 2}" y1="{335 + i * 7}" x2="{x + wdt / 2}" y2="{335 + i * 7}" stroke="{INK}" stroke-width="2"/>')
    s.append(f'<text x="{x}" y="378" text-anchor="middle" font-size="13" fill="{INK2}">cold plate (fixed T)</text>')
    s.append(f'<text x="20" y="398" font-size="12" fill="{MUTED}">K/W for one via cell (0.3 mm drill, 25 µm, 1 mm pitch, 1.6 mm FR4)</text>')
    # totals as bars
    bx, by, bw = 470, 40, 560
    rows = [("ideal ladder (planes isothermal)", v["R_ladder"], MUTED),
            ("real via, 3D detailed", v["R_ref"], BLUE),
            ("tool's prism, k_area", v["R_area"], ORANGE),
            ("tool's prism, k_cal (2D cell)", v["R_cal"], PURPLE)]
    lo = v["R_ladder"] * 0.9
    hi = max(r[1] for r in rows) * 1.01
    s.append(f'<text x="{bx}" y="{by - 12}" font-size="14" font-weight="700" fill="{INK}">total R of the cell (fine mesh)</text>')
    for i, (lab, val, col) in enumerate(rows):
        y = by + 10 + i * 58
        wpx = (val - lo) / (hi - lo) * bw
        s.append(f'<text x="{bx}" y="{y + 12}" font-size="13" fill="{INK2}">{lab}</text>')
        s.append(f'<rect x="{bx}" y="{y + 18}" width="{wpx:.1f}" height="22" rx="4" fill="{col}"/>')
        s.append(f'<text x="{bx + wpx + 8:.1f}" y="{y + 35}" font-size="14" font-weight="700" fill="{INK}">{val:.1f}</text>')
    x0 = bx + (v["R_ladder"] - lo) / (hi - lo) * bw
    x1 = bx + (v["R_ref"] - lo) / (hi - lo) * bw
    yb = by + 10 + 4 * 58 + 6
    s.append(f'<line x1="{x0:.1f}" y1="{yb}" x2="{x1:.1f}" y2="{yb}" stroke="{ACCENT}" stroke-width="3"/>')
    s.append(f'<line x1="{x0:.1f}" y1="{yb - 6}" x2="{x0:.1f}" y2="{yb + 6}" stroke="{ACCENT}" stroke-width="2"/>')
    s.append(f'<line x1="{x1:.1f}" y1="{yb - 6}" x2="{x1:.1f}" y2="{yb + 6}" stroke="{ACCENT}" stroke-width="2"/>')
    s.append(f'<text x="{bx}" y="{yb + 30}" font-size="13.5" fill="{ACCENT}" font-weight="700">'
             f'+{v["R_ref"] - v["R_ladder"]:.1f} K/W ({100 * (v["R_ref"] / v["R_ladder"] - 1):.0f} %): heat spreading in the planes and squeezing into the wall</text>')
    s.append(f'<text x="{bx}" y="{yb + 52}" font-size="13" fill="{INK2}">The ladder has no place for it. The area formula gets it only roughly '
             f'({100 * (v["R_area"] / v["R_ref"] - 1):+.1f} %),</text>')
    s.append(f'<text x="{bx}" y="{yb + 70}" font-size="13" fill="{INK2}">the 2D cell computes it ({100 * (v["R_cal"] / v["R_ref"] - 1):+.1f} % in the 3D prism cell).</text>')
    s.append("</svg>")
    return "".join(s)


def workflow() -> str:
    W, H = 1130, 250
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" {FONT}>{DEFS}']
    steps = [("#eef2ff", "1. via type", "drill · plating · fill\nstack-up · pitch\n(from the board)"),
             ("#fff1e8", "2. 2D r–z cell", "detailed barrel + core\nElmer Axi Symmetric\n~1 s per solve"),
             ("#eaf7f1", "3. R_ref", "1 W in, cold plate\nR = mean T_top − T_bot"),
             ("#f3efff", "4. calibrate", "same cell, solid via\nsecant on k until\nR(k) = R_ref → k_cal"),
             ("#eef6fd", "5. back to 3D", "materials.via_k {drill: k}\nor via_block_kz for blocks")]
    bw, gap, y = 186, 46, 50
    for i, (fill, t, sub) in enumerate(steps):
        x = 10 + i * (bw + gap)
        s.append(_box(x, y, bw, 140, fill, t, sub, fs=16))
        if i < len(steps) - 1:
            s.append(_arrow(x + bw + 4, y + 70, x + bw + gap - 4, y + 70))
    s.append(f'<text x="10" y="232" font-size="13" fill="{INK2}">One cell per via type (a board has a handful); the 3D board model keeps the 8-sided prisms '
             f'and only their conductivity changes.</text>')
    s.append("</svg>")
    return "".join(s)


def flowchart(st: dict) -> str:
    """Decision tree with the measured errors at each leaf (st: strings)."""
    W, H = 1130, 470
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" {FONT}>{DEFS}']
    qx, qw, qh = 40, 330, 64
    qs = [("Laser microvia?", "tapered, conformal or filled, stacked"),
          ("Non-uniform via?", "solder wicking · thin plating · back-drill"),
          ("Large board, dense via arrays?", "hundreds of vias under parts"),
          ("Thin board and a fine mesh near vias?", "≤ 0.6 mm, elements ≤ drill/6")]
    leaves = [("#f3efff", PURPLE, "2D cell → k_cal", st["micro"]),
              ("#f3efff", PURPLE, "2D cell → k_cal", st["nonuni"]),
              ("#eef6fd", BLUE, "block mode + 2D-cell k_z", st["blocks"]),
              ("#f3efff", PURPLE, "2D cell (optional)", st["thin"])]
    for i, ((q, sub), (fill, col, lt, ls)) in enumerate(zip(qs, leaves)):
        y = 20 + i * 100
        s.append(_box(qx, y, qw, qh, "#ffffff", q, sub, stroke=INK2, fs=15))
        s.append(_arrow(qx + qw + 4, y + qh / 2, 560, y + qh / 2, color=GREEN, label="yes", lx=qx + qw + 40, ly=y + qh / 2 - 8))
        s.append(_box(564, y, 520, qh, fill, lt, ls, stroke=col, tc=col, fs=15))
        if i < len(qs) - 1:
            s.append(_arrow(qx + qw / 2, y + qh + 2, qx + qw / 2, y + 98, color=ACCENT, label="no", lx=qx + qw / 2 + 8, ly=y + qh + 24))
    y = 20 + 4 * 100
    s.append(_arrow(qx + qw / 2, 20 + 3 * 100 + qh + 2, qx + qw / 2, y - 2, color=ACCENT))
    s.append(_box(qx, y, 1044, 44, "#fff1e8", "keep k_area (today's formula)", "", stroke=ORANGE, tc=ACCENT, fs=15))
    s.append(f'<text x="{qx + 640}" y="{y + 28}" font-size="13" fill="{INK2}">{st["default"]}</text>')
    s.append("</svg>")
    return "".join(s)


def block_concept(kz: str, kxy: str) -> str:
    W, H = 1130, 300
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" {FONT}>{DEFS}']
    # left: via array under a pad
    x0, y0, n, m, p = 40, 40, 9, 6, 34
    s.append(f'<rect x="{x0 - 14}" y="{y0 - 14}" width="{(n - 1) * p + 28}" height="{(m - 1) * p + 28}" rx="6" fill="#f7e3cf" stroke="{CU}" stroke-width="2"/>')
    for i in range(n):
        for j in range(m):
            s.append(f'<circle cx="{x0 + i * p}" cy="{y0 + j * p}" r="8" fill="#fff" stroke="#8a4b14" stroke-width="3"/>')
    s.append(f'<text x="{x0 - 14}" y="{y0 + (m - 1) * p + 42}" font-size="13" fill="{INK2}">{n * m} prisms: each needs elements</text>')
    s.append(f'<text x="{x0 - 14}" y="{y0 + (m - 1) * p + 60}" font-size="13" fill="{INK2}">of ~drill size around it</text>')
    s.append(_arrow(345, 125, 440, 125, label="group", lx=365, ly=113))
    # middle: hull padded by p/2
    xb, yb = 470, 40
    s.append(f'<rect x="{xb}" y="{yb - 14}" width="{(n - 1) * p * 0.75 + 28}" height="{(m - 1) * p * 0.75 + 28}" rx="4" fill="#e8a24a" opacity="0.85" stroke="#8a4b14" stroke-width="2"/>')
    for i in range(n):
        for j in range(m):
            s.append(f'<circle cx="{xb + 14 + i * p * 0.75}" cy="{yb + j * p * 0.75}" r="3" fill="#8a4b14" opacity="0.5"/>')
    s.append(f'<text x="{xb}" y="{yb + (m - 1) * p * 0.75 + 42}" font-size="13" fill="{INK2}">one block: convex hull of the vias,</text>')
    s.append(f'<text x="{xb}" y="{yb + (m - 1) * p * 0.75 + 60}" font-size="13" fill="{INK2}">padded by half the pitch</text>')
    # arrows for k
    cx, cy = xb + 115, yb + 80
    s.append(f'<line x1="{cx}" y1="{cy - 60}" x2="{cx}" y2="{cy + 30}" stroke="{PURPLE}" stroke-width="3" marker-end="url(#ah)"/>')
    s.append(f'<line x1="{cx - 90}" y1="{cy + 60}" x2="{cx + 90}" y2="{cy + 60}" stroke="{BLUE}" stroke-width="3" marker-end="url(#ah)"/>')
    # right: formulas
    tx = 760
    s.append(f'<text x="{tx}" y="60" font-size="16" font-weight="700" fill="{PURPLE}">k_z (through the board)</text>')
    s.append(f'<text x="{tx}" y="84" font-size="13.5" fill="{INK}">{kz}</text>')
    s.append(f'<text x="{tx}" y="104" font-size="12.5" fill="{INK2}">calibrated so a column of pad + planes + block</text>')
    s.append(f'<text x="{tx}" y="122" font-size="12.5" fill="{INK2}">has the 2D cell\'s R (materials.via_block_kz)</text>')
    s.append(f'<text x="{tx}" y="170" font-size="16" font-weight="700" fill="{BLUE}">k_xy (in-plane)</text>')
    s.append(f'<text x="{tx}" y="194" font-size="13.5" fill="{INK}">{kxy}</text>')
    s.append(f'<text x="{tx}" y="214" font-size="12.5" fill="{INK2}">barrel ring around its core as a coated cylinder,</text>')
    s.append(f'<text x="{tx}" y="232" font-size="12.5" fill="{INK2}">mixed into the resin (2D Maxwell-Garnett)</text>')
    s.append(f'<text x="{tx}" y="272" font-size="12.5" fill="{MUTED}">geometry.via_mode = "blocks" · experimental · default "prisms"</text>')
    s.append("</svg>")
    return "".join(s)
