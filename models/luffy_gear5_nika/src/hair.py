"""Gear 5 Nika flame-cloud wig: fitted skull cap + lenticular S-flame locks + spiral vortex curls."""
from __future__ import annotations

import math
import numpy as np
import bpy
import bmesh

from blib import (
    mesh_obj, sweep, spiral_pts, voxel_remesh, m_bool, m_union_list, to_manifold, from_manifold,
    apply_mod,
)


def hairline_z(x: float, y: float) -> float:
    ax = abs(x)
    if y > 2.0:
        # front: center widow's peak at 23.4, slight rise at 4.5, temples dip at 9.5
        z = 23.4 + 2.2 * math.exp(-((ax - 4.5) / 2.2) ** 2) - 3.2 * max(0.0, (ax - 6.5) / 4.5)
        return z
    elif y > -3.0:
        return 18.5 - 2.0 * max(0.0, (ax - 8.0) / 4.0)
    else:
        # nape behind ears
        return 11.5 + 2.5 * (ax / 11.0)


def build_cap(skin: bpy.types.Object, clearance: float = 0.18, thickness: float = 1.5) -> bpy.types.Object:
    me = skin.data.copy()
    cap = bpy.data.objects.new("hair_cap", me)
    bpy.context.collection.objects.link(cap)
    bm = bmesh.new()
    bm.from_mesh(me)
    dels = [f for f in bm.faces if hairline_z(f.calc_center_median().x, f.calc_center_median().y) > f.calc_center_median().z]
    bmesh.ops.delete(bm, geom=dels, context="FACES")
    # push surface outward along normals by clearance so it clears the skull
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * clearance
    bm.to_mesh(me)
    bm.free()
    sol = cap.modifiers.new("CapSolid", "SOLIDIFY")
    sol.thickness = thickness
    sol.offset = 1.0
    sol.use_even_offset = False
    sol.use_rim = True
    apply_mod(cap, sol)
    cap.data.materials.clear()
    return cap


def flame_lock(name: str, pts, w0: float, w1: float, thick_ratio: float = 0.62,
               up=(0, 1, 0), twist: float = 0.0, power: float = 0.9) -> bpy.types.Object:
    n = len(pts)
    # plump root/mid body, sharp flame tip
    ws = np.linspace(w0, w1, n)
    hs = ws * thick_ratio
    return sweep(name, pts, widths=ws, thicknesses=hs, color="WHITE", up_hint=up,
                 sides=14, profile="lens", samples_per_seg=7, twist=twist,
                 taper_power=power, min_tip=0.42)


def swirl_lock(name: str, root, pre, center, u_dir, v_dir, n_dir, r0: float = 3.2, turns: float = 1.25,
               w0: float = 2.5) -> list[bpy.types.Object]:
    """A thick cloud-lock coiling into a 3D spiral vortex tip."""
    sp = spiral_pts(center, u_dir, v_dir, n_dir, r_start=r0, r_end=0.45, turns=turns,
                    lead_in=None, axial_shift=0.9, steps=22)
    # downsample spiral into control points for smooth Catmull-Rom
    ctrl = [np.asarray(root, float), *[np.asarray(p, float) for p in pre]]
    ctrl += [sp[i] for i in range(0, len(sp), 4)] + [sp[-1]]
    n = len(ctrl)
    ws = np.linspace(w0, 0.95, n)
    ob = sweep(name, ctrl, widths=ws, thicknesses=ws * 0.85, color="WHITE", up_hint=n_dir,
               sides=14, profile="ellipse", samples_per_seg=5, taper_power=0.32, min_tip=0.40)
    from blib import add_uvsphere
    plug = add_uvsphere(name + "_core", np.asarray(center, float) + np.asarray(n_dir, float) * 0.55,
                        (1.15, 1.15, 1.15), "WHITE", 20, 14)
    return [ob, plug]


