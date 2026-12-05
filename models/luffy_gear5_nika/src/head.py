"""Gear 5 Nika anime head sculpt v3 + swappable NO-AMS face inserts.

Skin head: chin Z=0 .. crown Z=29 mm, width ~23.4 mm. +Y = front.
"""
from __future__ import annotations

import math
import numpy as np
import bpy
import bmesh
from scipy.interpolate import CubicSpline

from blib import (
    mesh_obj, add_uvsphere, subsurf, voxel_remesh, laplacian_smooth,
    sweep, trs, transform_obj, m_bool, m_union_list, to_manifold, from_manifold,
)

HEAD_H = 29.0


def _gauss(p, c, r):
    d = (p - np.asarray(c, dtype=float)) / np.asarray(r, dtype=float)
    return np.exp(-0.5 * np.sum(d * d, axis=-1))


def build_skull_cage(nz: int = 50, nt: int = 72):
    zk  = np.array([0.0, 1.5, 3.5, 6.5, 10.0, 14.0, 18.0, 21.5, 24.5, 27.0, 29.0])
    wxk = np.array([5.8, 8.5, 9.8, 10.6, 11.2, 11.7, 11.7, 11.4, 10.8, 9.4, 5.2])
    fyk = np.array([6.6, 7.9, 8.6, 9.0, 9.2, 9.1, 8.9, 8.6, 8.3, 7.7, 5.4])
    byk = np.array([6.2, 6.8, 7.6, 8.8, 10.0, 10.9, 11.5, 11.7, 11.5, 10.5, 7.2])
    cyk = np.array([1.5, 1.4, 1.2, 0.8, 0.45, 0.2, 0.0, -0.1, -0.2, -0.2, -0.1])
    cs_wx, cs_fy, cs_by, cs_cy = [CubicSpline(zk, a) for a in (wxk, fyk, byk, cyk)]

    verts = [[0.0, float(cs_cy(0.0)), 0.0]]
    faces = []
    for i in range(1, nz):
        v = i / nz
        z = HEAD_H * v
        ring = math.sin(math.pi * v) ** 0.36
        wx = max(float(cs_wx(z)) * ring, 0.4)
        fy, by, cy = float(cs_fy(z)), float(cs_by(z)), float(cs_cy(z))
        for j in range(nt):
            th = 2.0 * math.pi * j / nt
            s, c = math.sin(th), math.cos(th)
            x = wx * s
            y = cy + fy * ring * (max(c, 0.0) ** 0.82) if c >= 0 else cy + by * ring * c
            verts.append([x, y, z])
    top_idx = len(verts)
    verts.append([0.0, float(cs_cy(HEAD_H)), HEAD_H])

    for j in range(nt):
        faces.append((0, 1 + (j + 1) % nt, 1 + j))
    for i in range(nz - 2):
        r0, r1 = 1 + i * nt, 1 + (i + 1) * nt
        for j in range(nt):
            j2 = (j + 1) % nt
            faces.append((r0 + j, r0 + j2, r1 + j2, r1 + j))
    rl = 1 + (nz - 2) * nt
    for j in range(nt):
        faces.append((rl + j, rl + (j + 1) % nt, top_idx))

    ob = mesh_obj("head_skin", verts, faces, color="SKIN")
    subsurf(ob, levels=1, apply=True)
    return ob


