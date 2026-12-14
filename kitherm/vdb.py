"""Write OpenVDB (.vdb) files with NumPy alone (no OpenVDB library needed).

    from kitherm import vdb
    g = vdb.Grid("temperature", values, active, voxel_size=(1e-4,) * 3, origin=(x0, y0, z0))
    vdb.write("result.vdb", [g])

Blender (4.x and 5.x) imports the file as a Volume object, one grid per
`Grid`; Geometry Nodes reads them with *Get Named Grid*, *Sample Grid*,
*Grid to Mesh*, *Volume to Mesh* and so on.

What is written, following OpenVDB's own writer (io/Archive.cc, tree/
RootNode.h, InternalNode.h, LeafNode.h, io/Compression.h), file format 224
(OpenVDB 6 onward, read by every Blender since 2.83):

    header      magic, format 224, library 10.0, grid offsets on, UUID
    per grid    descriptor (name, "Tree_<type>_5_4_3", stream positions),
                compression flags (zip), metadata, a ScaleTranslateMap
                transform, then the tree's topology and its leaf buffers
    tree        root -> internal 32^3 -> internal 16^3 -> leaf 8^3; only the
                leaves that hold an active voxel are written; node values are
                zlib-compressed, all values per node ("NO_MASK_AND_ALL_VALS")

Values are given on a dense block in index order [i, j, k] = [x, y, z] (a
vector grid: [..., 3]), with a boolean mask of the active voxels; voxel
(i, j, k) of the block is index coordinate ijk0 + (i, j, k), whose centre
lies at origin + voxel_size * (ijk0 + (i, j, k)) in world units.
Inactive voxels read back as the grid's background value, except those in
`stored` (a halo), which keep their value.

Checked against OpenVDB 13 (the `openvdb` module inside the bpy wheel):
tests/test_vdb.py reads every grid back value for value.
"""
from __future__ import annotations

import struct
import uuid
import zlib
from pathlib import Path

import numpy as np

FILE_VERSION = 224                 # OPENVDB_FILE_VERSION_MULTIPASS_IO
LIBRARY_VERSION = (10, 0)
MAGIC = 0x56444220                 # "VDB "
COMPRESS_ZIP = 0x1
NO_MASK_AND_ALL_VALS = 6           # per-node metadata byte (io/Compression.h)

# NumPy dtype -> (tree value type name, numpy storage dtype, components)
_TYPES = {"float": ("float", np.float32, 1), "int32": ("int32", np.int32, 1),
          "vec3s": ("vec3s", np.float32, 3), "double": ("double", np.float64, 1)}

# the tree (Tree_*_5_4_3): log2 sizes of each level, and the voxels each spans
_LOG2 = (5, 4, 3)                  # internal 32^3, internal 16^3, leaf 8^3
_SPAN = (12, 7, 3)                 # log2 of the voxels per side: 4096, 128, 8


def _str(s: str) -> bytes:
    b = s.encode()
    return struct.pack("<I", len(b)) + b


def _meta(entries: dict) -> bytes:
    """A MetaMap: count, then name, type name, byte size, value."""
    out = [struct.pack("<I", len(entries))]
    for name in sorted(entries):
        v = entries[name]
        if isinstance(v, bool):
            typ, raw = "bool", struct.pack("<?", v)
        elif isinstance(v, (int, np.integer)):
            typ, raw = "int64", struct.pack("<q", int(v))
        elif isinstance(v, (float, np.floating)):
            typ, raw = "double", struct.pack("<d", float(v))
        elif isinstance(v, str):
            typ, raw = "string", v.encode()
        elif isinstance(v, tuple) and len(v) == 2 and v[0] in ("vec3i", "vec3d", "vec3s", "float", "int32"):
            typ = v[0]
            fmt = {"vec3i": "<3i", "vec3d": "<3d", "vec3s": "<3f", "float": "<f", "int32": "<i"}[typ]
            raw = struct.pack(fmt, *np.atleast_1d(v[1]))
        else:
            raise TypeError(f"metadata {name!r}: {type(v).__name__} is not supported")
        out.append(_str(name) + _str(typ) + struct.pack("<I", len(raw)) + raw)
    return b"".join(out)


def _zip(buf: bytes) -> bytes:
    """io::zipToStream: int64 size, then the zlib stream (or -size and the raw bytes)."""
    z = zlib.compress(buf)
    if len(z) < len(buf):
        return struct.pack("<q", len(z)) + z
    return struct.pack("<q", -len(buf)) + buf


def _values(arr: np.ndarray) -> bytes:
    """A node's values: the per-node metadata byte, then the values, zipped."""
    return struct.pack("<b", NO_MASK_AND_ALL_VALS) + _zip(np.ascontiguousarray(arr).tobytes())


