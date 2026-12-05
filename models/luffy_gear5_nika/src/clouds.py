"""Nika clouds: billowing hagoromo arc (~250 mm peak) and cumulus support base."""
from __future__ import annotations

import math
import numpy as np
import bpy

from blib import (
    mesh_obj, add_uvsphere, sweep, spiral_pts, catmull_rom, rm_frames, interp_param,
    m_bool, m_union_list, to_manifold, from_manifold, trs, transform_obj,
)
from hair import swirl_lock
from clothes import clearance_of


def _box(name, lo, hi):
    x0, y0, z0 = lo; x1, y1, z1 = hi
    V = [(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),(x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]
    F = [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
    return mesh_obj(name, V, F, smooth=False)


def build_hagoromo():
    # Main flowing cloud-ribbon path behind shoulders and high above the flame hair
    pts = [
        (-34.0, -9.0, 166.0),
        (-22.0, -12.0, 158.5),
        (-8.0, -13.5, 157.5),
        (8.0, -13.5, 160.0),
        (22.0, -14.0, 168.0),
        (34.0, -13.0, 185.0),
        (37.0, -12.0, 206.0),
        (28.0, -11.0, 228.0),
        (10.0, -10.5, 243.5),
        (-9.0, -10.5, 245.5),
        (-24.0, -10.5, 236.0),
        (-29.0, -10.5, 222.0),
    ]
    n_ctrl = len(pts)
    path = catmull_rom(pts, 8)
    n = len(path)
    T, N, B = rm_frames(path, up_hint=(0, 1, 0))
    ws = interp_param([4.6, 7.8, 8.4, 8.2, 7.8, 7.4, 7.8, 8.6, 8.8, 8.2, 7.0, 4.6], n)
    ts = ws * 0.42
    # Scalloped cumulus puffs along both edges of the ribbon
    rng = np.random.default_rng(42)
    ws = ws * 1.08
    ribbon = sweep("_hag_ribbon2", path, widths=ws, thicknesses=ws * 0.46, color="WHITE",
                   up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=1, taper_power=0.0,
                   billow=0.35, billow_freq=22, sides=24)
    puffs = [ribbon]
    idxs = np.linspace(5, n - 6, 44).astype(int)
    for k, i in enumerate(idxs):
        for sgn in (-1.0, 1.0):
            if (k + (1 if sgn > 0 else 0)) % 3 == 0:
                continue
            r = rng.uniform(3.4, 4.8)
            c = path[i] + N[i] * (sgn * ws[i] * 0.42) + B[i] * rng.uniform(-0.6, 0.6)
            puffs.append(add_uvsphere(f"_hp_{k}_{int(sgn)}", tuple(c), (r * 1.18, r * 0.58, r), "WHITE", 18, 12))

    # Spiral vortex curls at both ends (in XZ plane facing viewer)
    end_u = T[-1]  # points down-left
    # left-end curl at start
    puffs.extend(swirl_lock("_hag_sw_start", tuple(path[2]), [(-39.5, -9.5, 168.5), (-44.5, -9.5, 175.5)], (-42.0, -9.5, 178.5),
                            (0, 0, 1), (1, 0, 0), (0, 1, 0), 4.8, 1.35, 4.2))
    # top-left vortex curl at end
    c_end = (-22.0, -10.5, 216.5)
    puffs.extend(swirl_lock("_hag_sw_end", tuple(path[-2]), [(-28.5, -10.5, 218.5)], c_end,
                            (1, 0, 0), (0, 0, -1), (0, 1, 0), 5.2, 1.40, 4.3))

    hag = m_union_list(puffs, "hagoromo", "WHITE", voxel=0.36, smooth_iter=2)
    return hag


def build_base(sandal_l, leg_r_heel_pt):
    # Cumulus cloud cluster on Z=0..21.5 under supporting (+X) sandal
    puffs = []
    rng = np.random.default_rng(7)
    centers = [
        (18.5, 3.0, 12.0, 11.2),
        (18.5, -9.0, 9.5, 10.5), (21.0, 13.5, 9.0, 10.0),
        (6.0, 2.0, 8.5, 11.5), (31.0, 2.0, 8.5, 10.5),
        (5.0, -13.0, 7.5, 10.0), (6.5, 15.0, 7.8, 9.8),
        (-8.0, -4.0, 8.0, 11.0), (-16.0, 5.0, 7.0, 9.5),
        (-12.0, -15.0, 6.5, 9.0), (18.0, -18.0, 6.5, 8.8),
        (29.0, -10.0, 7.0, 8.6), (-4.0, 16.0, 6.5, 8.6),
        (14.0, 21.0, 6.0, 7.8), (-22.0, -5.0, 6.0, 8.0),
    ]
    for i, (x, y, z, r) in enumerate(centers):
        puffs.append(add_uvsphere(f"_bp_{i}", (x, y, z), (r * 1.08, r, r * 0.88), "WHITE", 28, 18))
    # smaller scallop puffs around perimeter
    for k in range(16):
        a = 2 * math.pi * k / 16.0
        x = 7.5 + 27.5 * math.cos(a)
        y = 1.5 + 21.5 * math.sin(a)
        r = rng.uniform(5.0, 7.2)
        puffs.append(add_uvsphere(f"_bs_{k}", (x, y, 5.2), (r, r * 0.95, r * 0.82), "WHITE", 22, 14))

    # Two decorative horizontal cloud swirls on front & back rim
    puffs.extend(swirl_lock("_base_sw_f", (16.0, 19.0, 7.0), [(22.0, 23.0, 8.0)], (26.0, 22.5, 10.0),
                            (-1, 0, 0), (0, 0, 1), (0, 1, 0), 3.0, 1.15, 2.6))
    puffs.extend(swirl_lock("_base_sw_l", (-8.0, -13.0, 7.5), [(-14.0, -18.0, 9.0)], (-18.5, -17.5, 11.5),
                            (1, 0, 0), (0, 0, 1), (0, 1, 0), 3.2, 1.15, 2.6))

    base = m_union_list(puffs, "cloud_base", "WHITE", voxel=0.40, smooth_iter=2)
    # Flat print-bed bottom at Z=0
    base = m_bool(base, _box("_zcut", (-60, -50, 0.0), (60, 60, 60.0)), "INTERSECT")

    # Seat recess + two keyed peg holes matching supporting sandal sole
    base = m_bool(base, clearance_of(sandal_l, 0.20, "_sandal_seat"), "DIFFERENCE")
    return base


def build_heel_wisp(leg_r):
    """Secondary S-curved cloud plume rising from base rear to cradle the tucked heel."""
    pts = [(-8.0, -10.0, 9.0), (-18.0, -9.0, 26.0), (-25.0, -3.5, 44.0), (-23.5, 2.0, 60.0), (-22.5, 7.0, 76.5)]
    path = catmull_rom(pts, 6)
    n = len(path)
    T, N, B = rm_frames(path, up_hint=(0, 1, 0))
    ws = interp_param([8.5, 6.2, 5.6, 5.4, 6.4], n)
    w = sweep("_wisp_core", path, widths=ws, thicknesses=ws * 0.88, color="WHITE",
              up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=1, taper_power=0.0, sides=24)
    parts = [w]
    rng = np.random.default_rng(11)
    for k, i in enumerate(np.linspace(2, n - 3, 14).astype(int)):
        sgn = 1.0 if k % 2 == 0 else -1.0
        r = rng.uniform(3.6, 5.4)
        c = path[i] + N[i] * (sgn * ws[i] * 0.55) + B[i] * rng.uniform(-0.8, 0.8)
        parts.append(add_uvsphere(f"_wp_{k}", tuple(c), (r, r * 0.92, r * 1.08), "WHITE", 20, 14))
    parts.extend(swirl_lock("_wisp_sw", tuple(path[12]), [(-28.5, -2.5, 42.0)], (-31.0, -2.0, 47.5),
                            (0, 0, 1), (-1, 0, 0), (0, 1, 0), 3.2, 1.20, 2.8))
    wisp = m_union_list(parts, "heel_wisp", "WHITE", voxel=0.36, smooth_iter=2)
    wisp = m_bool(wisp, clearance_of(leg_r, 0.20, "_heel_clr"), "DIFFERENCE")
    return wisp