def sculpt_face(ob: bpy.types.Object) -> bpy.types.Object:
    me = ob.data
    P = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", P)
    P = P.reshape(-1, 3)
    front = np.clip((P[:, 1] - 1.0) / 5.0, 0.0, 1.0)
    dy = np.zeros(len(P))
    for sx in (-1.0, 1.0):
        # eye socket bowl (deeper, upper lid overhang handled by socket cut below)
        dy -= 1.25 * _gauss(P, (sx * 4.8, 8.8, 19.1), (2.9, 2.8, 2.9))
        # brow bone overhanging upper eye
        dy += 0.75 * _gauss(P, (sx * 4.7, 8.6, 22.0), (3.2, 2.3, 1.15))
        # cheekbone / apple cheek beside grin
        dy += 0.70 * _gauss(P, (sx * 8.3, 7.9, 13.8), (2.5, 2.5, 2.5))
    # chin & jaw pad
    dy += 0.25 * _gauss(P, (0.0, 8.5, 2.4), (3.8, 2.2, 2.0))
    # lip rolls
    dy += 0.30 * _gauss(P, (0.0, 9.1, 13.1), (6.0, 2.0, 0.70))
    dy += 0.28 * _gauss(P, (0.0, 8.9, 3.9), (5.4, 2.0, 0.70))
    P[:, 1] += dy * front
    me.vertices.foreach_set("co", P.ravel())
    me.update()
    return ob


def sculpt_nose(ob: bpy.types.Object) -> bpy.types.Object:
    """Crisp anime nose sculpted on the denser mesh: bridge, tip, alae, sharp underside + nostrils."""
    me = ob.data
    P = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", P)
    P = P.reshape(-1, 3)
    mask = (np.abs(P[:, 0]) < 2.9) & (P[:, 2] > 13.4) & (P[:, 2] < 19.6) & (P[:, 1] > 5.5)
    # triangular profile: narrow bridge at Z=18.5, wider at alae Z=14.5
    z = P[:, 2]
    half_w = 1.05 + 1.15 * np.clip((18.2 - z) / 3.8, 0.0, 1.0)
    across = np.exp(-0.5 * (P[:, 0] / half_w) ** 4)
    along = np.exp(-0.5 * ((z - 15.4) / 2.3) ** 2)
    protrude = 2.35 * across * along
    # sharp underside cutback below Z=14.35
    under = np.clip((14.45 - z) / 0.55, 0.0, 1.0)
    protrude -= 2.0 * across * under * np.exp(-0.5 * ((z - 14.0) / 0.8) ** 2)
    P[mask, 1] += protrude[mask]
    me.vertices.foreach_set("co", P.ravel())
    me.update()
    # nostril pits via CSG so they stay crisp
    for sx in (-1.0, 1.0):
        pit = add_uvsphere("_nostril", (sx * 0.92, 10.15, 14.25), (0.48, 0.85, 0.38), None, 20, 14)
        ob = m_bool(ob, pit, "DIFFERENCE")
    return ob


def smile_edges(x):
    t = np.clip(np.abs(x) / 8.6, 0.0, 1.0)
    z_top = 12.65 + 1.45 * t * t
    z_bot = 4.35 + 9.65 * (t ** 2.05)
    return z_top, z_bot


def mouth_outline(n: int = 44, scale: float = 1.0):
    xm = 8.30 * scale
    xs = np.linspace(-xm, xm, n)
    zoff = (1 - scale) * 9.0
    top = [(x, float(smile_edges(x / scale)[0]) * scale + zoff) for x in xs]
    bot = [(x, float(smile_edges(x / scale)[1]) * scale + zoff) for x in xs]
    zc_r, r_r = 0.5 * (top[-1][1] + bot[-1][1]), 0.5 * (top[-1][1] - bot[-1][1])
    zc_l, r_l = 0.5 * (top[0][1] + bot[0][1]), 0.5 * (top[0][1] - bot[0][1])
    rcap = [(xm + r_r * math.sin(a), zc_r + r_r * math.cos(a)) for a in np.linspace(0, math.pi, 10)[1:-1]]
    lcap = [(-xm - r_l * math.sin(a), zc_l - r_l * math.cos(a)) for a in np.linspace(0, math.pi, 10)[1:-1]]
    return bot + rcap + list(reversed(top)) + lcap


def extrude_xz(name: str, poly_xz, y_front: float, y_back: float, color=None, arc_curve: float = 0.0):
    n = len(poly_xz)
    verts = [(x, yb - arc_curve * x * x, z) for yb in (y_front, y_back) for x, z in poly_xz]
    faces = [tuple(range(n)), tuple(reversed(range(n, 2 * n)))]
    for i in range(n):
        i2 = (i + 1) % n
        faces.append((i, n + i, n + i2, i2))
    ob = mesh_obj(name, verts, faces, color=color, smooth=False)
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data); bm.free()
    return ob


