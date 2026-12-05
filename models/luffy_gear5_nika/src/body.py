"""Posed P.O.P-Maximum-style Gear 5 Luffy body (~250 mm with hagoromo arc).

World frame: Z=0 base bottom, +Y front (viewer), +X character's left.
"""
from __future__ import annotations

import math
import numpy as np
import bpy
import bmesh
from scipy.interpolate import CubicSpline

from blib import (
    mesh_obj, add_uvsphere, subsurf, voxel_remesh, laplacian_smooth,
    sweep, catmull_rom, rm_frames, interp_param, trs, transform_obj,
    m_bool, m_union_list, add_cyl_d,
)

# ---------------------------------------------------------------------------
# Skeleton (mm)
# ---------------------------------------------------------------------------
HEAD_LOC = (1.5, -2.0, 163.5)
HEAD_ROT = (-14.0, 2.0, -7.0)   # tilted back laughing, turned slightly to viewer-left
HEAD_MAT = trs(HEAD_LOC, HEAD_ROT)
NECK_AXIS = HEAD_MAT[:3, :3] @ np.array([0.0, 0.0, 1.0])
NECK_BASE = HEAD_MAT[:3, 3] + HEAD_MAT[:3, :3] @ np.array([0.0, -1.2, -2.0])

JOINTS = {
    "hip_R": (-7.0, -2.5, 104.0), "knee_R": (-17.5, 26.0, 114.0), "ankle_R": (-22.0, 12.0, 80.0),
    "hip_L": (7.2, -4.5, 103.0),  "knee_L": (14.5, 7.0, 68.0),    "ankle_L": (18.5, -2.5, 28.0),
    "sh_R": (-15.5, -2.0, 148.0), "elb_R": (-24.5, -13.0, 137.5), "wri_R": (-23.0, -6.0, 149.0),
    "sh_L": (16.0, -4.5, 149.0),  "elb_L": (22.5, 7.5, 142.5),    "wri_L": (25.5, 22.5, 147.5),
}


def gauss(p, c, r):
    d = (p - np.asarray(c, float)) / np.asarray(r, float)
    return np.exp(-0.5 * np.sum(d * d, axis=-1))


def displace_radial(ob: bpy.types.Object, fn) -> bpy.types.Object:
    me = ob.data
    me.calc_normals() if hasattr(me, "calc_normals") else None
    P = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", P); P = P.reshape(-1, 3)
    N = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("normal", N); N = N.reshape(-1, 3)
    P = P + N * fn(P, N)[:, None]
    me.vertices.foreach_set("co", P.ravel())
    me.update()
    return ob


