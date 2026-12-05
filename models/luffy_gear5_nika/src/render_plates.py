"""Render top-down contact sheet of all exported PLATE_*.stl on 220x220 mm beds."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import bpy
import trimesh
from mathutils import Vector

from blib import reset_scene, mesh_obj, render_sheet
from render_kit import mat_for, ROOT, PREV


def main() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    reset_scene()
    # Bed frame (220 x 220 mm) centered at (110, 110)
    bed_mat = bpy.data.materials.new("BedGrid")
    bed_mat.use_nodes = True
    bsdf = bed_mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.10, 0.11, 0.13, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.85
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(110.0, 110.0, -0.35))
    bed = bpy.context.object
    bed.name = "_Bed"
    bed.dimensions = (220.0, 220.0, 0.6)
    bed.data.materials.append(bed_mat)
    # thin border strips
    for dx, dy, sx, sy in ((110, 0.4, 220, 0.8), (110, 219.6, 220, 0.8), (0.4, 110, 0.8, 220), (219.6, 110, 0.8, 220)):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(dx, dy, 0.05))
        b = bpy.context.object
        b.name = "_BedEdge"
        b.dimensions = (sx, sy, 0.2)
        edge_m = bpy.data.materials.get("BedEdgeMat")
        if edge_m is None:
            edge_m = bpy.data.materials.new("BedEdgeMat")
            edge_m.use_nodes = True
            edge_m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.65, 0.15, 1.0)
        b.data.materials.append(edge_m)

    views = []
    view_objs = []
    for pl in manifest["plates"]:
        fn = pl["file"]
        tm = trimesh.load(ROOT / fn, process=False)
        col = pl["color"]
        ob = mesh_obj(fn, np.asarray(tm.vertices), np.asarray(tm.faces), color=None, smooth=True)
        ob.data.materials.clear()
        ob.data.materials.append(mat_for(col))
        bed_parts = [o for o in bpy.context.scene.objects if o.name.startswith("_Bed")]
        view_objs.append(bed_parts + [ob])
        bb = pl["bbox_mm"]
        mn = pl["min_mm"]
        short = Path(fn).stem.replace("PLATE_", "")
        span = max(bb[0], bb[1])
        if span < 110.0:
            cx, cy = mn[0] + bb[0] / 2.0, mn[1] + bb[1] / 2.0
            ortho = max(span * 1.30 + 10.0, 18.0)
            label = f"{short} [ZOOM] {bb[0]:.0f}x{bb[1]:.0f} n={len(pl['parts'])}"
        else:
            cx, cy, ortho = 110.0, 110.0, 238.0
            label = f"{short}  {bb[0]:.0f}x{bb[1]:.0f}x{bb[2]:.0f}  n={len(pl['parts'])}"
        views.append((label, (cx, cy, 420.0), (cx, cy, 0.0), ortho))

    render_sheet(view_objs[0], str(PREV / "plates_preview.png"), views,
                 tile=(440, 440), cols=4, samples=24, view_objs=view_objs)
    print("Saved plates_preview.png with", len(views), "plates")


if __name__ == "__main__":
    main()