def build_ear(side: int):
    sx = float(side)
    pts_yz = [(1.7, 13.2), (-0.4, 13.8), (-2.2, 15.6), (-2.8, 18.4), (-2.3, 21.2), (-0.7, 22.4), (1.0, 21.6), (1.7, 19.5)]
    path = [(sx * 11.2, y - 0.8, z) for y, z in pts_yz]
    helix = sweep(f"ear_helix_{side}", path, widths=[1.2, 1.5, 1.8, 1.9, 1.7, 1.4, 1.0, 0.5],
                  thicknesses=1.2, color="SKIN", up_hint=(sx, 0, 0), profile="ellipse",
                  samples_per_seg=5, taper_power=0.0)
    base = add_uvsphere(f"ear_base_{side}", (sx * 10.9, -0.8, 17.8), (1.5, 2.5, 4.1), "SKIN", 28, 18)
    lobe = add_uvsphere(f"ear_lobe_{side}", (sx * 11.0, 0.9, 13.9), (1.4, 1.5, 1.7), "SKIN", 24, 16)
    pit = add_uvsphere(f"ear_pit_{side}", (sx * 12.1, -0.7, 18.1), (1.1, 1.6, 2.3), None, 24, 16)
    return m_union_list([base, helix, lobe], f"ear_{side}", "SKIN"), pit


def build_teeth_row(name: str, upper: bool = True) -> bpy.types.Object:
    xs = np.linspace(-7.9, 7.9, 48)
    nv = 8
    grid = []
    for x in xs:
        zt, zb = smile_edges(x)
        y_mid = 7.75 - 0.030 * x * x
        if upper:
            z0, z1 = zt - 2.25 * (1.0 - 0.30 * abs(x) / 8.6), zt + 0.20
        else:
            z0, z1 = zb - 0.50, zb + 1.85 * (1.0 - 0.40 * abs(x) / 8.6)
        row = []
        for j in range(nv):
            a = 2 * math.pi * j / nv
            y = y_mid + 1.30 * math.cos(a)
            z = 0.5 * (z0 + z1) + 0.5 * (z1 - z0) * math.sin(a)
            row.append((x, y, z))
        grid.append(row)
    V = np.array(grid).reshape(-1, 3)
    nu = len(xs)
    faces = []
    for i in range(nu - 1):
        for j in range(nv):
            j2 = (j + 1) % nv
            faces.append((i * nv + j, (i + 1) * nv + j, (i + 1) * nv + j2, i * nv + j2))
    faces.append(tuple(reversed(range(nv))))
    faces.append(tuple((nu - 1) * nv + j for j in range(nv)))
    ob = mesh_obj(name, V, faces, color="WHITE")
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data); bm.free()

    # Carve real inter-tooth grooves on the front face (readable at 0.4 mm nozzle)
    for gx in (-6.3, -4.5, -2.7, -0.9, 0.9, 2.7, 4.5, 6.3):
        zt, zb = smile_edges(gx)
        zc = (zt - 1.1) if upper else (zb + 0.75)
        gy = (7.75 - 0.030 * gx * gx) + 1.28
        slot = add_uvsphere("_tgroove", (gx, gy + 0.05, zc), (0.14, 0.36, 1.05 if upper else 0.7), None, 12, 8)
        ob = m_bool(ob, slot, "DIFFERENCE")
    return ob


