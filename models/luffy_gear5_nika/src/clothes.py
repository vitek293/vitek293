"""Sculpted clothing & accessories: open shirt, frayed shorts, purple sash, straw hat + cord."""
from __future__ import annotations

import math
import numpy as np
import bpy
import bmesh
from scipy.interpolate import CubicSpline

from blib import (
    mesh_obj, add_uvsphere, subsurf, solidify_apply, laplacian_smooth, voxel_remesh,
    sweep, catmull_rom, rm_frames, interp_param, trs, transform_obj,
    m_bool, m_union_list, to_manifold, from_manifold, dilate_man, clone_obj,
)
from body import JOINTS, HEAD_MAT


def _recalc(ob, outward_from=None):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if outward_from is not None:
        # for closed ring surfaces: ensure average radial normal points away from axis point
        bm.normal_update()
        acc = 0.0
        c0 = np.asarray(outward_from, float)
        for f in bm.faces:
            c = f.calc_center_median()
            v = np.array([c.x - c0[0], c.y - c0[1], 0.0])
            n = np.array([f.normal.x, f.normal.y, 0.0])
            acc += float(np.dot(v, n)) * f.calc_area()
        if acc < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.to_mesh(ob.data); bm.free()
    return ob


def clearance_of(ob, gap: float, name: str = "_clr") -> bpy.types.Object:
    return from_manifold(dilate_man(to_manifold(ob), gap), name)


def open_grid_obj(name: str, P: np.ndarray, color: str, thick: float, offset: float = 1.0,
                  subsurf_lvl: int = 1, closed_v: bool = False, outward_axis=None) -> bpy.types.Object:
    """P has shape (nu, nv, 3) on an open rectangular patch; solidify into a closed shell.
    If closed_v=True, the last column wraps onto the first (full tube/band)."""
    nu, nv, _ = P.shape
    V = P.reshape(-1, 3)
    F = []
    jlim = nv if closed_v else nv - 1
    for i in range(nu - 1):
        for j in range(jlim):
            j2 = (j + 1) % nv
            F.append((i * nv + j, i * nv + j2, (i + 1) * nv + j2, (i + 1) * nv + j))
    ob = mesh_obj(name, V, F, color=color, smooth=True)
    if subsurf_lvl:
        subsurf(ob, subsurf_lvl, True)
    _recalc(ob, outward_from=outward_axis)
    solidify_apply(ob, thick, offset=offset)
    return _recalc(ob)


def _grid_tube_solid(name: str, S: np.ndarray, cap_start, cap_end, color: str = "WHITE") -> bpy.types.Object:
    """S: (n, m, 3) closed-ring loft -> watertight solid with two pole caps."""
    n, m, _ = S.shape
    V = np.vstack([np.asarray(cap_start, float)[None, :], S.reshape(-1, 3), np.asarray(cap_end, float)[None, :]])
    F = []
    for j in range(m):
        F.append((0, 1 + (j + 1) % m, 1 + j))
    for i in range(n - 1):
        for j in range(m):
            j2 = (j + 1) % m
            F.append((1 + i * m + j, 1 + i * m + j2, 1 + (i + 1) * m + j2, 1 + (i + 1) * m + j))
    top = len(V) - 1
    rl = 1 + (n - 1) * m
    for j in range(m):
        F.append((rl + j, rl + (j + 1) % m, top))
    return _recalc(mesh_obj(name, V, F, color=color, smooth=True))