# ---------------------------------------------------------------------------
# Torso + neck
# ---------------------------------------------------------------------------
def build_torso() -> bpy.types.Object:
    zk  = np.array([99.0, 103.0, 108.0, 113.0, 119.0, 125.0, 132.0, 139.0, 146.0, 151.0, 155.0, 158.0])
    wxk = np.array([10.5, 13.0, 12.2, 11.0, 11.2, 12.8, 14.4, 15.6, 16.4, 13.5, 8.2, 5.2])
    fyk = np.array([5.0, 7.6, 7.2, 7.0, 7.2, 7.9, 8.5, 8.9, 8.3, 6.8, 5.0, 4.4])
    byk = np.array([5.2, 8.0, 7.6, 7.2, 7.0, 7.5, 8.1, 8.5, 8.2, 6.8, 5.0, 4.4])
    cxk = np.array([0.0, 0.0, 0.1, 0.2, 0.4, 0.6, 0.8, 1.0, 1.1, 1.2, 1.4, 1.6])
    cyk = np.array([-3.8, -3.8, -3.6, -3.3, -3.0, -2.7, -2.4, -2.2, -2.1, -2.1, -2.1, -2.1])
    spl = [CubicSpline(zk, a) for a in (wxk, fyk, byk, cxk, cyk)]

    nz, nt = 56, 64
    verts = [[0.0, -3.8, 99.0]]
    faces = []
    for i in range(1, nz):
        u = i / nz
        z = 99.0 + (158.0 - 99.0) * u
        wx, fy, by, cx, cy = [float(s(z)) for s in spl]
        # soften top cap above 155 into neck
        cap_t = max(0.0, (z - 155.0) / 3.0)
        shrink = math.sqrt(max(0.05, 1.0 - cap_t * cap_t))
        bot_t = max(0.0, (103.0 - z) / 4.0)
        shrink *= math.sqrt(max(0.1, 1.0 - bot_t * bot_t * 0.8))
        for j in range(nt):
            th = 2 * math.pi * j / nt
            s, c = math.sin(th), math.cos(th)
            x = cx + wx * shrink * s
            y = cy + (fy * (max(c, 0.0) ** 0.85) if c >= 0 else by * c) * shrink
            verts.append([x, y, z])
    top_i = len(verts)
    verts.append([1.6, -2.1, 158.2])
    for j in range(nt):
        faces.append((0, 1 + (j + 1) % nt, 1 + j))
    for i in range(nz - 2):
        r0, r1 = 1 + i * nt, 1 + (i + 1) * nt
        for j in range(nt):
            j2 = (j + 1) % nt
            faces.append((r0 + j, r0 + j2, r1 + j2, r1 + j))
    rl = 1 + (nz - 2) * nt
    for j in range(nt):
        faces.append((rl + j, rl + (j + 1) % nt, top_i))
    ob = mesh_obj("torso", verts, faces, color="SKIN")
    subsurf(ob, 1, True)

    def sculpt(P, N):
        front = np.clip(N[:, 1], 0.0, 1.0)
        back = np.clip(-N[:, 1], 0.0, 1.0)
        d = np.zeros(len(P))
        # pectorals (rounded-square anime plates)
        for sx in (-1.0, 1.0):
            cx = 0.9 + sx * 6.0
            d += 2.35 * gauss(P, (cx, 6.5, 142.8), (5.6, 3.2, 4.1)) * front
            # inframammary crease
            d -= 0.85 * gauss(P, (cx, 6.8, 138.5), (5.2, 2.5, 0.65)) * front
            # abs: 3 pairs
            for az in (134.0, 128.6, 123.2):
                d += 1.25 * gauss(P, (0.6 + sx * 2.55, 5.6, az), (2.35, 2.5, 2.20)) * front
            # serratus fingers
            for sz in (131.5, 135.0):
                d += 0.45 * gauss(P, (0.8 + sx * 10.2, 2.5, sz), (2.2, 3.0, 1.3))
            # clavicle ridge
            d += 0.45 * gauss(P, (0.9 + sx * 7.0, 4.8, 149.6), (5.5, 2.5, 0.75)) * front
            # scapula on back
            d += 0.75 * gauss(P, (0.9 + sx * 6.5, -10.0, 141.5), (4.5, 3.0, 5.5)) * back
        # linea alba & sternum groove
        d -= 0.75 * gauss(P, (0.6, 6.0, 128.5), (0.55, 3.0, 9.5)) * front
        # navel dimple
        d -= 0.70 * gauss(P, (0.45, 4.5, 118.8), (0.85, 2.0, 1.0)) * front
        # spine groove on back
        d -= 0.65 * gauss(P, (0.8, -10.0, 132.0), (0.8, 3.0, 15.0)) * back
        return d

    ob = displace_radial(ob, sculpt)

    # Neck + SCM cords + D-peg into head socket (radius 4.1 -> peg 3.90 = 0.20 clearance)
    neck_pts = [(1.4, -2.1, 153.0), (1.6, -2.2, 158.0), tuple(NECK_BASE)]
    neck = sweep("_neck", neck_pts, widths=[5.0, 4.7, 4.3], thicknesses=[4.6, 4.4, 4.1],
                 color="SKIN", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=6, taper_power=0.0)
    peg_base = HEAD_MAT[:3, 3] + HEAD_MAT[:3, :3] @ np.array([0.0, -1.2, 0.6])
    peg = add_cyl_d("_neck_peg", tuple(peg_base), tuple(NECK_AXIS), radius=3.90, length=7.2, flat=0.68, color="SKIN")
    ob = m_union_list([ob, neck, peg], "torso", "SKIN", voxel=0.34, smooth_iter=2)

    # X-scar grooves on chest (two crossing jagged diagonals)
    scar_cut = m_union_list(build_chest_scar(r=1.02, color=None), "_scar_cutter", None, voxel=0.0)
    ob = m_bool(ob, scar_cut, "DIFFERENCE")
    return ob


