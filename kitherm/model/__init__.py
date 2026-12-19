"""Build the 3D thermal model of a KiCad board with Gmsh and mesh it.

Geometry (all from the .kicad_pcb, plus the heat-source bodies from the
project):
  - each dielectric layer of the stack-up as a slab of the board outline
    (cut-outs included). Inner copper layers are embedded in the dielectric
    below them (the resin fills the gaps between inner copper); the gaps in
    the outer copper layers are left empty (air, not meshed).
  - copper of every layer: filled zones, copper graphics, pads, tracks and
    via lands, extruded to the layer thickness; taken from KiCad's own STEP
    export (kicad-cli, `_kicad_copper`) or read from the board file
  - vias and plated through-holes as solid cylinders whose conductivity
    carries the same heat as the plated barrel (+ optional fill)
  - one block per heat source on the footprint's side of the board, sitting
    on an optional attach layer (full footprint, or the pads only)
  - or, for heat sources set up in the Part models step, the solids of the
    footprint's STEP model (parts3d.py), lifted by the solder under the pads

Output in <out>/: model.msh (Gmsh 2.2 ASCII) and model.json (group names,
volumes, surface areas, z levels, frame). Model units are mm, frame centred
on the board (or region), y up.

    python -m kitherm build project.thermal.json

The package (one module per stage of the build; build() itself is in
builder.py):

    frame.py      the region, board -> model frame, stack-up levels, nets
    construct.py  dielectric, vias, copper, heat sources, crop, fragment
    copper.py, kicad_copper.py, vias.py, pads.py, solder.py, parts.py
                  the pieces construct.py builds with
    checks.py     part tops, box sources touching nothing, floating solids
    cache.py      the geometry cache (geometry.brep + geometry.json)
    surfaces.py   physical groups: volumes and the exposed faces
    sizes.py      element size fields and Gmsh's meshing options
    meshing.py    surface and volume mesh, flat tetrahedra, meshed volumes
    keys.py       geometry_hash / geometry_key (MODEL_VERSION)
    options.py    the volume mesher and thread settings

Every name of the old single module is imported here, so `model.build`,
`from kitherm.model import via_k_eff` and the like work as before. A test
or study that patches a helper patches it in the module that calls it
(e.g. `model.solder.FILLET_INSET`, `model.construct._pad_attach`).
"""
from .. import kicad, project as P, sysmem  # noqa: F401  (the old module's own imports)
from .options import ALGO3D, algo3d, DEFAULT_ALGO3D, gmsh_threads, _setting  # noqa: F401
from .vias import _convex_hull, via_block_k, _via_blocks, via_k_eff  # noqa: F401
from .keys import _fingerprint, geometry_hash, geometry_key, MODEL_VERSION  # noqa: F401
from .copper import (  # noqa: F401
    _bbox, _clear_region_edges, _copper_polygons, _covered, FUSE_TOL, _land_touches, _near, _overlap,
    _plane_vertices, REGION_EDGE_SHIFT, REGION_EDGE_TOL, _seg_dist, _sliver_hit, stack_levels,
)
from .kicad_copper import (  # noqa: F401
    _arc_geom, _chain_area, _chain_loop, _chain_ring, _kicad_copper, _kicad_copper_faces, _kicad_copper_read,
    _loop_chain, _segs_dist, _touch_groups,
)
from .parts import _part_size, _step_source  # noqa: F401
from .pads import (  # noqa: F401
    _clusters, _drop_contained, _inside_poly, _merge_extrude, _pad_attach, _segs_cross, _union_polys,
)
from .solder import FILLET_DEFAULT, fillet_height, FILLET_INSET, _fillets, _lowest_above, _solder  # noqa: F401
from .sizes import _pad_edge_fields, PAD_EDGE_FRACTION  # noqa: F401
from .checks import _check_box_sources, _drop_floating, _faces_away  # noqa: F401
from .cache import _load_geometry, _save_geometry, _volume_signatures  # noqa: F401
from .builder import build  # noqa: F401
