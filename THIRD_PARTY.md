# Third-party material

KiTherm itself is GPL-3.0-or-later ([`LICENSE`](LICENSE)). The repository
also contains, or depends on, the following.

## Bundled

| What | Where | Licence |
|---|---|---|
| [three.js](https://threejs.org) and its OrbitControls | `kitherm/web/vendor/` | MIT ([`THREE_LICENSE`](kitherm/web/vendor/THREE_LICENSE)) |
| KiCad library 3D model `TO-252-2.step` and footprint `TO-252-2.kicad_mod` (also embedded in the LM1117 boards) | `case_studies/lm1117_to252/tools/` | CC-BY-SA 4.0 with the KiCad library exception ([gitlab.com/kicad/libraries](https://gitlab.com/kicad/libraries)) |
| KiCad library 3D model and footprint for HTSSOP-28-1EP | `case_studies/ti_an1520_htssop/tools/` | CC-BY-SA 4.0 with the KiCad library exception ([note](case_studies/ti_an1520_htssop/tools/KICAD_LIBRARY_LICENSE.md)) |
| [SPARTA](https://github.com/FennisRobert/SPARTA) 0.3.9 (`sparta-solver`), unmodified: its licence and notices; the wheels and their source as release assets, fetched by KiTherm when your computer has no SPARTA | `kitherm/licenses/sparta/`; the release assets (`sparta_solver-*`, `SPARTA-*`) | AGPL-3.0-or-later ([`LICENSE`](kitherm/licenses/sparta/LICENSE), [notices](kitherm/licenses/sparta/THIRD-PARTY-NOTICES), [source and details](kitherm/licenses/sparta/README.md)) |
| `LM2652_HTSSOP28_die.step`, derived from the HTSSOP-28 model by `make_package.py` (also embedded in the AN-1520 boards) | `case_studies/ti_an1520_htssop/tools/` | CC-BY-SA 4.0 with the KiCad library exception, as its source |

The example boards' other 3D models are referenced by KiCad's path variables
(`${KICAD10_3DMODEL_DIR}`, …), not included. Exception: the buck DC-DC board
(`examples/buck_dcdc`) carries the manufacturers' 3D models of some of its
parts (U1, L1, L3, L4, J1, J2, D1, R5, LED1) embedded in its `.kicad_pcb`, as
they came with the board's original Altium design; they remain their
manufacturers' and are published with the board by its author.

## Installed separately

| Package | Licence | How |
|---|---|---|
| [Gmsh](https://gmsh.info) | GPL-2.0-or-later | the mesh; yours, or fetched from PyPI by `kitherm setup` |
| NumPy, SciPy, zstandard | BSD | from your Python |
| matplotlib (optional) | PSF-based (matplotlib licence) | the PDF report |
| [Elmer FEM](https://www.elmerfem.org) (optional) | GPL | a separate program |

## Published data the case studies are checked against

The case-study boards are recreated from published figures and tables. No
vendor design files are included: the boards were drawn from the documents'
dimensions (EPC's Gerbers were used locally and are not in the repository),
and the studies quote their measured or simulated values with a reference.

| Example | Source |
|---|---|
| `case_studies/ti_an1520_htssop` | Texas Instruments AN-1520 (SNVA183B), *A Guide to Board Layout for Best Thermal Resistance for Exposed Packages* |
| `case_studies/lm1117_to252` | LM1117 datasheet (National Semiconductor, 2002): TO-252 θJA against copper area |
| `case_studies/gn005_gs66508p` | GaN Systems GN005, *PCB Thermal Design Guide for GaN Enhancement Mode Power Transistors* (rev. 150318) |
| `case_studies/infineon_thinpak8x8` | Infineon AN_201708_PL52_023, *Thermal performance of surface mount semiconductor packages*; IPL65R230C7 datasheet |
| `case_studies/nexperia_an50019` | Nexperia AN50019, LFPAK thermal design guide; SOT669 / LFPAK outline drawings |
| `docs/epc2619_halfbridge` | A. Herrera and M. de Rooij, PCIM Asia 2024 (EPC simulations); the EPC90153 board was rebuilt from EPC's Gerbers, which are not included |

## Images of third-party boards

| Image | Board | Licence |
|---|---|---|
| `docs/images/bms_c1_coupling.png` | [LibreSolar BMS C1](https://github.com/LibreSolar/bms-c1), simulated by KiTherm from its KiCad files (not included) | the board's hardware design is CERN-OHL-W 2.0 |
| `docs/images/bms_c1_coupling_board.png` | [LibreSolar BMS C1](https://github.com/LibreSolar/bms-c1), rendered with `kicad-cli pcb render` from its KiCad files (not included) and 3D models from the [KiCad library](https://gitlab.com/kicad/libraries/kicad-packages3D) (CC-BY-SA 4.0 with the KiCad library exception) and [Espressif](https://github.com/espressif/kicad-libraries); the coupling matrix simulated by KiTherm | the board's hardware design is CERN-OHL-W 2.0 |
| `docs/images/step_model_ic.png`, `part_models_u1.png`, `u1_section.png` | U1 of the buck DC-DC board (`examples/buck_dcdc`): its STEP model, embedded in the board file, in KiTherm's Part models view, and the solved result cut open | the board as the repository; the 3D model as embedded in the board file |
| `docs/images/buck_dcdc_board_temperature.png`, `buck_dcdc_overlay.png` | the buck DC-DC board (`examples/buck_dcdc`), rendered with `kicad-cli pcb render`, with the 3D models embedded in its board file and the [KiCad library](https://gitlab.com/kicad/libraries/kicad-packages3D)'s (CC-BY-SA 4.0 with the KiCad library exception) | the board as the repository; the 3D models as above |
| `docs/images/kitherm_summary.png`, `docs/summary/kitherm_summary.pdf` | crops of the pictures above (the buck DC-DC and MHz inverter examples, LibreSolar BMS C1), with the [SPARTA](https://github.com/FennisRobert/SPARTA) logo (`docs/summary/logos/sparta.svg`, from SPARTA's `documentation/logo_header.svg`) and the [Gmsh](https://gmsh.info) logo (`docs/summary/logos/gmsh.svg`, from Gmsh's `utils/icons/gmsh.svg` with its variant labels removed) | the boards as above; the logos: SPARTA AGPL-3.0, Gmsh GPL-2.0-or-later |
| `docs/images/pcb_stackup_exploded.png` | the buck DC-DC board (`examples/buck_dcdc`) in KiTherm's Board step 3D view, its layers exploded | the board as the repository |
| `docs/images/readme/*.png` | the front README's gallery: pictures from `docs/images/`, resized onto equal 16:9 tiles by `docs/images/readme/make_tiles.py` | as their source pictures |
| `case_studies/gmsh5_nightly/board_iso.png`, `board_top.png` | [LibreSolar BMS C1](https://github.com/LibreSolar/bms-c1), rendered with `kicad-cli pcb render` from its KiCad files (not included) and 3D models from the [KiCad library](https://gitlab.com/kicad/libraries/kicad-packages3D) (CC-BY-SA 4.0 with the KiCad library exception) and [Espressif](https://github.com/espressif/kicad-libraries) | the board's hardware design is CERN-OHL-W 2.0 |
| `case_studies/gmsh5_nightly/mesh_3d.png`, `mesh_section.png` and the deck | LibreSolar BMS C1, meshed by KiTherm from its KiCad files (not included) | the board's hardware design is CERN-OHL-W 2.0 |

KiCad is a trademark of the KiCad project. KiTherm is an independent project,
not affiliated with or endorsed by the KiCad project or any of the vendors
above.