# ---------------------------------------------------------------------------
# Open white shirt
# ---------------------------------------------------------------------------
def build_shirt(torso, arm_r, arm_l):
    zk  = np.array([115.5, 121.0, 127.0, 133.0, 140.0, 146.5, 151.5, 155.5])
    wxk = np.array([16.8, 14.6, 13.4, 15.0, 16.8, 17.4, 15.2, 9.8])
    fyk = np.array([9.8, 9.4, 9.0, 9.8, 10.6, 10.2, 8.4, 6.0])
    byk = np.array([11.0, 10.0, 9.4, 10.2, 10.8, 10.4, 8.6, 6.2])
    cxk = np.array([0.0, 0.1, 0.3, 0.5, 0.8, 1.0, 1.2, 1.4])
    cyk = np.array([-4.2, -3.6, -3.2, -2.7, -2.3, -2.1, -2.1, -2.1])
    opk = np.array([0.80, 0.82, 0.84, 0.84, 0.82, 0.68, 0.54, 0.46])
    spl = [CubicSpline(zk, a) for a in (wxk, fyk, byk, cxk, cyk, opk)]

    nu, nv = 40, 64
    zs = np.linspace(115.5, 155.5, nu)
    us = np.linspace(0.0, 1.0, nv)
    P = np.zeros((nu, nv, 3))
    for i, z in enumerate(zs):
        wx, fy, by, cx, cy, op = [float(s(z)) for s in spl]
        fl = max(0.0, (129.0 - z) / 13.5)
        th = op + (2 * math.pi - 2 * op) * us
        s_, c_ = np.sin(th), np.cos(th)
        fold_amp = 0.30 + 0.75 * fl + 0.30 * np.clip((146.0 - abs(z - 139.0)) / 10.0, 0, 1)
        rad_f = fold_amp * (0.65 * np.sin(6 * th + 0.38 * (z - 120.0)) + 0.35 * np.sin(11 * th - 0.55 * (z - 120.0)))
        # taper folds to zero at placket edges so hems stay crisp
        edge_taper = np.sin(np.pi * np.minimum(us, 1.0 - us) / 0.08)
        edge_taper = np.clip(edge_taper, 0.0, 1.0)
        rad_f *= edge_taper
        x = cx + (wx + rad_f + 1.2 * fl * edge_taper) * s_
        y = cy + np.where(c_ >= 0, (fy + rad_f) * np.maximum(c_, 0.0) ** 0.88, (by + rad_f) * c_) \
            - 2.4 * fl * (1.0 - c_ ** 2) * edge_taper
        P[i, :, 0] = x
        P[i, :, 1] = y
        P[i, :, 2] = z
    body_shell = open_grid_obj("shirt_body", P, "WHITE", thick=1.45, offset=1.0, subsurf_lvl=1)

    # Placket rolled hems along both front edges (smooth Catmull-Rom from grid samples)
    hems = []
    for side, col in ((-1, -1), (1, 0)):
        pts = P[::4, col, :]
        hems.append(sweep(f"_placket_{side}", pts, widths=0.90, thicknesses=0.85, color="WHITE",
                          up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=4, taper_power=0.0))

    # Smooth standing neck band (back half only) + two crisp pointed lapels
    ang = np.linspace(0.55, 2 * math.pi - 0.55, 36)  # around back from +X side to -X side
    cp = np.array([(1.4 + 8.3 * math.sin(a), -2.1 + 6.8 * math.cos(a),
                    153.2 + 2.4 * max(0.0, -math.cos(a))) for a in ang])
    T, N, B = rm_frames(cp, up_hint=(0, 0, 1))
    Band = np.zeros((36, 7, 3))
    for i in range(36):
        outward = np.array([cp[i, 0] - 1.4, cp[i, 1] + 2.1, 0.0])
        outward /= np.linalg.norm(outward) + 1e-9
        w = 2.6 + 1.0 * math.sin(math.pi * i / 35.0)
        for j in range(7):
            v = j / 6.0
            Band[i, j] = cp[i] + np.array([0, 0, (v - 0.45) * 2 * w]) + outward * (0.9 * math.sin(math.pi * v) + 1.0 * v)
    collar_back = open_grid_obj("_collar_back", Band, "WHITE", thick=1.35, offset=0.0, subsurf_lvl=1)

    lapels = []
    for sx in (-1.0, 1.0):
        # pointed quadrilateral lapel from neck side down to collarbone tip
        root_top = np.array([1.4 + sx * 5.6, -0.2, 156.2])
        root_in  = np.array([1.4 + sx * 6.8, 3.8, 153.0])
        tip      = np.array([1.4 + sx * 11.8, 6.8, 149.2])
        root_out = np.array([1.4 + sx * 9.2, -2.8, 154.8])
        Lp = np.zeros((9, 7, 3))
        for a_i in range(9):
            u = a_i / 8.0
            top_e = root_top * (1 - u) + tip * u
            out_e = root_out * (1 - u) + tip * u
            for b_i in range(7):
                v = b_i / 6.0
                pt = out_e * (1 - v) + top_e * v
                # slight inward fold toward root_in near start
                pt = pt * (1.0 - 0.18 * (1 - u)) + root_in * (0.18 * (1 - u))
                pt += np.array([sx * 0.5, 0.5, 0.4]) * math.sin(math.pi * v) * math.sin(math.pi * u)
                Lp[a_i, b_i] = pt
        lapels.append(open_grid_obj(f"_lapel_{int(sx)}", Lp, "WHITE", thick=1.35, offset=0.0, subsurf_lvl=1))

    # Rolled short sleeves + thick rolled cuffs
    sleeves = []
    for side, arm in (("R", arm_r), ("L", arm_l)):
        sh = np.asarray(JOINTS[f"sh_{side}"]); el = np.asarray(JOINTS[f"elb_{side}"])
        uax = el - sh; uax /= np.linalg.norm(uax)
        path = np.linspace(sh - uax * 6.5, sh + uax * 12.0, 22)
        T, N, B = rm_frames(path, up_hint=(0, 1, 0.3))
        ph = np.linspace(0, 2 * math.pi, 32, endpoint=False)
        S = np.zeros((20, 32, 3))
        for i in range(20):
            t = i / 19.0
            r = 6.0 - 0.7 * t + (0.45 * np.sin(5 * ph + 4.0 * t) + 0.30 * np.sin(8 * ph - 3.0 * t)) * math.sin(math.pi * t)
            r += 0.6 * (t ** 3)
            S[i] = path[i][None, :] + r[:, None] * (np.cos(ph)[:, None] * N[i] + np.sin(ph)[:, None] * B[i])
        sl = open_grid_obj(f"shirt_sleeve_{side}", S, "WHITE", thick=1.35, offset=1.0, subsurf_lvl=1,
                           closed_v=True, outward_axis=tuple(sh))
        sl = m_bool(sl, clearance_of(arm, 0.85, f"_armclr_{side}"), "DIFFERENCE")

        cpath = np.linspace(sh + uax * 9.2, sh + uax * 12.8, 10)
        Tc, Nc, Bc = rm_frames(cpath, up_hint=(0, 1, 0.3))
        Cuff = np.zeros((10, 32, 3))
        for i in range(10):
            t = i / 9.0
            r = 6.5 + 0.9 * math.sin(math.pi * t) + 0.45 * np.sin(6 * ph + 2.0 * t)
            Cuff[i] = cpath[i][None, :] + r[:, None] * (np.cos(ph)[:, None] * Nc[i] + np.sin(ph)[:, None] * Bc[i])
        cf = open_grid_obj(f"shirt_cuff_{side}", Cuff, "WHITE", thick=1.5, offset=1.0, subsurf_lvl=1,
                           closed_v=True, outward_axis=tuple(sh))
        cf = m_bool(cf, clearance_of(arm, 0.85, f"_armclr2_{side}"), "DIFFERENCE")
        cf = m_bool(cf, clearance_of(sl, 0.15, "_slclr"), "DIFFERENCE")
        sleeves.extend([sl, cf])

    body_shell = m_bool(body_shell, clearance_of(torso, 0.95, "_torso_clr"), "DIFFERENCE")
    for arm, tag in ((arm_r, "R"), (arm_l, "L")):
        body_shell = m_bool(body_shell, clearance_of(arm, 0.95, f"_armB_{tag}"), "DIFFERENCE")

    # Union sleeves & cuffs with body into ONE crisp shirt shell (arms plug through sleeve openings)
    sleeves_u = m_union_list(sleeves, "_sleeves_u", "WHITE", voxel=0.0)
    shirt_main = m_union_list([body_shell, *hems, collar_back, *lapels, sleeves_u], "shirt_body", "WHITE", voxel=0.26, smooth_iter=1)
    shirt_main = m_bool(shirt_main, clearance_of(torso, 0.85, "_torso_clr2"), "DIFFERENCE")
    for arm, tag in ((arm_r, "R"), (arm_l, "L")):
        shirt_main = m_bool(shirt_main, clearance_of(arm, 0.85, f"_armF_{tag}"), "DIFFERENCE")

    # Gold buttons mounted on true outward normal of the -X placket
    from mathutils import Matrix
    buttons = []
    for k, bz in enumerate((137.5, 129.0, 121.0)):
        idx = int(np.argmin(np.abs(zs - bz)))
        p_edge = P[idx, -1]
        p_in = P[idx, -3]
        p_dn = P[max(0, idx - 1), -1]
        t1 = p_in - p_edge
        t2 = p_dn - p_edge
        n_out = np.cross(t2, t1); n_out /= np.linalg.norm(n_out) + 1e-9
        radial = np.array([p_edge[0] - 0.5, p_edge[1] + 3.0, 0.0])
        if np.dot(n_out, radial) < 0:
            n_out = -n_out
        center = (p_edge * 0.45 + p_in * 0.55) + n_out * 1.25
        # flattened disc aligned so its flat axis = n_out
        z = n_out
        x = np.cross(np.array([0.0, 0.0, 1.0]), z); x /= np.linalg.norm(x) + 1e-9
        y = np.cross(z, x)
        btn = add_uvsphere(f"button_{k}", (0, 0, 0), (1.30, 1.30, 0.62), "GOLD", 22, 14)
        M = np.eye(4); M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = x, y, z, center
        transform_obj(btn, M)
        buttons.append(btn)
        shirt_main = m_bool(shirt_main, clearance_of(btn, 0.14, f"_btn_seat_{k}"), "DIFFERENCE")

    return shirt_main, buttons