def _chest_front_y(x: float, z: float) -> float:
    # approximate front surface y of chest for scar placement
    return 6.55 - 0.022 * (x - 0.9) ** 2 - 0.018 * (z - 141.0) ** 2


def _jagged_line(xz_pts, jag: float = 0.35, n: int = 4):
    out = []
    for i in range(len(xz_pts) - 1):
        (x0, z0), (x1, z1) = xz_pts[i], xz_pts[i + 1]
        dx, dz = x1 - x0, z1 - z0
        L = math.hypot(dx, dz)
        nx, nz = -dz / L, dx / L
        for k in range(n):
            t = k / n
            off = jag * (0.6 * math.sin((i * n + k) * 2.3) + 0.4 * math.cos((i * n + k) * 4.1))
            out.append((x0 + dx * t + nx * off, z0 + dz * t + nz * off))
    out.append(xz_pts[-1])
    return out


def build_chest_scar(r: float = 0.85, color: str = "SCAR") -> list[bpy.types.Object]:
    d1_xz = [(-7.4, 147.4), (-3.5, 144.2), (0.6, 140.6), (4.4, 136.8), (7.6, 133.0)]
    d2_xz = [(8.4, 147.2), (4.6, 144.0), (0.6, 140.6), (-3.2, 136.9), (-7.0, 133.2)]
    out = []
    for k, line in enumerate((d1_xz, d2_xz)):
        jl = _jagged_line(line)
        pts = [(x, _chest_front_y(x, z) + 0.55, z) for x, z in jl]
        ws = [r * (0.85 + 0.35 * abs(math.sin(i * 1.7 + k))) for i in range(len(pts))]
        out.append(sweep(f"chest_scar_{k}", pts, widths=ws, thicknesses=[w * 0.65 for w in ws],
                         color=color, up_hint=(0, 1, 0), profile="ellipse",
                         samples_per_seg=2, taper_power=0.12, min_tip=r * 0.65))
        # burn-stitch ticks across each diagonal
        for j, t in enumerate((0.16, 0.33, 0.52, 0.70, 0.86)):
            seg = min(int(t * (len(line) - 1)), len(line) - 2)
            lt = t * (len(line) - 1) - seg
            x = line[seg][0] * (1 - lt) + line[seg + 1][0] * lt
            z = line[seg][1] * (1 - lt) + line[seg + 1][1] * lt
            dx, dz = line[seg + 1][0] - line[seg][0], line[seg + 1][1] - line[seg][1]
            L = math.hypot(dx, dz)
            nx, nz = -dz / L * 1.35, dx / L * 1.35
            sp = [(x - nx, _chest_front_y(x - nx, z - nz) + 0.45, z - nz),
                  (x, _chest_front_y(x, z) + 0.70, z),
                  (x + nx, _chest_front_y(x + nx, z + nz) + 0.45, z + nz)]
            out.append(sweep(f"chest_st_{k}_{j}", sp, widths=r * 0.42, thicknesses=r * 0.35,
                             color=color, up_hint=(0, 1, 0), profile="ellipse",
                             samples_per_seg=4, taper_power=0.2, min_tip=r * 0.28))
    return out


