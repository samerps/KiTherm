"""Real 3D (STEP) models for selected heat sources: the "Part models" step.

A heat source normally is a box. With a ``body_model`` it is built from the
footprint's STEP model instead, one solid at a time, each with its own role:

  source     generates heat (watts per solid, spread over that solid)
  conductor  only carries heat (leads, terminals, core, moulding...)
  ignore     left out of the simulation

How the solids are found
  - STEP files with several solids (e.g. an inductor exported from FreeCAD:
    "17 Turn Wire", "T94 Toroid", "Top Cap"...) give one row per solid,
    named from the STEP assembly labels, coloured from the STEP colours.
  - KiCad's own library models are usually ONE fused solid whose faces are
    coloured (dark body, silver leads). Such a solid can be *split by
    colour*: each connected patch of faces of a chosen colour (one lead)
    marks a box around it; the solid is fragmented with these boxes and the
    pieces inside them become a separate row ("leads"), the rest stays the
    body. The split is stored in the project and replayed when meshing.

Rows have stable ids: "s<i>" for solid i of the file (in import order), and
"s<i>c<rrggbb>" for the pieces split from it by colour.

The same ``load_shapes()`` is used by the part viewer (in its own Gmsh
session, via ``python -m kitherm part-inspect``) and by
``model.build`` (inside the board model), so what you see is what is meshed.

Placement follows KiCad: model scale, rotate (-X, -Y, -Z), offset (model
frame, mm, y up), flipped through the board for bottom-side footprints,
then the footprint's rotation and position. z = 0 of the model sits on the
board surface plus the solder thickness.

The package:

    find.py         the model file of a footprint (CACHE: the part cache)
    shapes.py       STEP import, solids split by colour or by hand
    die.py          a die inside the package (add_die)
    touching.py     contacts, floating solids, overlaps
    suggestions.py  suggested roles and materials (suggest)
    analyse.py      inspect(): the analysis in its own Gmsh session, cached
    place.py        the model's placement on the board
    board.py        part_info, pad contacts, main (part-inspect)

Every name of the old single module is imported here, so `parts3d.inspect`,
`parts3d.CACHE` and the like work as before.
"""
from .. import kicad, models3d, project as P  # noqa: F401  (the old module's own imports)
from .find import CACHE, _file_key, find_model, INSPECT_VERSION, model_entries  # noqa: F401
from .shapes import colour_groups, colour_name, _hex, load_shapes, _patches  # noqa: F401
from .die import (  # noqa: F401
    add_die, DIE_ATTACH_DEFAULT, die_box, _die_boxes, _die_inside, _die_on_tab, _die_points, _rows_bbox,
    _side_faces, _up_faces,
)
from .touching import (  # noqa: F401
    _apart, _bbox, _candidates, conflicts, _contact_pair, _contacts, contacts, _contacts_together, floating,
    resolve_conflicts,
)
from .suggestions import (  # noqa: F401
    EFFECTIVE, FAMILY_HINTS, FAMILY_LABEL, FRAME, KEYWORDS, METAL, MOULD, part_family, PIN_NOTE, REF_FAMILY,
    suggest,
)
from .analyse import _cache_name, cached_inspect, inspect, mesh_blob  # noqa: F401
from .place import _affine, apply, board_placement, _mm, model_local, placement, _rot3, transform  # noqa: F401
from .board import active, is_cached, main, NeedsInspect, pad_contacts, part_info, _row_meshes  # noqa: F401