def build_hair(skin: bpy.types.Object, voxel: float = 0.0) -> bpy.types.Object:
    cap = build_cap(skin, clearance=0.18, thickness=1.5)
    pieces = [cap]

    # --- Front bangs (S-curved, framing forehead without covering eyes/brows) ---
    bangs = [
        # center S-lock between brows
        ([(0.4, 5.8, 27.2), (0.8, 8.2, 25.6), (-0.5, 9.6, 24.1), (0.4, 10.0, 22.9), (-0.5, 9.7, 22.0)], 2.5, 2.1, -25),
        # right front bang
        ([(-3.2, 5.6, 27.0), (-4.3, 8.0, 25.2), (-3.7, 9.3, 23.4), (-4.6, 9.2, 21.9)], 2.6, 2.1, 20),
        # left front bang
        ([(3.5, 5.5, 27.0), (4.6, 7.9, 25.2), (3.9, 9.2, 23.5), (4.8, 9.0, 22.0)], 2.6, 2.1, -20),
        # right temple lock (in front of ear)
        ([(-7.8, 4.2, 25.2), (-9.2, 6.0, 23.2), (-8.8, 6.9, 21.0), (-9.6, 6.6, 19.6)], 2.4, 1.8, 15),
        # left temple lock
        ([(8.0, 4.1, 25.2), (9.4, 5.9, 23.2), (9.0, 6.8, 21.0), (9.8, 6.5, 19.7)], 2.4, 1.8, -15),
    ]
    for i, (pts, w0, w1, tw) in enumerate(bangs):
        pieces.append(flame_lock(f"bang_{i}", pts, w0, w1, 0.60, up=(0, 1, 0), twist=tw, power=0.85))

    # --- Crown & halo flame tongues (sharp hooked S-tips) ---
    flames = [
        # top center flames sweeping up & back
        ([(0.0, 1.5, 29.0), (0.5, 0.5, 34.5), (-0.8, -2.5, 39.5), (1.2, -4.0, 43.5), (-0.6, -3.0, 46.0)], 3.4, 2.8, 30),
        ([(-3.8, 0.8, 28.5), (-5.2, -0.2, 33.8), (-6.8, -2.8, 38.2), (-5.4, -4.8, 41.8), (-7.0, -4.2, 43.8)], 3.3, 2.6, -25),
        ([(4.0, 0.6, 28.5), (5.6, -0.4, 33.6), (7.2, -3.0, 38.0), (5.8, -5.0, 41.5), (7.4, -4.4, 43.5)], 3.3, 2.6, 25),
        # upper-side flames flaring outward then hooking up
        ([(-8.5, 0.0, 26.5), (-12.2, -0.8, 30.2), (-15.8, -2.2, 33.0), (-17.5, -3.2, 36.8), (-16.2, -3.6, 39.2)], 3.2, 2.6, 40),
        ([(8.7, -0.2, 26.5), (12.5, -1.0, 30.0), (16.2, -2.4, 32.8), (17.8, -3.4, 36.5), (16.5, -3.8, 39.0)], 3.2, 2.6, -40),
        # mid-side flames
        ([(-10.8, -2.5, 22.0), (-14.5, -3.8, 24.8), (-18.2, -5.2, 26.5), (-20.2, -5.8, 29.8)], 3.1, 2.5, 35),
        ([(11.0, -2.7, 22.0), (14.8, -4.0, 24.6), (18.5, -5.4, 26.3), (20.5, -6.0, 29.6)], 3.1, 2.5, -35),
        # lower-side / above-ear flicks
        ([(-11.2, -1.5, 17.5), (-14.2, -2.5, 19.2), (-16.8, -3.5, 19.8), (-18.0, -3.8, 22.5)], 2.7, 2.1, 20),
        ([(11.4, -1.7, 17.5), (14.5, -2.7, 19.0), (17.0, -3.7, 19.6), (18.2, -4.0, 22.3)], 2.7, 2.1, -20),
        # back crown flames
        ([(-5.5, -6.5, 27.0), (-8.0, -10.5, 31.5), (-9.5, -13.5, 35.5), (-7.8, -15.0, 39.0)], 3.3, 2.7, 30),
        ([(5.8, -6.5, 27.0), (8.3, -10.5, 31.3), (9.8, -13.5, 35.2), (8.1, -15.0, 38.8)], 3.3, 2.7, -30),
        ([(0.0, -8.5, 28.0), (0.6, -12.5, 32.5), (-0.8, -15.8, 36.5), (1.0, -17.2, 40.0)], 3.4, 2.8, 0),
        # back mid & nape flames
        ([(-9.5, -7.0, 21.5), (-13.2, -10.2, 24.0), (-15.8, -12.8, 27.5), (-15.0, -14.2, 30.8)], 3.0, 2.4, 25),
        ([(9.8, -7.0, 21.5), (13.5, -10.2, 23.8), (16.1, -12.8, 27.2), (15.3, -14.2, 30.5)], 3.0, 2.4, -25),
        ([( -2.2, -2.5, 28.5), (-2.8, -4.5, 34.0), (-1.5, -7.5, 38.5), (-3.0, -9.0, 41.5)], 4.2, 3.4, 15),
        ([(2.4, -2.5, 28.5), (3.0, -4.5, 33.8), (1.7, -7.5, 38.2), (3.2, -9.0, 41.2)], 4.2, 3.4, -15),
        ([(-6.5, 1.5, 28.0), (-8.5, 0.5, 32.5), (-10.5, -1.5, 36.5), (-9.2, -2.5, 39.8)], 3.8, 3.0, 30),
        ([(6.8, 1.3, 28.0), (8.8, 0.3, 32.3), (10.8, -1.7, 36.2), (9.5, -2.7, 39.5)], 3.8, 3.0, -30),
        ([(-8.5, -8.5, 15.5), (-11.5, -11.5, 16.8), (-13.8, -13.5, 19.5), (-13.0, -14.5, 22.0)], 2.7, 2.1, 15),
        ([(8.8, -8.5, 15.5), (11.8, -11.5, 16.6), (14.0, -13.5, 19.3), (13.2, -14.5, 21.8)], 2.7, 2.1, -15),
        ([(-3.5, -10.0, 16.0), (-4.8, -13.2, 19.5), (-3.6, -15.8, 23.5), (-4.8, -16.5, 26.8)], 2.9, 2.3, 20),
        ([(3.8, -10.0, 16.0), (5.1, -13.2, 19.3), (3.9, -15.8, 23.3), (5.1, -16.5, 26.6)], 2.9, 2.3, -20),
        ([(0.0, -10.5, 14.5), (-0.6, -13.8, 17.5), (0.8, -16.0, 21.5)], 2.8, 2.2, 0),
        ([(-6.0, -9.5, 12.5), (-8.5, -12.0, 12.8), (-10.5, -13.5, 15.5)], 2.8, 2.2, 15),
        ([(6.2, -9.5, 12.5), (8.7, -12.0, 12.6), (10.7, -13.5, 15.3)], 2.8, 2.2, -15),
        ([(0.0, -10.8, 11.5), (-1.2, -13.5, 13.2), (0.8, -15.2, 16.5)], 2.9, 2.3, 0),
    ]
    for i, (pts, w0, w1, tw) in enumerate(flames):
        pieces.append(flame_lock(f"flame_{i}", pts, w0, w1, 0.58, up=(0, 1, 0), twist=tw, power=0.95))

    # --- Signature Nika spiral vortex curls ---
    swirls = [
        # front-top right & left swirls (visible from front, above bangs)
        ("swirl_FR", (-6.5, 3.8, 27.5), [(-8.2, 5.2, 29.8)], (-8.6, 4.6, 32.6), (1, 0, 0), (0, 0, 1), (0, 1, 0), 2.9, 1.20, 2.4),
        ("swirl_FL", (6.8, 3.6, 27.5), [(8.5, 5.0, 29.6)], (8.9, 4.4, 32.4), (-1, 0, 0), (0, 0, 1), (0, 1, 0), 2.9, 1.20, 2.4),
        # upper outer swirls
        ("swirl_UR", (-11.5, -4.5, 29.5), [(-13.5, -6.0, 33.0)], (-12.8, -6.5, 36.2), (1, 0, 0), (0, 0, 1), (0, 1, 0), 2.6, 1.15, 2.3),
        ("swirl_UL", (11.8, -4.5, 29.5), [(13.8, -6.0, 32.8)], (13.1, -6.5, 36.0), (-1, 0, 0), (0, 0, 1), (0, 1, 0), 2.6, 1.15, 2.3),
        # back swirl (reads from rear view)
        ("swirl_B", (3.5, -9.5, 23.5), [(6.2, -12.5, 26.5)], (5.5, -13.2, 30.0), (1, 0, 0), (0, 0, 1), (0, -1, 0), 2.8, 1.25, 2.4),
    ]
    for name, root, pre, cen, ud, vd, nd, r0, turns, w0 in swirls:
        pieces.extend(swirl_lock(name, root, pre, cen, ud, vd, nd, r0, turns, w0))

    wig = m_union_list(pieces, "hair_wig", "WHITE", voxel=voxel, smooth_iter=1)
    # Re-cut the inner skull cavity with head skin dilated by 0.18 mm so no flame root pokes through the face/skull
    inner = to_manifold(skin).refine(1)
    from blib import obj_to_trimesh
    # dilate via Blender displace along normals on a copy of skin
    me = skin.data.copy()
    tmp = bpy.data.objects.new("_skull_clear", me)
    bpy.context.collection.objects.link(tmp)
    bm = bmesh.new(); bm.from_mesh(me); bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * 0.18
    bm.to_mesh(me); bm.free()
    wig = m_bool(wig, tmp, "DIFFERENCE")
    return wig