# ---------------------------------------------------------------------------
# Limbs (arms & legs with muscle bellies)
# ---------------------------------------------------------------------------
def limb_loft(name: str, pts, rx, ry, up=(0, 1, 0), samples: int = 7, color="SKIN") -> bpy.types.Object:
    path = catmull_rom(pts, samples)
    n = len(path)
    T, N, B = rm_frames(path, up_hint=up)
    wx = interp_param(rx, n)
    wy = interp_param(ry, n)
    sides = 28
    th = np.linspace(0, 2 * math.pi, sides, endpoint=False)
    verts = []
    for i in range(n):
        verts.append(path[i][None, :] + wx[i] * np.cos(th)[:, None] * N[i][None, :] + wy[i] * np.sin(th)[:, None] * B[i][None, :])
    V = np.vstack(verts)
    # extend caps slightly hemispherically by adding pole vertices at both ends
    p0 = path[0] - T[0] * (0.65 * (wx[0] + wy[0]) * 0.5)
    p1 = path[-1] + T[-1] * (0.55 * (wx[-1] + wy[-1]) * 0.5)
    V = np.vstack([p0[None, :], V, p1[None, :]])
    faces = []
    for j in range(sides):
        faces.append((0, 1 + (j + 1) % sides, 1 + j))
    for i in range(n - 1):
        r0, r1 = 1 + i * sides, 1 + (i + 1) * sides
        for j in range(sides):
            j2 = (j + 1) % sides
            faces.append((r0 + j, r0 + j2, r1 + j2, r1 + j))
    last = 1 + (n - 1) * sides
    top = len(V) - 1
    for j in range(sides):
        faces.append((last + j, last + (j + 1) % sides, top))
    ob = mesh_obj(name, V, faces, color=color)
    subsurf(ob, 1, True)
    return ob


def build_arm(side: str) -> bpy.types.Object:
    sh, el, wr = JOINTS[f"sh_{side}"], JOINTS[f"elb_{side}"], JOINTS[f"wri_{side}"]
    sx = -1.0 if side == "R" else 1.0
    mid_u = 0.5 * (np.asarray(sh) + np.asarray(el))
    mid_f = 0.5 * (np.asarray(el) + np.asarray(wr))
    pts = [sh, tuple(mid_u), el, tuple(mid_f), wr]
    up = (0.0, 1.0, 0.35)
    ob = limb_loft(f"arm_{side}", pts,
                   rx=[5.4, 4.3, 3.6, 4.1, 2.75],
                   ry=[5.2, 4.4, 3.6, 3.8, 2.55], up=up)

    def sculpt(P, N):
        d = np.zeros(len(P))
        # deltoid cap stretched along upper-arm axis
        uax = np.asarray(el) - np.asarray(sh); uax /= np.linalg.norm(uax)
        rel = P - (np.asarray(sh) + np.array([sx * 1.2, 0.0, -0.8]))
        along = rel @ uax
        perp = rel - along[:, None] * uax[None, :]
        d += 0.90 * np.exp(-0.5 * ((along / 5.2) ** 2 + np.sum((perp / np.array([3.9, 3.9, 3.9])) ** 2, axis=1)))
        # biceps (front +Y) & triceps (back -Y)
        d += 0.85 * gauss(P, np.asarray(mid_u) + np.array([0, 1.8, 0.4]), (3.0, 3.2, 4.8))
        d += 0.65 * gauss(P, np.asarray(mid_u) + np.array([0, -1.8, -0.6]), (3.0, 3.0, 4.5))
        # forearm brachioradialis belly
        d += 0.70 * gauss(P, np.asarray(el) * 0.7 + np.asarray(wr) * 0.3, (3.4, 3.4, 4.2))
        # elbow bone (olecranon)
        d += 0.35 * gauss(P, np.asarray(el) + np.array([0, -2.5, 0]), (2.2, 2.2, 2.2))
        return d

    return displace_radial(ob, sculpt)