def build_mouth_set():
    back = add_uvsphere("mouth_liner", (0.0, 3.0, 9.4), (9.4, 4.6, 5.6), "MOUTH", 44, 28)
    clip = extrude_xz("_mclip", mouth_outline(scale=1.03), 16.0, 1.8, arc_curve=0.026)
    liner = m_bool(back, clip, "INTERSECT")
    hollow = add_uvsphere("_mhollow", (0.0, 0.4, 9.4), (7.8, 3.8, 4.2), None, 28, 18)
    liner = m_bool(liner, hollow, "DIFFERENCE")

    tu = build_teeth_row("teeth_upper", True)
    tl = build_teeth_row("teeth_lower", False)

    # Tongue recessed behind lower teeth so both dental arches read
    tongue = add_uvsphere("tongue", (0.0, 4.9, 5.80), (4.3, 2.8, 1.65), "PINK", 40, 26)
    tclip = extrude_xz("_tclip", mouth_outline(scale=0.94), 15.0, 1.5, arc_curve=0.026)
    tongue = m_bool(tongue, tclip, "INTERSECT")
    P = np.array([v.co[:] for v in tongue.data.vertices])
    g = np.exp(-0.5 * (P[:, 0] / 0.42) ** 2) * np.clip((P[:, 2] - 5.9) / 0.8, 0, 1)
    P[:, 2] -= 0.32 * g
    tongue.data.vertices.foreach_set("co", P.ravel())
    tongue.data.update()
    return liner, tu, tl, tongue


def build_open_eye(side: int):
    sx = float(side)
    M = trs((sx * 4.8, 7.55, 19.15), (0.0, sx * -8.0, sx * -5.0))
    sclera = add_uvsphere(f"eye_white_{side}", (0, 0, 0), (2.65, 1.05, 2.52), "WHITE", 40, 26)
    transform_obj(sclera, M)

    def front_patch(ob, r_min, r_max, thick):
        me = ob.data
        bm = bmesh.new(); bm.from_mesh(me)
        dels = []
        for f in bm.faces:
            c = f.calc_center_median()
            r = math.hypot(c.x, c.z)
            if not (c.y > 0.35 and r_min < r < r_max):
                dels.append(f)
        bmesh.ops.delete(bm, geom=dels, context="FACES")
        bm.to_mesh(me); bm.free()
        sol = ob.modifiers.new("Solidify", "SOLIDIFY"); sol.thickness = thick; sol.offset = 0.0
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_apply(modifier=sol.name)
        transform_obj(ob, M)
        return ob

    iris = add_uvsphere(f"eye_iris_{side}", (0, 0, 0), (2.68, 1.08, 2.55), "RED", 40, 26)
    iris = front_patch(iris, 0.88, 1.85, 0.28)
    pupil = add_uvsphere(f"eye_pupil_{side}", (0, 0, 0), (2.68, 1.11, 2.55), "DARK", 28, 18)
    pupil = front_patch(pupil, 0.0, 0.95, 0.32)
    return sclera, iris, pupil


def build_laugh_eye(side: int) -> bpy.types.Object:
    sx = float(side)
    cx, cy, cz = sx * 4.8, 7.95, 19.1
    xs = np.linspace(-2.6, 2.6, 7) * sx
    pts = [(cx + x, cy + 0.25 - 0.02 * x * x, cz - 0.7 + 1.4 * (1.0 - (x / 2.7) ** 2)) for x in xs]
    return sweep(f"eye_laugh_{side}", pts, widths=[0.30, 0.65, 0.85, 0.90, 0.85, 0.65, 0.30],
                 thicknesses=[0.30, 0.50, 0.60, 0.62, 0.60, 0.50, 0.30], color="DARK",
                 up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=6, taper_power=0.0)


def brow_pts(side: int):
    sx = float(side)
    return [
        (sx * 2.1, 8.45, 22.2),
        (sx * 3.6, 8.35, 23.3),
        (sx * 5.4, 7.95, 23.9),
        (sx * 7.0, 7.35, 23.5),
        (sx * 7.6, 7.15, 22.6),
        (sx * 7.0, 7.35, 22.15),
        (sx * 6.35, 7.55, 22.55),
    ]