def _mask(bits: np.ndarray) -> bytes:
    """A NodeMask: bit n of 64-bit word n // 64, little-endian."""
    return np.packbits(bits.astype(bool).ravel(), bitorder="little").tobytes()


class Grid:
    """One grid of a .vdb file.

    name         the grid's name (what Blender lists, and what Get Named Grid takes)
    values       dense block [nx, ny, nz] (vector: [nx, ny, nz, 3]), index order x, y, z
    active       bool [nx, ny, nz]: the voxels that hold a value (the rest is background)
    voxel_size   world size of a voxel along x, y, z
    origin       world position of index (0, 0, 0)'s centre
    ijk0         index coordinate of values[0, 0, 0]
    stored       bool [nx, ny, nz], a superset of active (default: active): inactive
                 voxels whose value is written too (a halo around the material, so
                 that trilinear sampling at its surface does not blend in the
                 background); they stay inactive
    kind         "float", "int32", "vec3s" or "double" (default: from values)
    grid_class   "fog volume" (a density), "level set" or "unknown"
    meta         more metadata: str, int, float or bool values
    """

    def __init__(self, name, values, active, voxel_size, origin=(0.0, 0.0, 0.0), ijk0=(0, 0, 0), stored=None,
                 kind=None, background=None, grid_class="unknown", vector_type="invariant", meta=None):
        v = np.asarray(values)
        if kind is None:
            kind = "vec3s" if v.ndim == 4 else "int32" if np.issubdtype(v.dtype, np.integer) else "float"
        if kind not in _TYPES:
            raise ValueError(f"grid kind {kind!r}: one of {sorted(_TYPES)}")
        tname, dt, nc = _TYPES[kind]
        if nc == 3 and (v.ndim != 4 or v.shape[3] != 3):
            raise ValueError("a vec3s grid takes values [nx, ny, nz, 3]")
        if nc == 1 and v.ndim != 3:
            raise ValueError("a scalar grid takes values [nx, ny, nz]")
        a = np.asarray(active, bool)
        if a.shape != v.shape[:3]:
            raise ValueError(f"active {a.shape} does not match values {v.shape[:3]}")
        self.name, self.kind, self.tname, self.dtype, self.nc = str(name), kind, tname, dt, nc
        self.values, self.active = v.astype(dt, copy=False), a
        self.stored = a if stored is None else (np.asarray(stored, bool) | a)
        if self.stored.shape != a.shape:
            raise ValueError(f"stored {self.stored.shape} does not match values {v.shape[:3]}")
        self.background = np.zeros(nc, dt) if background is None else np.asarray(background, dt).reshape(nc)
        self.voxel_size = np.broadcast_to(np.asarray(voxel_size, float), (3,)).copy()
        if (self.voxel_size <= 0).any():
            raise ValueError("voxel_size must be positive")
        self.origin = np.asarray(origin, float).reshape(3)
        self.ijk0 = np.asarray(ijk0, np.int64).reshape(3)
        self.grid_class, self.vector_type = grid_class, vector_type
        self.meta = dict(meta or {})

    # ------------------------------------------------------------ the tree
    def _leaves(self):
        """The leaves that hold a stored voxel: origins [n, 3] (index
        coordinates, sorted), their values [n, 512, nc] and masks [n, 512]
        (index order x, y, z: offset 64 x + 8 y + z)."""
        lo = self.ijk0 & 7                                   # pad the block onto the 8^3 leaf lattice
        base = self.ijk0 - lo
        hi = (-(lo + np.array(self.active.shape))) % 8
        pad = [(int(a), int(b)) for a, b in zip(lo, hi)]
        sto = np.pad(self.stored, pad)
        b = [s // 8 for s in sto.shape]
        occ = sto.reshape(b[0], 8, b[1], 8, b[2], 8).any(axis=(1, 3, 5))
        ix, iy, iz = np.nonzero(occ)                         # C order: sorted by x, then y, then z
        origins = base + 8 * np.stack([ix, iy, iz], axis=1).astype(np.int64)
        if not len(ix):
            return origins, np.zeros((0, 512, self.nc), self.dtype), np.zeros((0, 512), bool)
        v = self.values.reshape(self.active.shape + (self.nc,))
        v = np.where(self.stored[..., None], v, self.background)
        v = np.pad(v, pad + [(0, 0)])
        for a, (p0, p1) in enumerate(pad):                   # the padding: background too
            if p0:
                v[(slice(None),) * a + (slice(0, p0),)] = self.background
            if p1:
                v[(slice(None),) * a + (slice(v.shape[a] - p1, None),)] = self.background
        vals = v.reshape(b[0], 8, b[1], 8, b[2], 8, self.nc)[ix, :, iy, :, iz, :]     # [n, 8, 8, 8, nc]
        masks = np.pad(self.active, pad).reshape(b[0], 8, b[1], 8, b[2], 8)[ix, :, iy, :, iz, :]
        return origins, vals.reshape(-1, 512, self.nc), masks.reshape(-1, 512)

    def _tree(self):
        """(topology bytes, buffer bytes) of Tree_*_5_4_3."""
        origins, vals, masks = self._leaves()
        bg = self.background.tobytes()
        topo = [struct.pack("<i", 1), bg]                    # buffer count, background
        bufs = []
        if not len(origins):
            topo.append(struct.pack("<II", 0, 0))
            return b"".join(topo), b""
        r5 = origins & ~np.int64(4095)
        roots = np.unique(r5, axis=0)                        # sorted by x, then y, then z (Coord's order)
        topo.append(struct.pack("<II", 0, len(roots)))       # no tiles, the children
        bg_vals = lambda n: np.broadcast_to(self.background, (n, self.nc)).astype(self.dtype)  # noqa: E731
        for r in roots:
            in5 = np.nonzero((r5 == r).all(axis=1))[0]
            o4 = origins[in5] & ~np.int64(127)
            c4, inv4 = np.unique(o4, axis=0, return_inverse=True)
            loc4 = (c4 - r) >> 7
            n4 = (loc4[:, 0] << 10) + (loc4[:, 1] << 5) + loc4[:, 2]
            order4 = np.argsort(n4)
            child5 = np.zeros(32 ** 3, bool)
            child5[n4] = True
            topo.append(struct.pack("<3i", *r.astype(np.int32)))
            topo.append(_mask(child5) + _mask(np.zeros(32 ** 3, bool)) + _values(bg_vals(32 ** 3)))
            for a in order4:
                leaves = in5[inv4.ravel() == a]
                loc3 = (origins[leaves] - c4[a]) >> 3
                n3 = (loc3[:, 0] << 8) + (loc3[:, 1] << 4) + loc3[:, 2]
                child4 = np.zeros(16 ** 3, bool)
                child4[n3] = True
                topo.append(_mask(child4) + _mask(np.zeros(16 ** 3, bool)) + _values(bg_vals(16 ** 3)))
                for li in leaves[np.argsort(n3)]:
                    vm = _mask(masks[li])
                    topo.append(vm)
                    bufs.append(vm + _values(vals[li]))
        return b"".join(topo), b"".join(bufs)

    def _metadata(self) -> bytes:
        any_ = [np.nonzero(self.active.any(axis=tuple(b for b in range(3) if b != a)))[0] for a in range(3)]
        has = all(len(x) for x in any_)
        lo = np.array([x[0] for x in any_]) + self.ijk0 if has else np.zeros(3, int)
        hi = np.array([x[-1] for x in any_]) + self.ijk0 if has else np.zeros(3, int)
        m = {"name": self.name, "class": self.grid_class, "file_compression": "zip", "is_saved_as_half_float": False,
             "file_bbox_min": ("vec3i", lo.astype(np.int32)), "file_bbox_max": ("vec3i", hi.astype(np.int32)),
             "file_voxel_count": int(self.active.sum()),
             "file_mem_bytes": int(self.active.sum()) * self.nc * np.dtype(self.dtype).itemsize}
        if self.nc == 3:
            m["vector_type"] = self.vector_type
        m.update(self.meta)
        return _meta(m)

    def _transform(self) -> bytes:
        s = self.voxel_size
        return _str("ScaleTranslateMap") + np.array(
            [self.origin, s, s, 1 / s, 1 / s ** 2, 0.5 / s], "<f8").tobytes()


def write(path, grids, meta: dict | None = None) -> Path:
    """Write the grids to one .vdb file (names must be unique)."""
    names = [g.name for g in grids]
    if len(set(names)) != len(names):
        raise ValueError(f"grid names must be unique: {names}")
    head = (struct.pack("<qIII?", MAGIC, FILE_VERSION, *LIBRARY_VERSION, True)
            + str(uuid.uuid4()).upper().encode() + _meta(meta or {}) + struct.pack("<i", len(grids)))
    out = bytearray(head)
    for g in grids:
        out += _str(g.name) + _str(f"Tree_{g.tname}_5_4_3") + _str("")
        pos = len(out)
        out += bytes(24)                                     # grid, block, end positions (filled below)
        grid_pos = len(out)
        topo, bufs = g._tree()
        out += struct.pack("<I", COMPRESS_ZIP) + g._metadata() + g._transform() + topo
        block_pos = len(out)
        out += bufs
        out[pos:pos + 24] = struct.pack("<qqq", grid_pos, block_pos, len(out))
    path = Path(path)
    path.write_bytes(bytes(out))
    return path