def build_leg(side: str) -> bpy.types.Object:
    hip, kn, an = JOINTS[f"hip_{side}"], JOINTS[f"knee_{side}"], JOINTS[f"ankle_{side}"]
    sx = -1.0 if side == "R" else 1.0
    mid_t = 0.5 * (np.asarray(hip) + np.asarray(kn))
    mid_s = 0.5 * (np.asarray(kn) + np.asarray(an))
    pts = [hip, tuple(mid_t), kn, tuple(mid_s), an]
    up = (sx, 0.0, 0.0)
    ob = limb_loft(f"leg_{side}", pts,
                   rx=[8.4, 7.0, 5.0, 5.3, 3.2],
                   ry=[8.4, 7.3, 5.1, 5.2, 3.1], up=up)
    # forward direction of shin for patella & calf
    fwd = np.array([0.0, 1.0, 0.25]) if side == "R" else np.array([0.0, 0.9, -0.25])
    fwd /= np.linalg.norm(fwd)

    def sculpt(P, N):
        d = np.zeros(len(P))
        # quadriceps front + vastus lateralis
        d += 1.05 * gauss(P, mid_t + fwd * 3.5, (5.2, 5.2, 8.5))
        d += 0.60 * gauss(P, mid_t + np.array([sx * 4.0, 0.5, 0]), (4.2, 5.0, 8.0))
        # patella (kneecap)
        d += 0.85 * gauss(P, np.asarray(kn) + fwd * 3.6, (2.8, 2.8, 3.2))
        # gastrocnemius calf (upper back of shin)
        calf_c = np.asarray(kn) * 0.62 + np.asarray(an) * 0.38 - fwd * 2.2
        d += 1.35 * gauss(P, calf_c, (4.2, 4.4, 7.8))
        # shin crest (front tibia slightly flatter)
        d -= 0.35 * gauss(P, mid_s + fwd * 4.2, (1.6, 2.5, 9.0))
        # malleoli (ankle bones)
        d += 0.55 * gauss(P, np.asarray(an) + np.array([sx * 2.6, 0, 0.5]), (1.6, 2.0, 1.8))
        d += 0.40 * gauss(P, np.asarray(an) - np.array([sx * 2.5, 0, 0.2]), (1.5, 2.0, 1.6))
        return d

    return displace_radial(ob, sculpt)


# ---------------------------------------------------------------------------
# Hands (local frame: wrist at 0, fingers along +Z, palm +Y, thumb +X)
# ---------------------------------------------------------------------------
def _finger_pts(base, spread_deg: float, length: float, curl_y: float, n_seg: int = 5):
    a = math.radians(spread_deg)
    d = np.array([math.sin(a), 0.0, math.cos(a)])
    b = np.asarray(base, float)
    pts = []
    for t in np.linspace(0, 1, n_seg):
        p = b + d * (length * t) + np.array([0.0, curl_y * (t ** 1.8), -1.2 * math.sin(math.pi * t) * 0.2])
        pts.append(tuple(p))
    return pts


def build_open_hand_local(name: str = "hand_open") -> bpy.types.Object:
    # palm loft from wrist (Z=-1) to knuckles (Z=9)
    palm = limb_loft(name, [(0, 0, -1.0), (0.2, 0.1, 3.5), (0.2, -0.2, 8.6)],
                     rx=[2.8, 4.5, 4.85], ry=[2.2, 1.85, 1.55], up=(0, 1, 0), samples=6)

    def palm_sculpt(P, N):
        front = np.clip(N[:, 1], 0.0, 1.0)
        d = np.zeros(len(P))
        d += 0.95 * gauss(P, (3.1, 1.4, 3.6), (2.2, 1.5, 3.0)) * front   # thenar pad
        d += 0.70 * gauss(P, (-2.9, 1.3, 3.8), (1.8, 1.4, 3.2)) * front  # hypothenar pad
        d -= 0.55 * gauss(P, (0.0, 1.6, 5.2), (2.4, 1.5, 2.6)) * front   # palm hollow
        for kx in (-3.5, -1.2, 1.15, 3.4):
            d += 0.45 * gauss(P, (kx, -1.3, 8.4), (1.2, 1.2, 1.3))       # dorsal knuckles
        return d
    palm = displace_radial(palm, palm_sculpt)

    specs = [
        # (base, spread, length, back_arch, r0)
        ((3.35, 0.0, 8.2), 18.0, 10.2, -1.4, 1.32),   # index
        ((1.15, -0.1, 8.8), 5.0, 11.2, -1.6, 1.38),   # middle
        ((-1.15, -0.1, 8.6), -8.0, 10.4, -1.5, 1.32), # ring
        ((-3.35, 0.0, 7.9), -21.0, 8.2, -1.2, 1.15),  # pinky
    ]
    fingers = [palm]
    nails = []
    for i, (b, sp, L, arch, r0) in enumerate(specs):
        pts = _finger_pts(b, sp, L, arch, 6)
        f = sweep(f"_f{i}", pts, widths=[r0, r0 * 0.96, r0 * 1.02, r0 * 0.90, r0 * 0.92, r0 * 0.78],
                  thicknesses=[r0, r0 * 0.94, r0, r0 * 0.88, r0 * 0.88, r0 * 0.75],
                  color="SKIN", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.0)
        fingers.append(f)
        tip = np.asarray(pts[-1]) + np.array([0, -0.55 * r0, -0.6])
        nail = add_uvsphere(f"_nail{i}", tuple(tip), (r0 * 0.62, 0.32, r0 * 0.95), "SKIN", 20, 12)
        nails.append(nail)
    # thumb from thenar sweeping outward-forward
    tpts = [(3.6, 0.6, 2.2), (5.6, 1.2, 4.4), (7.2, 1.8, 6.6), (8.0, 2.1, 8.3)]
    thumb = sweep("_thumb", tpts, widths=[1.85, 1.65, 1.50, 1.28], thicknesses=[1.75, 1.55, 1.42, 1.20],
                  color="SKIN", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.0)
    fingers.append(thumb)
    nails.append(add_uvsphere("_nailT", (8.0, 1.35, 8.3), (0.85, 0.32, 1.05), "SKIN", 20, 12))

    hand = m_union_list(fingers, name, "SKIN", voxel=0.24, smooth_iter=2)
    # crisp shallow fingernail plates on dorsal tips
    hand = m_union_list([hand, *nails], name, "SKIN", voxel=0.0)
    return hand