# ---------------------------------------------------------------------------
# Puffy frayed shorts (single solid shell, hollowed, frayed hems)
# ---------------------------------------------------------------------------
def build_shorts(leg_r, leg_l, torso):
    pieces = []
    nu, nv = 18, 64
    zs = np.linspace(98.5, 114.0, nu)
    ph = np.linspace(0, 2 * math.pi, nv, endpoint=False)
    Pel = np.zeros((nu, nv, 3))
    for i, z in enumerate(zs):
        t = (z - 98.5) / 15.5
        wx = 15.2 + 1.2 * math.sin(math.pi * t)
        ry = 10.6 + 0.9 * math.sin(math.pi * t)
        fold = 0.55 * np.sin(5 * ph + 3.5 * t) + 0.35 * np.sin(9 * ph - 2.0 * t)
        Pel[i, :, 0] = 0.2 + (wx + fold) * np.sin(ph)
        Pel[i, :, 1] = -3.4 + (ry + fold) * np.cos(ph)
        Pel[i, :, 2] = z
    pieces.append(_grid_tube_solid("_pelvis", Pel, (0.2, -3.4, 98.5), (0.2, -3.4, 114.0)))

    for side in ("R", "L"):
        hip = np.asarray(JOINTS[f"hip_{side}"]); kn = np.asarray(JOINTS[f"knee_{side}"])
        seg_len = np.linalg.norm(kn - hip)
        pts = [hip + (kn - hip) * t for t in (-0.08, 0.18, 0.42, 0.64, 0.79)]
        path = catmull_rom(pts, 6)
        n = len(path)
        T, N, B = rm_frames(path, up_hint=(1, 0, 0))
        m = 48
        ang = np.linspace(0, 2 * math.pi, m, endpoint=False)
        # shaggy cloud-frayed hem: alternating pointed teeth & scallops along final ring
        tooth = 1.0 - 2.0 * np.abs(((ang * 7.0 / (2 * math.pi) + (0.2 if side == "R" else 0.6)) % 1.0) - 0.5)
        # slanted hem: longer on outer hip (cos(ang)>0), pulled up on inner/front thigh; shaggy hanging teeth
        slant = 3.2 * np.cos(ang + (0.0 if side == "R" else math.pi)) - 2.6 * tooth - 0.7 * np.sin(5 * ang + 0.7)
        fray = slant
        S = np.zeros((n, m, 3))
        for i in range(n):
            t = i / (n - 1)
            # baggy puff: wide through thigh, extra billow just above hem
            base_r = 12.4 - 1.5 * t + 2.0 * max(0.0, (t - 0.70) / 0.30) ** 1.4
            folds = (1.35 * np.sin(5 * ang + 3.8 * t + (0 if side == "R" else 1.3))
                     + 0.70 * np.sin(9 * ang - 2.6 * t))
            r = base_r + folds * (0.25 + 0.75 * min(1.0, t / 0.45))
            hem_w = max(0.0, (t - 0.55) / 0.45) ** 1.3
            S[i] = path[i][None, :] + T[i][None, :] * (fray * hem_w)[:, None] \
                   + r[:, None] * (np.cos(ang)[:, None] * N[i] + np.sin(ang)[:, None] * B[i])
        # cap directly at the frayed final ring center (thigh clearance cut removes cap cleanly)
        end_c = S[-1].mean(axis=0)
        pieces.append(_grid_tube_solid(f"_short_leg_{side}", S, path[0], end_c))

    solid = m_union_list(pieces, "shorts", "WHITE", voxel=0.30, smooth_iter=1)
    # Deep V slits around each hem (batched into ONE boolean cutter)
    slits = []
    for side in ("R", "L"):
        hip = np.asarray(JOINTS[f"hip_{side}"]); kn = np.asarray(JOINTS[f"knee_{side}"])
        uax = (kn - hip) / np.linalg.norm(kn - hip)
        hem_c = hip + (kn - hip) * 0.78
        up = np.array([1.0, 0.0, 0.0]); u = np.cross(uax, up); u /= np.linalg.norm(u); v = np.cross(uax, u)
        for k in range(9):
            a = 2 * math.pi * k / 9.0 + (0.3 if side == "R" else 0.0)
            rdir = math.cos(a) * u + math.sin(a) * v
            base_p = hem_c + rdir * 15.0 - uax * 2.5
            tip_p = hem_c + rdir * 8.8 - uax * 0.4
            slit = sweep(f"_fray_slit_{side}_{k}", [tuple(base_p), tuple((base_p + tip_p) * 0.5), tuple(tip_p)],
                         widths=[0.95, 0.65, 0.15], thicknesses=[1.8, 1.2, 0.3], color=None,
                         up_hint=tuple(rdir), profile="lens", samples_per_seg=3, taper_power=0.0)
            slits.append(slit)
    slit_u = m_union_list(slits, "_slits", None, voxel=0.0)
    solid = m_bool(solid, slit_u, "DIFFERENCE")

    # Hollow interior: subtract inward-offset copy below waist top (wall ~1.9 mm)
    inner = from_manifold(dilate_man(to_manifold(solid), -1.95), "_shorts_inner")
    top_cut = add_uvsphere("_top_block", (0.2, -3.4, 118.5), (40.0, 40.0, 5.5), None, 32, 20)
    inner = m_bool(inner, top_cut, "DIFFERENCE")
    shorts = m_bool(solid, inner, "DIFFERENCE")
    for lg, tag in ((leg_r, "R"), (leg_l, "L")):
        shorts = m_bool(shorts, clearance_of(lg, 0.85, f"_legclr_{tag}"), "DIFFERENCE")
    shorts = m_bool(shorts, clearance_of(torso, 0.85, "_torsoclr_s"), "DIFFERENCE")
    return shorts


