# Voxel method: automatic cell size

**What it answers.** A voxel project used to solve on 0.2 mm cells in the plane unless the user
set another size. That is too coarse for thin copper next to a part (a 0.25 mm track, thermal
spokes at 45°) and finer than needed under large packages. The in-plane cell size is now
**automatic** by default (`"voxel": {"cell_mm": "auto"}`); a number overrides it. This study sets
the rule's constants from a sweep of 12 boards on an Apple M4 and checks the rule against the
finest grids run. Deck: [`voxel_autosize_slides.pdf`](voxel_autosize_slides.pdf).

**Answer.** On all 12 boards the automatic size lands within **1.7 %** of the mean of the three
finest grids (the worst source's rise); the old fixed 0.2 mm was off by up to **4.8 %** (thin
tracks). Under large packages it uses 2.2 to 4.0 times fewer cells than 0.2 mm; the buck board
stays at 0.2 mm.

## The rule (`kitherm/voxel/autosize.py`)

1. **Copper bottleneck** next to each heat source, on the layer of its pads, within 2 mm of the
   part: on a 20 µm raster, remove every part of the copper narrower than *w* (a morphological
   opening by a disc). The smallest *w* that cuts the heat pad off from the copper it reached is
   the bottleneck (a track, the spokes of a thermal relief, a neck). A thin track beside a pour is
   not one, since the pour still carries the heat. Cells ≤ *w* / **2.5**.
2. **The source:** cells ≤ its smaller side / **16**.
3. The smallest of these, kept within 0.05 to 0.5 mm, rounded down to a common size
   (0.05, 0.06, 0.08, 0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5; 8 % slack). Then grown, size by
   size, until the grid fits **60 % of the GPU's working set** (Metal's
   `recommendedMaxWorkingSetSize`, else the RAM) at 400 bytes a cell: 19.1 M cells on a 16 GB M4.
   `voxel.max_cells` (millions) sets the budget by hand. The cell counts come from
   `raster.grid_counter`, the grid builder without the rasterising, so they are exact.

Heat pads are the part's pads with at least 25 % of its largest pad's area (a QFN's exposed pad,
not its pins). The Voxel grid step shows the size, why, the cell count against the budget and a
table of every feature found (*How it is chosen*). `kitherm grid <project>` prints the same.

## Why 2.5 cells across

On an outer copper layer a cell conducts in the plane only where copper fills both half cells
along a sub-row. A thin track at 45° falls in and out of that: the 45° spokes on 0.5 mm cells read
+147 %. Two cells across left +3.5 % on the 45° track; 2.5 keeps the four thin-copper boards
within 1.7 %.

## Vias, and why they don't set the size

Vias get the same conductivity per via type as in the mesh method, by the same rules
(`raster.via_conductivities`): `materials.via_k` first; a plated hole in a footprint, the area
formula with the lead's solder (`pth_fill_k`); then the 2D via cell (r-z) where
`materials.via_model` asks for it (auto: blind, micro and buried vias and types with options;
`2d`: all); else the area formula. The Voxel grid step lists each via type's k and its model.
Only the geometry differs: the mesh method meshes every via as its own prism, while the voxel grid
spreads each drill disk over the cells it covers by its area share φ, with k_z = φ·k_via +
(1 − φ)·k_d in the dielectric (in parallel) and Maxwell-Garnett in the plane. The shares add up
to the drill area on any grid (0.3 mm via: 1.003, 0.996 and 0.999 on 0.4, 0.2 and 0.1 mm cells),
so a via smaller than a cell keeps its whole conductance and the automatic size ignores vias.
A coarse cell blurs only the spreading from the land into the barrel.

## Results (Apple M4, Metal; 108 runs, 66 min)

Each board solved on uniform in-plane cells from 0.5 to 0.05 mm (z cells as the defaults:
0.2 mm in the dielectric, 0.1 mm in the parts; no local refinement; runs over 20 M cells
skipped). Reference: the mean of the three finest sizes run; "error" is the worst source's rise
against it. `results/summary.json` has every size.

