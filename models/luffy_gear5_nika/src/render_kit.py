"""Render final NO-AMS kit previews from work/kit_world.pkl + manifest.json (Cycles CPU)."""
from __future__ import annotations

import json
import math
import pickle
import sys
from pathlib import Path

import numpy as np
import bpy
from mathutils import Vector

from blib import reset_scene, mesh_obj, setup_studio, render_sheet, get_mat, PALETTE

ROOT = Path(__file__).resolve().parents[1]
PREV = ROOT / "previews"
PREV.mkdir(exist_ok=True)

# Display colors tuned to real filament appearance (sRGB-ish linear inputs)
FILAMENT = {
    "WHITE":  ((0.92, 0.92, 0.90, 1.0), 0.42),
    "SKIN":   ((0.86, 0.55, 0.36, 1.0), 0.50),
    "PURPLE": ((0.30, 0.12, 0.50, 1.0), 0.50),
    "STRAW":  ((0.80, 0.58, 0.26, 1.0), 0.62),
    "RED":    ((0.66, 0.05, 0.08, 1.0), 0.44),
    "BLACK":  ((0.025, 0.022, 0.028, 1.0), 0.50),
    "BROWN":  ((0.20, 0.10, 0.05, 1.0), 0.58),
    "GOLD":   ((0.88, 0.60, 0.14, 1.0), 0.30),
    "MOUTH":  ((0.22, 0.03, 0.05, 1.0), 0.65),
    "SCAR":   ((0.72, 0.32, 0.27, 1.0), 0.55),
    "PINK":   ((0.90, 0.36, 0.44, 1.0), 0.42),
}


def mat_for(color: str) -> bpy.types.Material:
    name = f"FIL_{color}"
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    rgba, rough = FILAMENT[color]
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = rough
    if color == "GOLD":
        bsdf.inputs["Metallic"].default_value = 0.65
    m.diffuse_color = rgba
    return m


def load_kit():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    with open(ROOT / "work" / "kit_world.pkl", "rb") as f:
        world = pickle.load(f)
    color_of = {p["code"]: p["color"] for p in manifest["parts"]}
    title_of = {p["code"]: p["title_ru"] for p in manifest["parts"]}
    objs = {}
    for code, (v, f, _) in world.items():
        col = color_of[code]
        ob = mesh_obj(code, v, f, color=None, smooth=True)
        ob.data.materials.clear()
        ob.data.materials.append(mat_for(col))
        objs[code] = ob
    return objs, manifest


def render_hero(objs):
    open_objs = [ob for code, ob in objs.items() if not code.startswith(("H13_", "H14_"))]
    laugh_objs = [ob for code, ob in objs.items() if not code.startswith(("H10_", "H11_", "H12_"))]
    views = [
        ("FRONT — open Nika rings", (0, 430, 132), (4, 0, 124), 258),
        ("3/4 LEFT (spread hand)", (250, 350, 148), (4, 0, 124), 258),
        ("3/4 RIGHT (fist & knot)", (-250, 350, 148), (4, 0, 124), 258),
        ("LOW HERO 3/4", (150, 390, 95), (4, 0, 130), 258),
        ("SIDE", (-430, 0, 132), (4, 0, 124), 258),
        ("BACK — hat & cloud arc", (0, -430, 135), (4, 0, 124), 258),
    ]
    render_sheet(open_objs, str(PREV / "preview.png"), views, tile=(560, 680), cols=3, samples=64)
    render_sheet(
        open_objs, str(PREV / "face_variants.png"),
        views=[
            ("OPEN — red concentric Nika rings", (18, 220, 186), (2, 0, 182), 54),
            ("LAUGH — swappable ^ ^ inserts", (18, 220, 186), (2, 0, 182), 54),
            ("FACE + X-SCAR + COLLAR 3/4", (95, 250, 185), (4, 2, 162), 105),
        ],
        tile=(620, 620), cols=3, samples=64,
        view_objs=[open_objs, laugh_objs, open_objs],
    )


def render_exploded(objs):
    """Pull main assemblies apart along their real insertion axes into an exploded sheet."""
    offsets = {
        # head & wig up along neck axis
        **{c: (6.0, 0.0, 34.0) for c in objs if c.startswith("H0") or c.startswith("H1")},
        "H02_wig": (6.0, -4.0, 52.0),
        "B01_torso": (0.0, 0.0, 6.0),
        "C01_shirt": (0.0, 0.0, 22.0),
        "A03_hat_cord": (0.0, -4.0, 18.0),
        "A01_hat_straw": (0.0, -30.0, 10.0),
        "A02_hat_band": (0.0, -30.0, 10.0),
        "B03_arm_R": (-26.0, 0.0, 4.0),
        "B04_arm_L": (26.0, 0.0, 4.0),
        "B05_leg_R": (-16.0, 14.0, 0.0),
        "B06_leg_L": (12.0, 0.0, 0.0),
        "C02_shorts": (0.0, 0.0, -8.0),
        "C03_sash_front": (0.0, 22.0, 0.0),
        "C04_sash_back": (0.0, -20.0, 0.0),
        "C05_knot": (-18.0, 4.0, 0.0),
        "C06_tail_1": (-18.0, 4.0, 0.0),
        "C07_tail_2": (-18.0, 4.0, 0.0),
        "W01_hagoromo_low": (0.0, -18.0, 24.0),
        "W02_hagoromo_high": (18.0, -18.0, 34.0),
        "W04_heel_wisp": (-18.0, -8.0, 10.0),
    }
    moved = []
    for code, ob in objs.items():
        if code.startswith(("H13_", "H14_")):
            ob.hide_render = True
            continue
        dup = ob.copy()
        dup.data = ob.data
        bpy.context.scene.collection.objects.link(dup)
        off = offsets.get(code, (0.0, 0.0, 0.0))
        dup.location = Vector(off)
        moved.append(dup)
    render_sheet(
        moved, str(PREV / "exploded.png"),
        views=[
            ("EXPLODED — front 3/4 (assembly axes)", (250, 400, 160), (4, 0, 138), 305),
            ("EXPLODED — rear 3/4 (brackets & keys)", (-230, -390, 170), (4, -4, 138), 305),
        ],
        tile=(760, 820), cols=2, samples=56,
    )
    for d in moved:
        bpy.data.objects.remove(d, do_unlink=True)


if __name__ == "__main__":
    reset_scene()
    objs, manifest = load_kit()
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "hero"):
        render_hero(objs)
    if which in ("all", "exploded"):
        render_exploded(objs)