def build_brow(side: int, scale_w: float = 1.0) -> bpy.types.Object:
    return sweep(f"brow_{side}", brow_pts(side),
                 widths=[0.95, 1.05, 0.95, 0.78, 0.62, 0.45, 0.22] if scale_w == 1.0 else [w * scale_w for w in [0.95, 1.05, 0.95, 0.78, 0.62, 0.45, 0.22]],
                 thicknesses=0.78 * scale_w, color="WHITE", up_hint=(0, 1, 0),
                 profile="ellipse", samples_per_seg=6, taper_power=0.0)


SCAR_MAIN = [(-3.1, 8.10, 15.9), (-4.4, 8.15, 15.55), (-5.7, 7.85, 15.2)]
SCAR_ST1 = [(-3.65, 8.30, 16.35), (-4.0, 8.40, 15.15)]
SCAR_ST2 = [(-4.7, 8.15, 16.05), (-5.05, 8.25, 14.85)]


def build_eye_scar_parts(r: float = 0.26):
    a = sweep("eye_scar_main", SCAR_MAIN, widths=r, thicknesses=r * 0.8, color="SCAR",
              up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=3, taper_power=0.0)
    b = sweep("eye_scar_st1", SCAR_ST1, widths=r * 0.9, thicknesses=r * 0.75, color="SCAR",
              up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=2, taper_power=0.0)
    c = sweep("eye_scar_st2", SCAR_ST2, widths=r * 0.9, thicknesses=r * 0.75, color="SCAR",
              up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=2, taper_power=0.0)
    a = m_bool(a, b, "UNION")
    return [a, c]


def build_head(expression: str = "open", remesh: float = 0.22):
    skin = build_skull_cage()
    skin = sculpt_face(skin)
    ears, pits = [], []
    for side in (-1, 1):
        e, pit = build_ear(side)
        ears.append(e); pits.append(pit)
    skin = m_union_list([skin, *ears], "head_skin", "SKIN", voxel=remesh, smooth_iter=1)
    skin = sculpt_nose(skin)

    # Mouth cut
    cut = extrude_xz("_mouth_cut", mouth_outline(scale=1.0), 16.0, 3.2, arc_curve=0.026)
    skin = m_bool(skin, cut, "DIFFERENCE")

    for side, pit in zip((-1, 1), pits):
        skin = m_bool(skin, pit, "DIFFERENCE")
        # Socket shifted DOWN so the sculpted brow ridge overhangs the top of the eyeball (real upper eyelid!)
        M = trs((side * 4.8, 8.15, 18.80), (0.0, side * -8.0, side * -5.0))
        if expression == "open":
            sock = add_uvsphere(f"_esock_{side}", (0, 0, 0), (2.72, 1.15, 2.38), None, 36, 24)
        else:
            sock = add_uvsphere(f"_esock_{side}", (0, 0, 0), (2.9, 0.45, 1.9), None, 36, 24)
        transform_obj(sock, M)
        skin = m_bool(skin, sock, "DIFFERENCE")
        # brow groove (0.35 mm recess so brow sits into skin)
        bg = build_brow(side, scale_w=1.15)
        skin = m_bool(skin, bg, "DIFFERENCE")

    # Scar grooves cut into skin (readable even without paint)
    for g in build_eye_scar_parts(r=0.30):
        skin = m_bool(skin, g, "DIFFERENCE")

    # Neck D-socket from below (seats onto torso neck peg)
    from blib import add_cyl_d
    nsock = add_cyl_d("_neck_socket", (0.0, -1.2, -2.0), (0.0, 0.0, 1.0), radius=4.1, length=10.0, flat=0.68)
    skin = m_bool(skin, nsock, "DIFFERENCE")

    liner, tu, tl, tongue = build_mouth_set()
    brows = [build_brow(-1), build_brow(1)]
    scar = build_eye_scar_parts(r=0.24)
    if expression == "open":
        eyes = []
        for s in (-1, 1):
            eyes.extend(build_open_eye(s))
    else:
        eyes = [build_laugh_eye(-1), build_laugh_eye(1)]
    return {"skin": skin, "liner": liner, "teeth_u": tu, "teeth_l": tl, "tongue": tongue,
            "brows": brows, "scar": scar, "eyes": eyes}