def build_fist_local(name: str = "hand_fist") -> bpy.types.Object:
    palm = limb_loft(name, [(0, 0, -1.0), (0.0, -0.3, 3.8), (0.1, -0.5, 8.0)],
                     rx=[2.9, 4.6, 4.9], ry=[2.3, 2.5, 2.1], up=(0, 1, 0), samples=6)
    parts = [palm]
    nails = []
    xs = [3.4, 1.15, -1.15, -3.35]
    for i, x in enumerate(xs):
        r0 = 1.35 if i < 3 else 1.18
        ztop = 10.8 - 0.35 * abs(i - 1.2)
        pts = [
            (x, -0.3, 7.4),
            (x * 1.03, 0.2, ztop),           # proximal knuckle (top)
            (x * 1.02, 2.1, ztop - 1.6),     # PIP joint (front)
            (x * 0.98, 2.55, ztop - 4.2),    # DIP curl into palm
            (x * 0.95, 1.8, ztop - 5.6),
        ]
        f = sweep(f"_ff{i}", pts, widths=[r0, r0 * 1.06, r0, r0 * 0.95, r0 * 0.85],
                  thicknesses=r0, color="SKIN", up_hint=(0, 1, 0), profile="ellipse",
                  samples_per_seg=5, taper_power=0.0)
        parts.append(f)
        # fingernail on the curled front segment facing palm (+Y)
        nails.append(add_uvsphere(f"_fn{i}", (x * 1.02, 2.95, ztop - 2.9), (r0 * 0.60, 0.30, r0 * 0.80), "SKIN", 18, 12))
    # thumb folded across index & middle fingers
    tpts = [(4.2, 0.6, 3.2), (3.4, 2.6, 5.2), (1.4, 3.35, 6.8), (-0.9, 3.35, 7.3)]
    parts.append(sweep("_fthumb", tpts, widths=[1.9, 1.7, 1.55, 1.3], thicknesses=[1.8, 1.6, 1.45, 1.2],
                       color="SKIN", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.0))
    fist = m_union_list(parts, name, "SKIN", voxel=0.24, smooth_iter=2)
    fist = m_union_list([fist, *nails], name, "SKIN", voxel=0.0)
    return fist


def orient_hand(ob: bpy.types.Object, wrist, forward, palm_normal) -> bpy.types.Object:
    z = np.asarray(forward, float); z /= np.linalg.norm(z)
    y = np.asarray(palm_normal, float)
    y = y - np.dot(y, z) * z; y /= np.linalg.norm(y)
    x = np.cross(y, z)
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = x, y, z, np.asarray(wrist, float)
    return transform_obj(ob, M)