| Board | Auto size | Auto error | Cells · solve | 0.2 mm error | Cells · solve | Set by |
|---|---|---|---|---|---|---|
| 0.25 mm track, straight (`trace0`) | 0.1 mm | −1.7 % | 1.90 M · 16 s | −4.7 % | 0.48 M · 3 s | copper 0.28 mm |
| 0.25 mm track, 45° (`trace45`) | 0.1 mm | +1.4 % | 1.90 M · 14 s | +4.8 % | 0.48 M · 2 s | copper 0.24 mm |
| 0.4 mm spokes, straight (`spokes`) | 0.15 mm | +0.1 % | 0.85 M · 2 s | −0.7 % | 0.47 M · 2 s | copper 0.40 mm |
| 0.4 mm spokes, 45° (`spokes45`) | 0.15 mm | +1.2 % | 0.85 M · 2 s | +2.4 % | 0.47 M · 2 s | copper 0.42 mm |
| QFN-32, 3.3 mm pad (`qfn`) | 0.3 mm | −0.9 % | 0.21 M · 2 s | −0.1 % | 0.48 M · 4 s | body 5 mm |
| Buck DC-DC, box parts (`buck`) | 0.2 mm | −0.4 % | 3.15 M · 34 s | same | same | U1 body 3.5 mm |
| HTSSOP, TI AN-1520 (`an1520`) | 0.4 mm | −0.4 % | 1.04 M · 2 s | +0.7 % | 4.11 M · 11 s | body 6.4 mm |
| DPAK, 1 in² pad (`dpak_1in2`) | 0.4 mm | +0.1 % | 0.63 M · 3 s | +0.8 % | 2.41 M · 14 s | body 6.5 mm |
| DPAK, minimum pad (`dpak_min`) | 0.4 mm | +1.1 % | 0.62 M · 4 s | +1.7 % | 2.40 M · 17 s | body 6.5 mm |
| TO-220 upright, pour (`to220_pour`) | 0.3 mm | +1.1 % | 5.77 M · 47 s | −0.1 % | 12.81 M · 124 s | body 4.46 mm |
| TO-247 upright, pour (`to247_pour`) | 0.3 mm | +0.3 % | 7.67 M · 68 s | +0.1 % | 17.21 M · 163 s | body 5.03 mm |
| Buck DC-DC, STEP parts (`buck_parts`) | 0.2 mm | +0.3 % | 3.58 M · 42 s | same | same | U1 body 3.5 mm |

The spread of the three finest grids is ±0.0 to ±1.1 % (TO-220: ±1.1 %, its finest run was
0.2 mm). The solve times are the M4's, solve only.

## The answer jumps with the cell size

The rise does not settle smoothly as the cells shrink: copper edges fall on one side of a cell
face or the other. DPAK on its minimum pad, 0.5 → 0.08 mm: 130.0, 128.1, 126.4, 124.6, 128.9,
126.9, 127.7, 126.3, 126.1 K. Richardson extrapolation from three grids over- or under-shot
several times (on the 45° spokes at 0.2 mm it claimed +3.3 % where the error was about 0.6 %).

So **Check this cell size** (Voxel grid step; `kitherm grid <project> --check`) solves the case
with every cell size × 1.5, × 1 and × 0.75 (`refine.check`) and reports how far the finer grid
moves each source's Tmax, about the size of the error left. The size is called fine when that is
within 1 % of each source's rise. The project keeps the × 1 answer; the check is stored in
`results.json` (`grid_check`) and `grid_check.json`.

## Limits

- Only the in-plane size is automatic; the z cells keep their defaults.
- Only the part's own copper layer is searched for a bottleneck, not inner or bottom layers.
- Signal pins (under a quarter of the largest pad) do not set the size.
- With the air simulated (Airflow card) the air grid's cells are used, not this size; the check
  is refused there.
- Local refinement (cells under the parts) stays off by default. When the budget forces larger
  cells, it is the way to keep fine cells where they count.
- Checked against the voxel method's own finest grids, not measurements.

## Files

| File | What |
|---|---|
| `make_boards.py` | writes the `trace0`, `trace45` and `spokes45` test boards (30 × 30 mm, two layers, still air) |
| `sweep.py` | the sweep (resumable; `KITHERM_VOXEL_BACKEND=shim` runs the small boards on the CPU) |
| `analyse.py` | `results/apple_m4/sweep.json` → `results/summary.json` and the table above |
| `slides.py` | the deck (`--png DIR` writes the pages as images) |
| `img/app_grid_check.png` | the Voxel grid step after a check (45° spokes, cloud CPU shim) |
| `LOG.md` | what was done, in order |

The other boards come from `case_studies/voxel_parts` (spokes, QFN), `case_studies/power_packages`
(DPAK, TO-247), `case_studies/to220_vertical`, `case_studies/ti_an1520_htssop` and
`examples/buck_dcdc`.