# ---------------------------------------------------------------------------
# Purple sash with diagonal wraps + bold knot on -X hip + wide flowing tails
# ---------------------------------------------------------------------------
def build_sash(shorts):
    nu, nv = 18, 64
    zs = np.linspace(103.6, 113.8, nu)
    ph = np.linspace(0, 2 * math.pi, nv, endpoint=False)
    S = np.zeros((nu, nv, 3))
    for i, z in enumerate(zs):
        t = i / (nu - 1)
        edge_w = 0.8 * np.sin(2 * ph + 0.6)
        z_eff = z + edge_w * (1.0 if i == nu - 1 else (-1.0 if i == 0 else 0.0))
        wx = 17.4 - 0.4 * math.cos(math.pi * t)
        ry = 11.9 - 0.3 * math.cos(math.pi * t)
        pleat = 0.80 * np.cos(3 * ph - 4.5 * t) + 0.35 * np.cos(6 * ph - 2.0 * t)
        S[i, :, 0] = 0.1 + (wx + pleat) * np.sin(ph)
        S[i, :, 1] = -3.3 + (ry + pleat * 0.8) * np.cos(ph)
        S[i, :, 2] = z_eff
    band = open_grid_obj("sash_band", S, "PURPLE", thick=1.6, offset=1.0, subsurf_lvl=1,
                         closed_v=True, outward_axis=(0.1, -3.3, 108.5))
    band = m_bool(band, clearance_of(shorts, 0.50, "_shorts_clr"), "DIFFERENCE")

    # Bold knot on -X hip (character's left hip, viewer's right)
    kc = (-17.2, 1.2, 109.0)
    knot_ball = add_uvsphere("_knot_core", kc, (3.8, 4.0, 4.2), "PURPLE", 28, 18)
    loop1 = sweep("_knot_l1", [(-15.8, 3.8, 111.2), (-20.2, 6.4, 114.5), (-23.8, 3.6, 111.5), (-17.6, 1.0, 109.0)],
                  widths=[2.8, 3.6, 3.1, 2.4], thicknesses=[1.7, 2.0, 1.7, 1.5], color="PURPLE",
                  up_hint=(0, 1, 0), profile="lens", samples_per_seg=5, taper_power=0.0)
    loop2 = sweep("_knot_l2", [(-16.2, -1.8, 106.2), (-20.2, -4.8, 103.6), (-23.2, -2.2, 107.0), (-17.4, 0.6, 108.6)],
                  widths=[2.7, 3.4, 2.9, 2.3], thicknesses=[1.7, 1.9, 1.6, 1.5], color="PURPLE",
                  up_hint=(0, 0, 1), profile="lens", samples_per_seg=5, taper_power=0.0)
    knot = m_union_list([knot_ball, loop1, loop2], "sash_knot", "PURPLE", voxel=0.22, smooth_iter=1)

    def ribbon(name, pts, w0, w1, twist_deg):
        p = catmull_rom(pts, 8)
        n = len(p)
        T, N, B = rm_frames(p, up_hint=(0, 0, 1))
        m = 11
        vs = np.linspace(-1.0, 1.0, m)
        R = np.zeros((n, m, 3))
        for i in range(n):
            t = i / (n - 1)
            tw = math.radians(twist_deg) * t + 0.35 * math.sin(3 * math.pi * t)
            wdir = math.cos(tw) * N[i] + math.sin(tw) * B[i]
            ndir = -math.sin(tw) * N[i] + math.cos(tw) * B[i]
            w = (w0 * (1 - t) + w1 * t) * (1.0 + 0.08 * math.sin(5 * math.pi * t))
            wave = 1.3 * np.sin(2.5 * math.pi * t + vs * 2.2)
            tip_cut = 3.2 * (1.0 - np.abs(vs)) * max(0.0, (t - 0.88) / 0.12) ** 1.5
            R[i] = p[i][None, :] + (vs * w)[:, None] * wdir[None, :] + (wave * (0.3 + 0.7 * t))[:, None] * ndir[None, :] \
                   - tip_cut[:, None] * T[i][None, :]
        return open_grid_obj(name, R, "PURPLE", thick=1.5, offset=0.0, subsurf_lvl=1)

    tail1 = ribbon("sash_tail_1",
                   [(-18.0, 0.2, 110.0), (-25.0, -10.5, 113.5), (-35.0, -21.5, 118.5), (-46.0, -29.0, 127.0), (-54.0, -32.0, 135.0)],
                   w0=4.0, w1=5.2, twist_deg=70)
    tail2 = ribbon("sash_tail_2",
                   [(-17.4, -0.2, 106.2), (-22.0, -12.5, 98.0), (-27.5, -22.5, 86.8), (-31.5, -29.0, 75.8)],
                   w0=3.8, w1=4.7, twist_deg=-55)
    return band, knot, tail1, tail2


