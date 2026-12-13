# The voxel method in KiTherm: one deck

One deck on the voxel method, from the idea to the checks:
[`voxel_method_slides.pdf`](voxel_method_slides.pdf) (18 pages). It condenses the seven voxel
decks into one and adds an introduction and diagrams of how the method works.

| Part | Pages |
|---|---|
| Introduction: two ways to solve a project, why a grid | 1-3 |
| How it works: the grid, copper in cells, vias, parts, boundaries, the GPU solve, air, the cell size | 4-11 |
| In the app | 12 |
| Results: speed, checks against known answers, against the mesh method, why the two differ | 13-16 |
| Limits, and where to read more | 17-18 |

The grid pictures are drawn from the real grid of `examples/buck_dcdc`
(`kitherm.voxel.gridview`, the app's Voxel grid colours); the copper and via pictures from
`kitherm.voxel.raster`'s own coverage code. Every number comes from the decks below, which hold the
detail, the runs and the logs:

| Folder | Deck |
|---|---|
| `case_studies/voxel_gpu` | feasibility study; speed and agreement against Gmsh and SPARTA |
| `case_studies/voxel_air` | still air and fans on the GPU grid |
| `case_studies/voxel_bc` | boundaries, solder mask and interface layers |
| `case_studies/voxel_parts` | STEP part models and local refinement |
| `case_studies/voxel_studies` | coupling, thermal network, heat paths, grid check |
| `case_studies/voxel_autosize` | the automatic cell size |

    python case_studies/voxel_method/slides.py            # -> voxel_method_slides.pdf
    python case_studies/voxel_method/slides.py --png DIR  # the pages as images too

The figures are also written to `img/`.
