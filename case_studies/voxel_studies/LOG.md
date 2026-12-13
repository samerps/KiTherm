# Log: studies on the voxel grid (phase 7)

Newest last, 13 Dec 2026.

- Started from main 3c29909 (phases 2, 3, 6 merged; phases 4-5 open on their own
  branch). No measured data of Sam's: the published AN-1520 and natural_check boards only.
- `kitherm/voxel/studies.py`: unit solves on one operator and one multigrid set-up
  (`solve_refined_native(gmg=...)`), natural h frozen, radiation linearised as a secant h at the
  face temperatures (`solve_project(rad_lin=...)`). Buck 1 mm: the unit fields rebuild the case
  within 0.0000 K.
- Coupling (same JSON as the mesh method's, `method: voxel`), network (face-wise heats
  between part / attach / board cells), heat paths (z flux per dielectric, via share by kz).
- `analysis.py` sends voxel cases to these; sweep re-solves variants with the voxel
  method; compare, components, profile, report and Blender export take a voxel case
  (`VoxelCase.probe` retries points on a cell face; `case.py` stores the board's z).
- Grid check (`kitherm/voxel/refine.py`, `kitherm adapt` on a voxel project, Solve-step row
  in the app). Blender export: 5 tetrahedra a cell (alternating split so faces match);
  `blender/view_core.layer_cut` cut exactly on a node plane gave nothing: now offset.
- Tests `tests/test_voxel_studies.py` (5, shim, 8 s). Full suite: 116 pass, 7 skipped.
- App (Playwright, shim server): study buttons on for voxel, network from the Solve step,
  ladder and post-processing cards render, no console errors.
- `compare_small.py`: heat paths within 1.3 %, voxel R_ja +2 K/W (pcb term). Finer on both
  sides: gap 1.76 → 1.10 K/W, both move.
- Buck mesh in the cloud (2.73 M tets, 799 s solve), voxel 0.5 mm on the shim (100 s).
  R_ja within 2.4 % except U1 (+6 %, pcb term 13.6 vs 11.8), coupling terms within 0.4 K/W.
- `gridcheck.py` on the shim from 1 mm: 37 k → 93 k → 225 k cells, Tmax changes 0.85 and
  0.86 K: not settled from so coarse a start (381 s).
- Mac M4 (Metal), after the phases 4-5 thread freed the GPU: buck at 0.2 mm, 786 k active cells:
  solve 34 s, coupling 30 s, network 30 s; R_ja +2.3 to +3.2 % (U1 +5.1 %), coupling within
  0.26 K/W. Dielectric 1 still +8.6 %, the same as at 0.5 mm: not the cell size.
- Mac grid check from 0.4 mm: 0.14 then 0.46 K (U1), not settled; 113 s in total.
- Waiting: the measured boards need the phases 4-5 STEP-part fix (DPAK moulding over the tab)
  on main.
- After PRs 51-53 merged: `measured.py` on the M4 GPU (KiCad's 3D models from the Mac's own
  kicad-packages3D), all 30 boards in 941 s with no failures. Voxel follows the mesh method within
  −3.8 to +5.2 %. With a fan, voxel is within 4.8 % of measured (mesh 1.5 %). In still air both
  methods share the same correlation error, 9-15 % mean. The fan cases stopped "swaying" (band
  below 0.01 K) on the air grid's 0.8 mm cells.
- `measured.py` crashed when the still-air and fan sets ran in one go: `an1520_airflow` imported
  Nexperia's `study.py`. It now clears that module first. Rows also record the air cell size and the
  flow status.