# ---------------------------------------------------------------------------
# Straw hat on back + red band + white twisted cord & throat bow
# ---------------------------------------------------------------------------
HAT_MAT = trs((1.8, -19.5, 132.5), (74.0, 0.0, -6.0))


def build_hat(torso):
    nv = 72
    ph = np.linspace(0, 2 * math.pi, nv, endpoint=False)
    rs = np.linspace(0.8, 16.6, 16)
    Bv = []
    for zside in (1.0, -1.0):
        for r in rs:
            for a in ph:
                wav = 1.0 * (r / 16.6) ** 2 * np.sin(3 * a + 0.4)
                weave = 0.16 * math.sin(r * 3.0) * (r / 16.6)
                Bv.append((r * math.cos(a), r * math.sin(a), wav + zside * (0.85 + weave)))
    Bv = [(0.0, 0.0, 0.85)] + Bv + [(0.0, 0.0, -0.85)]
    nr = len(rs)
    Bf = []
    for j in range(nv):
        Bf.append((0, 1 + (j + 1) % nv, 1 + j))
        off_b = 1 + nr * nv
        Bf.append((len(Bv) - 1, off_b + j, off_b + (j + 1) % nv))
    for s_i in range(2):
        base = 1 + s_i * nr * nv
        for i in range(nr - 1):
            for j in range(nv):
                j2 = (j + 1) % nv
                q = (base + i * nv + j, base + i * nv + j2, base + (i + 1) * nv + j2, base + (i + 1) * nv + j)
                Bf.append(q if s_i == 0 else tuple(reversed(q)))
    top_l = 1 + (nr - 1) * nv
    bot_l = 1 + nr * nv + (nr - 1) * nv
    for j in range(nv):
        j2 = (j + 1) % nv
        Bf.append((top_l + j, top_l + j2, bot_l + j2, bot_l + j))
    brim = _recalc(mesh_obj("_hat_brim", Bv, Bf, color="STRAW", smooth=True))

    crown = add_uvsphere("_hat_crown", (0, 0, 2.4), (9.5, 9.5, 6.2), "STRAW", 40, 24)
    box = mesh_obj("_cbox", np.array([[-13,-13,6.8],[13,-13,6.8],[13,13,6.8],[-13,13,6.8],
                                      [-13,-13,18],[13,-13,18],[13,13,18],[-13,13,18]], float),
                   [(0,1,2,3),(4,7,6,5),(0,4,5,1),(1,5,6,2),(2,6,7,3),(3,7,4,0)])
    crown = m_bool(crown, box, "DIFFERENCE")
    straw = m_union_list([brim, crown], "hat_straw", "STRAW", voxel=0.25, smooth_iter=1)

    r_in, r_out = 9.0, 9.85
    z0, z1 = 1.35, 4.15
    Rv = []
    for z in (z0, z1):
        for r in (r_in, r_out):
            for a in ph:
                rr = r + 0.08 * math.sin(2 * a)
                Rv.append((rr * math.cos(a), rr * math.sin(a), z + 0.15 * math.sin(a)))
    Rf = []
    for j in range(nv):
        j2 = (j + 1) % nv
        Rf += [(nv + j, nv + j2, 3 * nv + j2, 3 * nv + j),
               (j, 2 * nv + j, 2 * nv + j2, j2),
               (j, j2, nv + j2, nv + j),
               (2 * nv + j, 3 * nv + j, 3 * nv + j2, 2 * nv + j2)]
    band = _recalc(mesh_obj("hat_band", Rv, Rf, color="RED", smooth=True))
    straw = m_bool(straw, clearance_of(band, 0.12, "_hb_clr"), "DIFFERENCE")

    straw = transform_obj(straw, HAT_MAT)
    band = transform_obj(band, HAT_MAT)
    straw = m_bool(straw, clearance_of(torso, 1.2, "_hat_tclr"), "DIFFERENCE")
    band = m_bool(band, clearance_of(torso, 1.2, "_hat_tclr2"), "DIFFERENCE")

    bow_c = HEAD_MAT[:3, 3] + HEAD_MAT[:3, :3] @ np.array([0.0, 3.6, -2.2])
    c1 = sweep("hat_cord_1",
               [tuple(HAT_MAT[:3, :3] @ np.array([8.8, 1.5, 2.2]) + HAT_MAT[:3, 3]),
                (9.5, -9.5, 144.5), (6.5, -1.0, 156.0), (3.6, 2.2, 158.2), tuple(bow_c)],
               widths=0.80, thicknesses=0.80, color="WHITE", up_hint=(0, 1, 0), profile="ellipse",
               samples_per_seg=6, taper_power=0.0, billow=0.22, billow_freq=28)
    c2 = sweep("hat_cord_2",
               [tuple(HAT_MAT[:3, :3] @ np.array([-8.8, 1.5, 2.2]) + HAT_MAT[:3, 3]),
                (-6.5, -9.5, 144.5), (-4.2, -0.5, 156.0), (-0.5, 2.6, 158.0), tuple(bow_c)],
               widths=0.80, thicknesses=0.80, color="WHITE", up_hint=(0, 1, 0), profile="ellipse",
               samples_per_seg=6, taper_power=0.0, billow=0.22, billow_freq=28)
    bx, by, bz = bow_c
    bl1 = sweep("_bow_l1", [(bx, by, bz), (bx + 2.4, by + 0.4, bz + 1.6), (bx + 3.0, by + 0.1, bz - 0.4), (bx, by, bz)],
                widths=0.75, thicknesses=0.65, color="WHITE", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.0)
    bl2 = sweep("_bow_l2", [(bx, by, bz), (bx - 2.4, by + 0.4, bz + 1.4), (bx - 3.0, by + 0.1, bz - 0.6), (bx, by, bz)],
                widths=0.75, thicknesses=0.65, color="WHITE", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.0)
    bt1 = sweep("_bow_t1", [(bx + 0.4, by, bz - 0.3), (bx + 1.4, by + 0.3, bz - 2.6), (bx + 2.0, by + 0.1, bz - 4.4)],
                widths=0.70, thicknesses=0.60, color="WHITE", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.2, min_tip=0.5)
    bt2 = sweep("_bow_t2", [(bx - 0.4, by, bz - 0.3), (bx - 1.0, by + 0.4, bz - 2.8), (bx - 0.6, by + 0.2, bz - 4.8)],
                widths=0.70, thicknesses=0.60, color="WHITE", up_hint=(0, 1, 0), profile="ellipse", samples_per_seg=5, taper_power=0.2, min_tip=0.5)
    bow = m_union_list([add_uvsphere("_bow_k", (bx, by + 0.2, bz), (1.1, 0.9, 1.0), "WHITE", 18, 12), bl1, bl2, bt1, bt2],
                       "hat_bow", "WHITE", voxel=0.18, smooth_iter=1)
    return straw, band, c1, c2, bow