# ---------------------------------------------------------------------------
# Feet & sandals (local: ankle (0,0,6), sole bottom Z=0, toes +Y, inner side -X)
# ---------------------------------------------------------------------------
def build_foot_sandal_local(side: str):
    mirror = -1.0 if side == "R" else 1.0  # big toe on inner side: R foot inner is +X, L foot inner is -X
    inn = 1.0 if side == "R" else -1.0
    # foot flesh: heel -> midfoot -> forefoot loft along Y
    path = [(0, -5.2, 3.2), (0, -1.5, 4.2), (0, 3.5, 3.6), (0, 7.6, 2.6)]
    p = catmull_rom(path, 6)
    n = len(p)
    T, N, B = rm_frames(p, up_hint=(1, 0, 0))
    wx = interp_param([3.3, 3.6, 4.5, 4.6], n)
    hz = interp_param([3.1, 4.0, 3.2, 2.2], n)
    th = np.linspace(0, 2 * math.pi, 24, endpoint=False)
    V = []
    for i in range(n):
        ring = p[i][None, :] + wx[i] * np.cos(th)[:, None] * N[i][None, :] + hz[i] * np.sin(th)[:, None] * B[i][None, :]
        ring[:, 2] = np.maximum(ring[:, 2], 1.25)  # flat contact with insole
        V.append(ring)
    V = np.vstack(V)
    F = [tuple(reversed(range(24))), tuple((n - 1) * 24 + j for j in range(24))]
    for i in range(n - 1):
        for j in range(24):
            j2 = (j + 1) % 24
            F.append((i * 24 + j, i * 24 + j2, (i + 1) * 24 + j2, (i + 1) * 24 + j))
    foot = mesh_obj(f"_foot_{side}", np.vstack(V), F, color="SKIN")
    bm = bmesh.new(); bm.from_mesh(foot.data); bmesh.ops.recalc_face_normals(bm, faces=foot.data.polygons and bm.faces)
    bm.to_mesh(foot.data); bm.free()
    subsurf(foot, 1, True)
    toes = [foot]
    toe_x = [inn * 2.9, inn * 0.95, -inn * 0.75, -inn * 2.25, -inn * 3.55]
    toe_r = [1.35, 1.05, 0.98, 0.88, 0.78]
    toe_len = [2.6, 2.8, 2.4, 2.0, 1.5]
    for i in range(5):
        y0 = 8.2 - 0.45 * i
        tp = [(toe_x[i], y0, 2.3), (toe_x[i] * 1.03, y0 + toe_len[i] * 0.6, 2.25), (toe_x[i] * 1.04, y0 + toe_len[i], 2.1)]
        toes.append(sweep(f"_toe{i}", tp, widths=toe_r[i], thicknesses=toe_r[i] * 0.9,
                          color="SKIN", up_hint=(0, 0, 1), profile="ellipse", samples_per_seg=4, taper_power=0.15, min_tip=toe_r[i]*0.85))
    ankle_c = sweep(f"_ankle_c", [(0, -1.2, 4.5), (0, -0.8, 7.5), (0, -0.4, 10.0)],
                    widths=[3.6, 3.2, 3.1], thicknesses=[3.8, 3.3, 3.1], color="SKIN",
                    up_hint=(1, 0, 0), profile="ellipse", samples_per_seg=4, taper_power=0.0)
    toes.append(ankle_c)
    foot = m_union_list(toes, f"foot_{side}", "SKIN", voxel=0.22, smooth_iter=1)

    # Sandal sole: footprint plate Z=0..1.35 with horizontal tread grooves on bottom
    ys = np.linspace(-6.2, 11.0, 28)
    left_e, right_e = [], []
    for y in ys:
        w = 3.7 + 1.3 * math.exp(-((y - 6.5) / 4.2) ** 2) - 0.9 * max(0.0, (-y - 4.5) / 2.0) - 0.9 * max(0.0, (y - 9.5) / 1.8)
        asym = 0.35 * inn * math.exp(-((y - 8.0) / 2.5) ** 2)
        left_e.append((w + asym, y))
        right_e.append((-w + asym, y))
    poly = left_e + list(reversed(right_e))
    from head import extrude_xz  # reuse polygon extruder by swapping axes below
    m = len(poly)
    V = [(x, y, z) for z in (0.0, 1.4) for x, y in poly]
    F = [tuple(reversed(range(m))), tuple(m + j for j in range(m))]
    for i in range(m):
        i2 = (i + 1) % m
        F.append((i, i2, m + i2, m + i))
    sole = mesh_obj(f"sandal_{side}", V, F, color="STRAW", smooth=False)
    bm = bmesh.new(); bm.from_mesh(sole.data); bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(sole.data); bm.free()
    bev = sole.modifiers.new("SoleBevel", "BEVEL"); bev.width = 0.35; bev.segments = 2
    bpy.context.view_layer.objects.active = sole
    bpy.ops.object.modifier_apply(modifier=bev.name)
    for gy in np.linspace(-4.5, 9.0, 8):
        groove = add_uvsphere("_tread", (0, gy, -0.15), (6.0, 0.32, 0.45), None, 16, 10)
        sole = m_bool(sole, groove, "DIFFERENCE")

    # V thong straps (BROWN) from between big & 2nd toe to sole sides over instep
    post = (inn * 1.95, 9.2, 1.2)
    s1 = sweep(f"strapA_{side}", [post, (inn * 1.0, 6.6, 4.9), (inn * 2.2, 3.8, 4.2), (4.3, 1.8, 1.1)],
               widths=0.85, thicknesses=0.65, color="BROWN", up_hint=(0, 0, 1), profile="ellipse",
               samples_per_seg=5, taper_power=0.0)
    s2 = sweep(f"strapB_{side}", [post, (inn * 0.2, 6.4, 4.9), (-inn * 1.8, 3.8, 4.1), (-4.3, 1.8, 1.1)],
               widths=0.85, thicknesses=0.65, color="BROWN", up_hint=(0, 0, 1), profile="ellipse",
               samples_per_seg=5, taper_power=0.0)
    # socket in foot for straps so colors don't intersect
    from blib import to_manifold, from_manifold, dilate_man
    for s in (s1, s2):
        cut = from_manifold(dilate_man(to_manifold(s), 0.20), s.name + "_clr", color="SKIN")
        foot = m_bool(foot, cut, "DIFFERENCE")
    return foot, sole, s1, s2


def _foot_mat(side: str) -> np.ndarray:
    rot = (-128.0, -6.0, -10.0) if side == "R" else (-10.0, 4.0, 10.0)
    M0 = trs((0.0, 0.0, 0.0), rot)
    anchor_local = M0[:3, :3] @ np.array([0.0, -0.6, 8.5])
    origin = np.asarray(JOINTS[f"ankle_{side}"]) - anchor_local
    return trs(tuple(origin), rot)


FOOT_R_MAT = _foot_mat("R")
FOOT_L_MAT = _foot_mat("L")


def build_body():
    torso = build_torso()
    arm_r, arm_l = build_arm("R"), build_arm("L")
    fist = orient_hand(build_fist_local(), JOINTS["wri_R"],
                       forward=np.asarray(JOINTS["wri_R"]) - np.asarray(JOINTS["elb_R"]),
                       palm_normal=(0.85, -0.35, -0.35))
    open_h = orient_hand(build_open_hand_local(), JOINTS["wri_L"],
                         forward=(0.34, 0.50, 0.80),
                         palm_normal=(-0.18, 0.89, -0.42))
    arm_r = m_union_list([arm_r, fist], "arm_R", "SKIN", voxel=0.26, smooth_iter=1)
    arm_l = m_union_list([arm_l, open_h], "arm_L", "SKIN", voxel=0.26, smooth_iter=1)

    leg_r, leg_l = build_leg("R"), build_leg("L")
    fr, sr, ar1, ar2 = [transform_obj(o, FOOT_R_MAT) for o in build_foot_sandal_local("R")]
    fl, sl, al1, al2 = [transform_obj(o, FOOT_L_MAT) for o in build_foot_sandal_local("L")]
    leg_r = m_union_list([leg_r, fr], "leg_R", "SKIN", voxel=0.26, smooth_iter=1)
    leg_l = m_union_list([leg_l, fl], "leg_L", "SKIN", voxel=0.26, smooth_iter=1)

    scars = build_chest_scar(r=0.88, color="SCAR")
    return {
        "torso": torso, "arm_R": arm_r, "arm_L": arm_l, "leg_R": leg_r, "leg_L": leg_l,
        "sandals": [sr, sl], "straps": [ar1, ar2, al1, al2], "scars": scars,
    }
