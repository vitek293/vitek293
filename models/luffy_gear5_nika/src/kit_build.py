"""NO-AMS multipart kit engineering for Gear 5 Nika v2 (pure numpy/trimesh/manifold3d).

Reads work/raw_meshes.pkl (dumped from work/sculpt.blend), builds keyed glue joints with
FIT_GAP clearance, verifies single-body watertightness + zero collisions + insertion paths,
simplifies with rollback, exports individual STLs + color plates (220x220x250) + manifest.
"""
from __future__ import annotations

import json
import math
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import trimesh
import manifold3d as m3d

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(REPO / "models" / "luffy_gear5_noams"))
from sdf_kit import (  # noqa: E402
    d_peg, frame_from_dir, to_trimesh, intersect_volume, simplify_manifold,
    KitPart, COLOR_RGB, orient_on_bed, pack_color_plates, export_manifold_stl, FIT_GAP,
)

COLOR_RGB = dict(COLOR_RGB)
COLOR_RGB.update({
    "STRAW": (224, 186, 112),
    "GOLD": (232, 182, 58),
    "MOUTH": (112, 26, 42),
    "SCAR": (214, 118, 106),
})
GAP = FIT_GAP  # 0.18 mm radial


def trim_mem():
    import gc
    import ctypes
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


PRE_SIMPLIFY = {
    "hair_wig": 130000, "shirt_body": 130000, "shorts": 130000, "head_skin": 80000,
    "hagoromo": 90000, "cloud_base": 65000, "leg_R": 60000, "leg_L": 60000,
    "torso": 60000, "heel_wisp": 45000, "sash_band": 28000, "arm_R": 35000, "arm_L": 40000,
    "hat_straw": 40000,
}


def load_raw(names) -> dict:
    with open(ROOT / "work" / "raw_meshes.pkl", "rb") as f:
        all_raw = pickle.load(f)
    out = {}
    for k in names:
        v, fa = all_raw[k]
        m = fix_winding(mk_man(v, fa))
        if k in PRE_SIMPLIFY:
            tol = 0.018 if k in ("hair_wig", "head_skin", "shirt_body", "shorts") else 0.028
            m = m.simplify(tol)
        out[k] = m
    del all_raw
    trim_mem()
    return out


def save_stage(name: str, P: dict, META: dict, joints: list):
    data = {}
    for code, man in P.items():
        me = man.to_mesh()
        data[code] = (np.ascontiguousarray(me.vert_properties[:, :3], dtype=np.float32),
                      np.ascontiguousarray(me.tri_verts, dtype=np.uint32))
    with open(ROOT / "work" / f"stage_{name}.pkl", "wb") as f:
        pickle.dump({"meshes": data, "meta": META, "joints": joints}, f, protocol=4)


def load_stage(names) -> tuple[dict, dict, list]:
    P, META, joints = {}, {}, []
    for nm in names:
        with open(ROOT / "work" / f"stage_{nm}.pkl", "rb") as f:
            d = pickle.load(f)
        for code, (v, fa) in d["meshes"].items():
            P[code] = mk_man(v, fa)
        META.update(d["meta"])
        joints.extend(d["joints"])
    trim_mem()
    return P, META, joints


def rss_mb() -> float:
    try:
        return int(open("/proc/self/status").read().split("VmRSS:")[1].split()[0]) / 1024.0
    except Exception:
        return 0.0


def log(*a):
    print(f"[{rss_mb():6.0f}MB]", *a, flush=True)


def mk_man(v, f) -> m3d.Manifold:
    return m3d.Manifold(m3d.Mesh(
        vert_properties=np.ascontiguousarray(v, dtype=np.float32),
        tri_verts=np.ascontiguousarray(f, dtype=np.uint32),
    ))


def fix_winding(man: m3d.Manifold) -> m3d.Manifold:
    if man.is_empty():
        return man
    me = man.to_mesh()
    tm = trimesh.Trimesh(vertices=np.asarray(me.vert_properties[:, :3], dtype=np.float64),
                         faces=np.asarray(me.tri_verts, dtype=np.int64), process=False)
    if tm.volume < 0:
        tm.invert()
        return mk_man(tm.vertices, tm.faces)
    return man


def clean(man: m3d.Manifold, min_vol: float = 0.04, keep_all: bool = False) -> m3d.Manifold:
    comps = [fix_winding(c) for c in man.decompose() if abs(c.volume()) >= min_vol]
    if not comps:
        raise RuntimeError("clean(): empty manifold")
    if not keep_all and len(comps) > 1:
        comps.sort(key=lambda c: -c.volume())
        if comps[1].volume() > 0.5:
            import inspect
            caller = inspect.stack()[1]
            log(f"  [clean L{caller.lineno}] dropping {len(comps)-1} island(s), next vol={comps[1].volume():.3f} kept={comps[0].volume():.1f}")
        comps = comps[:1]
    out = comps[0]
    for c in comps[1:]:
        out = out + c
    return out


_OCTA_CACHE: dict[float, m3d.Manifold] = {}


def _octa(r: float) -> m3d.Manifold:
    key = round(r, 4)
    if key not in _OCTA_CACHE:
        a = key * math.sqrt(3.0)  # face distance from origin = a / sqrt(3) = r
        pts = np.array([[a, 0, 0], [-a, 0, 0], [0, a, 0], [0, -a, 0], [0, 0, a], [0, 0, -a]], dtype=np.float64)
        _OCTA_CACHE[key] = m3d.Manifold.hull_points(pts)
    return _OCTA_CACHE[key]


def dilate(man: m3d.Manifold, gap: float, clip_box: m3d.Manifold | None = None) -> m3d.Manifold:
    """Fold-free Euclidean morphological dilation with guaranteed clearance >= gap.

    Uses Manifold.simplify(tol) (Hausdorff < tol) + Minkowski sum with octahedron of
    inradius (gap + tol). Optional clip_box localizes work to the target's neighborhood.
    """
    if abs(gap) < 1e-6:
        return man
    src = (man ^ clip_box) if clip_box is not None else man
    if src.is_empty():
        return src
    tol = 0.04
    for cand_tol in (0.04, 0.07, 0.12, 0.20):
        tol = cand_tol
        ms = src.simplify(tol)
        if ms.num_tri() <= 5500:
            break
    out = ms.minkowski_sum(_octa(gap + tol + 0.01))
    if out.status() != m3d.Error.NoError:
        raise RuntimeError(f"dilate({gap}) produced {out.status()}")
    return out


def union_all(ms: list[m3d.Manifold]) -> m3d.Manifold:
    ms = [m for m in ms if m is not None and not m.is_empty()]
    if not ms:
        return m3d.Manifold()
    # batch union to keep memory low
    while len(ms) > 1:
        nxt = []
        for i in range(0, len(ms), 6):
            chunk = ms[i:i + 6]
            acc = chunk[0]
            for c in chunk[1:]:
                acc = acc + c
            nxt.append(acc)
        ms = nxt
    return ms[0]


def cut(a: m3d.Manifold, b: m3d.Manifold, gap: float = GAP) -> m3d.Manifold:
    if b.is_empty() or a.is_empty():
        return a
    ba, bb = a.bounding_box(), b.bounding_box()
    pad = gap + 0.5
    if not all(ba[k] - pad < bb[k + 3] and bb[k] < ba[k + 3] + pad for k in range(3)):
        return a
    clip = bb_cube(a, pad=gap + 1.2)
    return a - dilate(b, gap, clip_box=clip)


def half_box(point, normal, size: float = 500.0) -> m3d.Manifold:
    r, u, d = frame_from_dir(normal)
    T = np.zeros((3, 4), dtype=np.float64)
    T[:, :3] = np.column_stack([r, u, d])
    T[:, 3] = np.asarray(point, dtype=np.float64)
    return m3d.Manifold.cube((size, size, size)).translate((-size / 2, -size / 2, 0.0)).transform(T)


def sphere(c, r: float, seg: int = 24) -> m3d.Manifold:
    return m3d.Manifold.sphere(r, seg).translate(tuple(c))


def cyl_between(p0, p1, r: float, seg: int = 24) -> m3d.Manifold:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    L = np.linalg.norm(d)
    T = np.zeros((3, 4), dtype=np.float64)
    T[:, :3] = np.column_stack(frame_from_dir(d))
    T[:, 3] = p0
    return m3d.Manifold.cylinder(L, r, r, seg).transform(T)


def _cyl(p0, d, r, L, seg=24):
    rr, uu, dd = frame_from_dir(d)
    T = np.zeros((3, 4)); T[:, :3] = np.column_stack([rr, uu, dd]); T[:, 3] = p0
    return m3d.Manifold.cylinder(L, r, r, seg).transform(T)


def bb_cube(man: m3d.Manifold, pad: float = 4.0) -> m3d.Manifold:
    b = man.bounding_box()
    return m3d.Manifold.cube((b[3] - b[0] + 2 * pad, b[4] - b[1] + 2 * pad, b[5] - b[2] + 2 * pad)).translate(
        (b[0] - pad, b[1] - pad, b[2] - pad))


def box_at(center, half: float) -> m3d.Manifold:
    return m3d.Manifold.cube((2 * half, 2 * half, 2 * half)).translate(tuple(np.asarray(center) - half))


def swept_convex(seg: m3d.Manifold, direction, dist: float) -> m3d.Manifold:
    """Exact gap-free linear swept volume of a convex segment (hull of start & end)."""
    if seg.is_empty():
        return seg
    d = unit(direction) * float(dist)
    h = seg.hull() if seg.genus() != 0 or len(seg.decompose()) > 1 else seg
    # always take convex hull of local segment so 2-endpoint hull equals exact sweep
    hc = seg.hull()
    return (hc + hc.translate(tuple(d))).hull()


def swept(man: m3d.Manifold, direction, dist: float, step: float = 2.5, bbox_man: m3d.Manifold | None = None) -> m3d.Manifold:
    """Union of copies of `man` translated from 0 to dist along direction (optionally clipped first)."""
    d = np.asarray(direction, float); d /= np.linalg.norm(d)
    base = (man ^ bbox_man) if bbox_man is not None else man
    if base.is_empty():
        return base
    ns = max(2, int(math.ceil(dist / step)) + 1)
    copies = [base.translate(tuple(d * s)) for s in np.linspace(0.0, dist, ns)]
    return union_all(copies)


# Skeleton constants matching body.py / head.py
HEAD_LOC = np.array([1.5, -2.0, 163.5])
HEAD_ROT = (-14.0, 2.0, -7.0)


def euler_mat(rot_deg):
    rx, ry, rz = [math.radians(a) for a in rot_deg]
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


HR = euler_mat(HEAD_ROT)
HEAD_AXIS = HR @ np.array([0.0, 0.0, 1.0])
HEAD_FWD = HR @ np.array([0.0, 1.0, 0.0])
NECK_PEG_BASE = HEAD_LOC + HR @ np.array([0.0, -1.2, 0.6])


def make_neck_peg():
    return d_peg(tuple(NECK_PEG_BASE - HEAD_AXIS * 5.0), tuple(HEAD_AXIS), radius=3.90, length=12.2, chamfer=0.45)

JOINTS = {
    "hip_R": np.array([-7.0, -2.5, 104.0]), "knee_R": np.array([-17.5, 26.0, 114.0]),
    "hip_L": np.array([7.2, -4.5, 103.0]),  "knee_L": np.array([14.5, 7.0, 68.0]),
    "sh_R": np.array([-15.5, -2.0, 148.0]), "elb_R": np.array([-24.5, -13.0, 137.5]),
    "sh_L": np.array([16.0, -4.5, 149.0]),  "elb_L": np.array([22.5, 7.5, 142.5]),
    "ankle_L": np.array([18.5, -2.5, 28.0]),
}


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def stage_head():
    R = load_raw(["head_skin", "mouth_liner", "tongue", "teeth_upper", "teeth_lower", "hair_wig",
                  "brow_-1", "brow_1", "eye_scar_main", "eye_scar_st2",
                  "eye_white_-1", "eye_iris_-1", "eye_pupil_-1", "eye_laugh_-1",
                  "eye_white_1", "eye_iris_1", "eye_pupil_1", "eye_laugh_1"])

    P: dict[str, m3d.Manifold] = {}       # final world-space parts by code
    META: dict[str, dict] = {}            # code -> {title_ru, color, rot, order, note}
    joints: list[dict] = []               # insertion path checks

    def register(code, man, title, color, rot=(0, 0, 0), order=0, note="", max_tris=None):
        man = clean(man)
        P[code] = man
        META[code] = dict(title_ru=title, color=color, rot=tuple(rot), order=order, note=note, max_tris=max_tris)

    # =========================================================================
    # 1. HEAD & FACE INSERTS
    # =========================================================================
    t = time.time()
    head = clean(R["head_skin"])
    liner = clean(R["mouth_liner"])
    tongue = clean(R["tongue"])
    tu = clean(R["teeth_upper"])
    tl = clean(R["teeth_lower"])
    wig = clean(R["hair_wig"])

    # Neck D-peg on torso side (verified below); head socket re-cut with clearance
    neck_peg = make_neck_peg()
    head = head - d_peg(tuple(NECK_PEG_BASE - HEAD_AXIS * 1.0), tuple(HEAD_AXIS), radius=3.90, length=8.8, clearance=GAP, chamfer=0.45)
    liner = cut(liner, neck_peg, 0.30)

    # Teeth: separate upper/lower corners, add rear alignment pins into liner/head
    tl = cut(tl, tu, 0.15)
    for tag, arch, zsign in (("U", tu, 1.0), ("L", tl, -1.0)):
        pins = []
        for sx in (-4.2, 4.2):
            p_local = np.array([sx, 6.6, 12.35 if zsign > 0 else 7.45])
            pw = HEAD_LOC + HR @ p_local
            pins.append(d_peg(tuple(pw), tuple(-HEAD_FWD), radius=0.70, length=2.2, chamfer=0.22))
        if zsign > 0:
            tu = clean(tu + union_all(pins))
            tu_pins = pins
        else:
            tl = clean(tl + union_all(pins))
            tl_pins = pins
    teeth_all = tu + tl
    head = cut(head, teeth_all, 0.15)
    liner = cut(liner, tu + tl, 0.15)
    for pin in (*tu_pins, *tl_pins):
        sk = d_peg((0, 0, 0), (0, 0, 1), 1, 1)  # placeholder replaced below
    # socket holes for teeth pins (into liner / head behind gums)
    for pin_list in (tu_pins, tl_pins):
        for pin in pin_list:
            liner = cut(liner, pin, 0.16)
            head = cut(head, pin, 0.16)
    tongue = cut(tongue, tu + tl, 0.15)
    tongue = cut(tongue, neck_peg, 0.25)
    liner = cut(liner, tongue, 0.15)
    head = cut(head, tongue, 0.15)
    head = cut(head, liner, 0.12)

    # Brows (WHITE) + scar (SCAR)
    brows = {}
    for s in ("-1", "1"):
        br = clean(R[f"brow_{s}"])
        head = cut(head, br, 0.12)
        wig = cut(wig, br, GAP)
        brows[s] = br
    scar_eye = clean(R["eye_scar_main"] + R["eye_scar_st2"] + sphere(HEAD_LOC + HR @ np.array([-4.9, 7.95, 15.35]), 0.34, 16))
    head = cut(head, scar_eye, 0.12)

    # Eyes: open Nika rings (white sclera + red iris + black pupil) & laughing ^ ^ swap (skin plug + black arc)
    eyes_open = {}
    laugh_parts = {}
    for s in ("-1", "1"):
        ew = clean(R[f"eye_white_{s}"])
        ei = clean(R[f"eye_iris_{s}"])
        ep = clean(R[f"eye_pupil_{s}"])
        sx = 1.0 if s == "1" else -1.0
        ER = HR @ euler_mat((0.0, sx * -8.0, sx * -5.0))
        ec = HEAD_LOC + HR @ np.array([sx * 4.8, 7.55, 19.15])
        e_fwd = ER @ np.array([0.0, 1.0, 0.0])
        ei = ei - _cyl(ec - e_fwd * 4.0, e_fwd, 1.04, 8.0, 28)
        ep = ep ^ _cyl(ec - e_fwd * 4.0, e_fwd, 1.00, 8.0, 28)
        # rear D-pin rooted from front interior of sclera ellipsoid (ry=1.05) backward
        pin_base = ec + e_fwd * 0.2
        epin = d_peg(tuple(pin_base), tuple(-e_fwd), radius=1.35, length=3.4, chamfer=0.30)
        ew = clean(ew + epin)
        ew = cut(ew, ei, 0.12)
        ew = cut(ew, ep, 0.12)
        ei = cut(ei, ep, 0.12)
        # Socket in head for BOTH variants = sclera ellipsoid + D-pin hole (+gap)
        sock_ell = ew + epin
        head = cut(head, sock_ell, 0.15)
        head = head - d_peg(tuple(pin_base), tuple(-e_fwd), radius=1.35, length=4.0, clearance=0.16, chamfer=0.30)
        eyes_open[s] = (ew, ei, ep)

        # Laughing variant: flush-faced skin plug + centered black ^ inlay
        plug_raw = clean(ew + epin)
        plug = plug_raw ^ half_box(ec + e_fwd * 0.45, -e_fwd)  # flatten front flush with eyelid rim
        # build crisp ^ arc in eye frame (ER) at the flattened face depth
        xs = np.linspace(-2.05, 2.05, 13)
        arc_pts = np.array([ec + ER @ np.array([x, 0.45, -1.30 + 1.35 * (1.0 - (x / 2.15) ** 2)]) for x in xs])
        # sweep circular-ellipse tube along arc_pts (half-height 0.42 mm, depth along e_fwd 1.6 mm)
        tang = np.gradient(arc_pts, axis=0)
        tang /= np.linalg.norm(tang, axis=1, keepdims=True)
        n_up = np.cross(e_fwd[None, :], tang)
        n_up /= np.linalg.norm(n_up, axis=1, keepdims=True)
        th = np.linspace(0, 2 * math.pi, 12, endpoint=False)
        verts_a = []
        for i in range(len(arc_pts)):
            w_end = 0.30 + 0.14 * math.sin(math.pi * i / (len(arc_pts) - 1))
            for a in th:
                verts_a.append(arc_pts[i] + (math.cos(a) * w_end) * n_up[i] + (math.sin(a) * 0.75) * e_fwd)
        na = len(arc_pts)
        faces_a = []
        for i in range(na - 1):
            for j in range(12):
                j2 = (j + 1) % 12
                faces_a.append((i * 12 + j, i * 12 + j2, (i + 1) * 12 + j2))
                faces_a.append((i * 12 + j, (i + 1) * 12 + j2, (i + 1) * 12 + j))
        V_list = list(np.asarray(verts_a))
        c0 = len(V_list); V_list.append(arc_pts[0])
        c1 = len(V_list); V_list.append(arc_pts[-1])
        for j in range(12):
            j2 = (j + 1) % 12
            faces_a.append((c0, j2, j))
            faces_a.append((c1, (na - 1) * 12 + j, (na - 1) * 12 + j2))
        tm_a = trimesh.Trimesh(vertices=np.asarray(V_list), faces=np.asarray(faces_a), process=False)
        tm_a.fix_normals()
        arc_full = mk_man(tm_a.vertices, tm_a.faces)
        arc_in = clean(arc_full ^ dilate(plug, 0.03))
        plug = cut(plug, arc_in, 0.12)
        laugh_parts[s] = (plug, arc_in)

    # Wig registration pins on skull (hidden inside wig cap)
    wig_pins = []
    for ploc, pdir in (((0.0, -3.5, 27.2), (0.0, -0.25, 1.0)), ((0.0, -10.2, 19.5), (0.0, -1.0, 0.35))):
        pw = HEAD_LOC + HR @ np.array(ploc)
        pd = unit(HR @ np.array(pdir))
        peg = d_peg(tuple(pw), tuple(pd), radius=1.7, length=3.6, chamfer=0.35)
        wig_pins.append(peg)
        head = clean(head + peg)
        wig = wig - d_peg(tuple(pw - pd * 0.4), tuple(pd), radius=1.7, length=4.4, clearance=GAP, chamfer=0.35)
    wig = cut(wig, head, GAP)
    wig = cut(wig, brows["-1"] + brows["1"], GAP)

    register("H01_head", head, "Голова (череп с пазами лица и шеи)", "SKIN", rot=(90, 0, 0), order=20, max_tris=90000)
    register("H02_wig", wig, "Парик — пламя и спиральные завитки Ники", "WHITE", rot=(25, 0, 0), order=23, max_tris=150000)
    register("H03_mouth", liner, "Задняя стенка ротовой полости", "MOUTH", rot=(90, 0, 0), order=15, max_tris=8000)
    register("H04_teeth_up", tu, "Верхний ряд зубов", "WHITE", rot=(90, 0, 0), order=16, max_tris=6000)
    register("H05_teeth_low", tl, "Нижний ряд зубов", "WHITE", rot=(90, 0, 0), order=17, max_tris=6000)
    register("H06_tongue", tongue, "Язык", "PINK", rot=(0, 0, 0), order=18, max_tris=4000)
    register("H07_brow_L", brows["-1"], "Спиральная бровь (левая)", "WHITE", rot=(90, 0, 0), order=19, max_tris=4000)
    register("H08_brow_R", brows["1"], "Спиральная бровь (правая)", "WHITE", rot=(90, 0, 0), order=19, max_tris=4000)
    register("H09_eye_scar", scar_eye, "Шрам под левым глазом (2 стежка)", "SCAR", rot=(90, 0, 0), order=19, max_tris=3000)
    for s, side_ru in (("-1", "L"), ("1", "R")):
        ew, ei, ep = eyes_open[s]
        register(f"H10_sclera_{side_ru}", ew, f"Белок открытого глаза ({side_ru})", "WHITE", rot=(90, 0, 0), order=21, max_tris=5000)
        register(f"H11_iris_{side_ru}", ei, f"Красное кольцо Ники ({side_ru})", "RED", rot=(90, 0, 0), order=22, max_tris=3000)
        register(f"H12_pupil_{side_ru}", ep, f"Зрачок ({side_ru})", "BLACK", rot=(90, 0, 0), order=22, max_tris=2000)
        lp, la = laugh_parts[s]
        register(f"H13_laughplug_{side_ru}", lp, f"Телесная заглушка смеющегося глаза ({side_ru})", "SKIN", rot=(90, 0, 0), order=21, max_tris=5000,
                 note="Вариант «^ ^» вместо H10+H11+H12 (вместе с H14)")
        register(f"H14_laugharc_{side_ru}", la, f"Чёрная дуга «^» смеющегося глаза ({side_ru})", "BLACK", rot=(90, 0, 0), order=22, max_tris=3000,
                 note="Вклеивается в H13")
    joints.append(dict(a="H01_head", b="B01_torso", axis=tuple(-HEAD_AXIS), dist=10.0, label="Голова на шейный D-штифт"))
    save_stage("head", P, META, joints)
    log(f"[head] {time.time()-t:.1f}s")

def stage_body():
    P, META, joints = {}, {}, []
    def register(code, man, title, color, rot=(0, 0, 0), order=0, note="", max_tris=None):
        man = clean(man)
        P[code] = man
        META[code] = dict(title_ru=title, color=color, rot=tuple(rot), order=order, note=note, max_tris=max_tris)
    t = time.time()
    scar_names = [k for k in ["chest_scar_0", "chest_scar_1"] + [f"chest_st_{a}_{b}" for a in (0, 1) for b in range(5)]]
    R = load_raw(["torso", "arm_R", "arm_L", "leg_R", "leg_L", "sandal_R", "sandal_L",
                  "strapA_R", "strapB_R", "strapA_L", "strapB_L", *scar_names])
    torso = clean(R["torso"])
    arm_r, arm_l = clean(R["arm_R"]), clean(R["arm_L"])
    leg_r, leg_l = clean(R["leg_R"]), clean(R["leg_L"])

    # Chest scar insert (union of ragged X + 10 stitches)
    scar_names = [k for k in R if k.startswith("chest_scar_") or k.startswith("chest_st_")]
    chest_scar = clean(union_all([R[k] for k in scar_names]))
    torso = cut(torso, chest_scar, 0.12)

    # Shoulder joints: conformed seat on torso + D-peg into arm along upper-arm axis
    arm_axes = {}
    for side, arm in (("R", arm_r), ("L", arm_l)):
        sh, el = JOINTS[f"sh_{side}"], JOINTS[f"elb_{side}"]
        uax = unit(el - sh)
        arm_axes[side] = uax
        torso = cut(torso, arm, GAP)
        peg_base = sh - uax * 6.5
        peg = d_peg(tuple(peg_base), tuple(uax), radius=3.4, length=13.8, chamfer=0.45)
        torso = clean(torso + peg)
        sock = d_peg(tuple(peg_base), tuple(uax), radius=3.4, length=14.5, clearance=GAP, chamfer=0.45)
        arm = clean(arm - sock)
        if side == "R":
            arm_r = arm
        else:
            arm_l = arm
        joints.append(dict(a=f"B0{3 if side=='R' else 4}_arm_{side}", b="B01_torso", axis=tuple(-uax), dist=26.0,
                           label=f"Рука {side} в плечо сквозь рукав"))

    # Hip joints on pelvis (before waist split so pegs live on pelvis)
    for side, leg in (("R", leg_r), ("L", leg_l)):
        hip, kn = JOINTS[f"hip_{side}"], JOINTS[f"knee_{side}"]
        tax = unit(kn - hip)
        torso = cut(torso, leg, GAP)
        peg_base = hip - tax * 6.5
        peg = d_peg(tuple(peg_base), tuple(tax), radius=4.4, length=14.5, chamfer=0.5)
        torso = clean(torso + peg)
        sock = d_peg(tuple(peg_base), tuple(tax), radius=4.4, length=15.2, clearance=GAP, chamfer=0.5)
        leg = clean(leg - sock)
        if side == "R":
            leg_r = leg
        else:
            leg_l = leg
        joints.append(dict(a=f"B0{5 if side=='R' else 6}_leg_{side}", b="B02_pelvis", axis=tuple(-tax), dist=14.0,
                           label=f"Бедро {side} в таз через штанину"))

    # Waist split at Z=108.5 (fully hidden under sash)
    z_waist = 108.5
    wb = half_box((0, 0, z_waist), (0, 0, 1))
    torso_up = clean(torso ^ wb)
    pelvis = clean(torso - wb)
    waist_peg = d_peg((0.2, -3.2, z_waist - 5.0), (0, 0, 1), radius=5.0, length=13.5, chamfer=0.5)
    waist_peg = cut(waist_peg, leg_r + leg_l, GAP + 0.05)
    pelvis = clean(pelvis + waist_peg)
    torso_up = torso_up - d_peg((0.2, -3.2, z_waist - 5.0), (0, 0, 1), radius=5.0, length=14.2, clearance=GAP, chamfer=0.5)
    # Neck D-peg belongs to upper torso
    torso_up = clean(torso_up + make_neck_peg())

    # Sandal straps (BROWN) -> cut feet, sandals, clouds
    straps = {}
    sandals = {}
    for side, leg in (("R", leg_r), ("L", leg_l)):
        st = clean(R[f"strapA_{side}"] + R[f"strapB_{side}"])
        sd = clean(R[f"sandal_{side}"])
        leg = cut(leg, st, 0.15)
        sd = cut(sd, st, 0.15)
        sd = cut(sd, leg, 0.15)
        straps[side] = st
        sandals[side] = sd
        if side == "R":
            leg_r = leg
        else:
            leg_l = leg

    register("B01_torso", torso_up, "Верх торса (пресс, грудные, шея со штифтом)", "SKIN", rot=(90, 0, 0), order=6, max_tris=80000)
    register("B02_pelvis", pelvis, "Таз с поясничным и бедренными D-штифтами", "SKIN", rot=(90, 0, 0), order=1, max_tris=30000)
    register("B03_arm_R", arm_r, "Правая рука с кулаком (фаланги и ногти)", "SKIN", rot=(0, 90, 0), order=9, max_tris=45000)
    register("B04_arm_L", arm_l, "Левая рука с раскрытой пятернёй", "SKIN", rot=(0, -90, 0), order=9, max_tris=50000)
    register("B05_leg_R", leg_r, "Правая нога (высоко поднятое колено)", "SKIN", rot=(95, 0, 20), order=3, max_tris=60000)
    register("B06_leg_L", leg_l, "Левая опорная нога со стопой", "SKIN", rot=(90, 0, 0), order=3, max_tris=60000)
    register("B07_chest_scar", chest_scar, "Рваный Х-шрам на груди со стежками", "SCAR", rot=(90, 0, 0), order=7, max_tris=10000)
    register("B08_sandal_R", sandals["R"], "Правая сандалия (протектор подошвы)", "STRAW", rot=(0, 0, 0), order=4, max_tris=6000)
    register("B09_sandal_L", sandals["L"], "Левая сандалия со штифтами в облако", "STRAW", rot=(0, 0, 0), order=2, max_tris=6000)
    register("B10_straps_R", straps["R"], "Правый V-ремешок сандалии", "BROWN", rot=(0, 0, 0), order=5, max_tris=4000)
    register("B11_straps_L", straps["L"], "Левый V-ремешок сандалии", "BROWN", rot=(0, 0, 0), order=5, max_tris=4000)
    joints.append(dict(a="B01_torso", b="B02_pelvis", axis=(0, 0, -1), dist=12.0, label="Верх торса на таз"))
    save_stage("body", P, META, joints)
    log(f"[body] {time.time()-t:.1f}s")

def stage_clothes():
    P_prev, META, joints = load_stage(["body"])
    torso_up = P_prev["B01_torso"]
    arm_r, arm_l = P_prev["B03_arm_R"], P_prev["B04_arm_L"]
    leg_r, leg_l = P_prev["B05_leg_R"], P_prev["B06_leg_L"]
    pelvis = P_prev["B02_pelvis"]
    arm_axes = {sd: unit(JOINTS[f"elb_{sd}"] - JOINTS[f"sh_{sd}"]) for sd in ("R", "L")}
    def register(code, man, title, color, rot=(0, 0, 0), order=0, note="", max_tris=None):
        man = clean(man)
        P_prev[code] = man
        META[code] = dict(title_ru=title, color=color, rot=tuple(rot), order=order, note=note, max_tris=max_tris)
    t = time.time()
    R = load_raw(["shirt_body", "shorts", "button_0", "button_1", "button_2",
                  "sash_band", "sash_knot", "sash_tail_1", "sash_tail_2"])
    shirt = clean(R["shirt_body"])
    shorts = clean(R["shorts"])

    # Swept arm channels through sleeves (100% guaranteed straight insertion)
    for side, arm in (("R", arm_r), ("L", arm_l)):
        uax = arm_axes[side]
        sh = JOINTS[f"sh_{side}"]
        # convex hull of deltoid+upper-arm near shoulder -> smooth guaranteed insertion bore
        upper = (arm.simplify(0.08) ^ box_at(sh + uax * 5.0, 9.5)).hull()
        sw = swept(upper, uax, 26.0, step=8.5)
        shirt = cut(shirt, sw, 0.40)
    shirt = cut(shirt, torso_up, 0.30)
    shirt = cut(shirt, shorts, 0.20)
    # Registration pads inside shirt back & sides (0.18 mm from torso -> exact seating)
    for px, pz in ((-10.5, 132.0), (11.5, 132.0), (1.0, 143.5)):
        p_front = np.array([px, -14.5, pz])
        p_back = np.array([px, -4.5 if pz < 140 else -8.0, pz])
        pad = cyl_between(p_front, p_back, 2.4, 18) - dilate(torso_up, GAP)
        shirt = clean(shirt + pad)

    # Buttons (GOLD)
    for k in range(3):
        btn = clean(R[f"button_{k}"])
        shirt = cut(shirt, btn, 0.14)
        register(f"C{k+8:02d}_button_{k+1}", btn, f"Золотая пуговица рубашки №{k+1}", "GOLD", rot=(0, 0, 0), order=12, max_tris=1500)

    # Shorts: bore top waist so pelvis drops in from above BEFORE legs are attached
    waist_bore = _cyl(np.array([0.2, -3.4, 109.5]), np.array([0, 0, 1]), 1.0, 12.0)
    # elliptical bore wx=15.0, ry=10.4
    ell = m3d.Manifold.cylinder(12.0, 1.0, 1.0, 48).scale((15.0, 10.4, 1.0)).translate((0.2, -3.4, 109.5))
    shorts = shorts - ell
    for sd, lg in (("R", leg_r), ("L", leg_l)):
        tax = unit(JOINTS[f"knee_{sd}"] - JOINTS[f"hip_{sd}"])
        thigh_c = (lg.simplify(0.10) ^ box_at(JOINTS[f"hip_{sd}"] + tax * 17.0, 15.0)).hull()
        shorts = cut(shorts, swept(thigh_c, tax, 18.0, step=9.0), 0.85)
    shorts = cut(shorts, leg_r + leg_l, 0.85)
    joints.append(dict(a="B03_arm_R", b="C01_shirt", axis=tuple(-arm_axes["R"]), dist=26.0, label="Рука R сквозь рукав рубашки"))
    joints.append(dict(a="B04_arm_L", b="C01_shirt", axis=tuple(-arm_axes["L"]), dist=26.0, label="Рука L сквозь рукав рубашки"))
    joints.append(dict(a="B05_leg_R", b="C02_shorts", axis=tuple(-unit(JOINTS["knee_R"] - JOINTS["hip_R"])), dist=18.0, label="Бедро R сквозь штанину шорт"))
    joints.append(dict(a="B06_leg_L", b="C02_shorts", axis=tuple(-unit(JOINTS["knee_L"] - JOINTS["hip_L"])), dist=18.0, label="Бедро L сквозь штанину шорт"))
    shorts = cut(shorts, pelvis, 0.30)
    shorts = cut(shorts, torso_up, 0.30)
    # side glue/registration pads on inner waist against pelvis (below drop-in rim, tapered entry)
    for sx in (-1.0, 1.0):
        pad = sphere((sx * 14.6, -3.3, 102.5), 2.6, 18) - dilate(pelvis + leg_r + leg_l, 0.30, clip_box=box_at((sx * 14.6, -3.3, 102.5), 6.0))
        # only keep inner half so pelvis slides past from above: chamfer top via cut above Z=106
        pad = pad - half_box((0, 0, 105.5), (0, 0, 1))
        shorts = clean(shorts + pad)

    # Sash: explicit closed elliptical band OUTSIDE shorts + diagonal wrap ridges (no Solidify)
    e_out = m3d.Manifold.cylinder(10.2, 1.0, 1.0, 96).scale((21.0, 14.7, 1.0)).translate((0.1, -3.3, 103.6))
    e_in = m3d.Manifold.cylinder(12.4, 1.0, 1.0, 96).scale((19.0, 12.8, 1.0)).translate((0.1, -3.3, 103.0))
    band_m = e_out - e_in
    env = m3d.Manifold.cylinder(9.6, 0.955, 1.0, 96).scale((21.0, 14.7, 1.0)).translate((0.1, -3.3, 103.9))
    env = env + m3d.Manifold.cylinder(0.6, 1.0, 0.955, 96).scale((21.0, 14.7, 1.0)).translate((0.1, -3.3, 103.6))
    env = env + m3d.Manifold.cylinder(0.6, 1.0, 0.955, 96).scale((21.0, 14.7, 1.0)).translate((0.1, -3.3, 113.2))
    band_m = band_m ^ env
    # diagonal wrap pleats across front & back
    pleats = []
    for k, zc in enumerate((105.8, 108.6, 111.4)):
        ro = m3d.Manifold.cylinder(2.0, 1.0, 1.0, 64).scale((21.2, 15.1, 1.0)).translate((0.1, -3.3, zc - 1.0))
        ri = m3d.Manifold.cylinder(3.0, 1.0, 1.0, 64).scale((20.4, 14.3, 1.0)).translate((0.1, -3.3, zc - 1.5))
        pleats.append((ro - ri) ^ half_box((0, -3.3 + 12.0 * (1 if k % 2 == 0 else -1), zc), (0, 1 if k % 2 == 0 else -1, 0.35)))
    band_m = clean(band_m + union_all(pleats))
    obstacles = shorts + leg_r + leg_l + torso_up + shirt
    band_m = cut(band_m, obstacles, GAP)
    # split into front (+Y of -3.3) and back (-Y of -3.3) at widest +-X points
    y_split = half_box((0, -3.3, 0), (0, 1, 0))
    sash_f = band_m ^ y_split
    sash_b = band_m - y_split
    knot = clean(R["sash_knot"])
    tail1, tail2 = clean(R["sash_tail_1"]), clean(R["sash_tail_2"])
    knot = cut(knot, obstacles, GAP)
    tail1, tail2 = cut(tail1, obstacles, GAP), cut(tail2, obstacles, GAP)
    knot = cut(knot, sash_f + sash_b, GAP)
    tail1 = cut(tail1, sash_f + sash_b, GAP)
    tail2 = cut(tail2, sash_f + sash_b, GAP)
    tail1 = cut(tail1, tail2, GAP)

    # Key front & back sash halves on +X side (Y axis)
    sash_f, sash_b = clean(sash_f), clean(sash_b)
    join_p = (19.6, -3.3, 108.6)
    boss_j = sphere(join_p, 2.5, 20)
    sash_f = clean(sash_f + (boss_j ^ half_box(join_p, (0, 1, 0))))
    sash_b = clean(sash_b + (boss_j - half_box(join_p, (0, 1, 0))))
    sash_f = cut(sash_f, obstacles, GAP)
    sash_b = cut(sash_b, obstacles, GAP)
    sash_b = clean(sash_b + d_peg((19.6, -3.9, 108.6), (0, 1, 0), radius=1.35, length=4.4, chamfer=0.3))
    sash_f = sash_f - d_peg((19.6, -3.9, 108.6), (0, 1, 0), radius=1.35, length=5.1, clearance=GAP, chamfer=0.3)
    sash_f = cut(sash_f, sash_b, GAP)
    sash_b = cut(sash_b, sash_f, GAP)

    # Knot keys onto -X seam of sash
    knot = clean(knot + d_peg((-17.8, 1.0, 108.9), (1, -0.1, 0), radius=1.9, length=7.2, chamfer=0.35))
    sash_f = sash_f - d_peg((-17.8, 1.0, 108.9), (1, -0.1, 0), radius=1.9, length=7.9, clearance=GAP, chamfer=0.35)
    sash_b = sash_b - d_peg((-17.8, 1.0, 108.9), (1, -0.1, 0), radius=1.9, length=7.9, clearance=GAP, chamfer=0.35)
    # Tails key into knot with two non-parallel D-pegs
    t1_dir = unit((-0.85, -0.52, 0.08))
    t2_dir = unit((-0.55, -0.70, -0.46))
    t1_base = np.array([-19.0, -1.2, 110.2])
    t2_base = np.array([-18.4, -1.2, 105.8])
    knot = cut(knot, tail1 + tail2, GAP)
    knot = clean(knot + sphere(t1_base, 2.4, 16) + sphere(t2_base, 2.4, 16))
    for tl_m, tb, td in ((tail1, t1_base, t1_dir), (tail2, t2_base, t2_dir)):
        seg = (tl_m + sphere(tb + td * 4.5, 2.1, 16)) ^ box_at(tb + td * 3.5, 5.5)
        if not seg.is_empty():
            knot = cut(knot, swept_convex(seg, td, 11.0), 0.22)
    tail1 = clean(tail1 + sphere(t1_base + t1_dir * 4.5, 2.1, 16) + d_peg(tuple(t1_base + t1_dir * 4.5), tuple(-t1_dir), radius=1.45, length=5.6, chamfer=0.3))
    knot = knot - d_peg(tuple(t1_base + t1_dir * 4.5), tuple(-t1_dir), radius=1.45, length=6.3, clearance=GAP, chamfer=0.3)
    tail2 = clean(tail2 + sphere(t2_base + t2_dir * 4.5, 2.1, 16) + d_peg(tuple(t2_base + t2_dir * 4.5), tuple(-t2_dir), radius=1.45, length=5.6, chamfer=0.3))
    knot = knot - d_peg(tuple(t2_base + t2_dir * 4.5), tuple(-t2_dir), radius=1.45, length=6.3, clearance=GAP, chamfer=0.3)
    tail1 = cut(tail1, knot, GAP)
    tail2 = cut(tail2, knot, GAP)
    sash_f = cut(sash_f, obstacles, 0.20)
    sash_b = cut(sash_b, obstacles, 0.20)
    knot = cut(knot, sash_f + sash_b + obstacles, GAP)
    tail1 = cut(tail1, sash_f + sash_b + obstacles, GAP)
    tail2 = cut(tail2, sash_f + sash_b + obstacles, GAP)
    joints.append(dict(a="C05_knot", b=["C03_sash_front", "C04_sash_back"], axis=(1, 0, 0), dist=10.0, label="Узел пояса на левое бедро"))
    joints.append(dict(a="C06_tail_1", b="C05_knot", axis=tuple(-t1_dir), dist=10.0, label="Верхняя лента в узел"))
    joints.append(dict(a="C07_tail_2", b="C05_knot", axis=tuple(-t2_dir), dist=10.0, label="Нижняя лента в узел"))
    joints.append(dict(a="C03_sash_front", b="C04_sash_back", axis=(0, -1, 0), dist=35.0, label="Перед пояса на спинку вдоль -Y"))

    register("C01_shirt", shirt, "Открытая белая рубашка с лацканами и рукавами", "WHITE", rot=(90, 0, 0), order=8, max_tris=140000)
    register("C02_shorts", shorts, "Пышные шорты с рваными зубчатыми краями", "WHITE", rot=(0, 0, 0), order=2, max_tris=140000)
    register("C03_sash_front", sash_f, "Передняя половина фиолетового пояса", "PURPLE", rot=(90, 0, 0), order=10, max_tris=40000)
    register("C04_sash_back", sash_b, "Задняя половина пояса с штифтом", "PURPLE", rot=(90, 0, 0), order=10, max_tris=25000)
    register("C05_knot", knot, "Узел пояса на левом бедре", "PURPLE", rot=(0, 90, 0), order=11, max_tris=25000)
    register("C06_tail_1", tail1, "Верхняя развевающаяся лента пояса", "PURPLE", rot=(90, 0, 0), order=11, max_tris=15000)
    register("C07_tail_2", tail2, "Нижняя лента пояса", "PURPLE", rot=(90, 0, 0), order=11, max_tris=15000)
    save_stage("clothes", P_prev, META, joints)
    log(f"[clothes] {time.time()-t:.1f}s")

def stage_clouds():
    P, META, joints = load_stage(["head", "clothes"])
    torso_up = P["B01_torso"]
    head = P["H01_head"]
    wig = P["H02_wig"]
    shirt = P["C01_shirt"]
    arm_r, arm_l = P["B03_arm_R"], P["B04_arm_L"]
    leg_r, leg_l = P["B05_leg_R"], P["B06_leg_L"]
    sandals = {"R": P["B08_sandal_R"], "L": P["B09_sandal_L"]}
    straps = {"R": P["B10_straps_R"], "L": P["B11_straps_L"]}
    def register(code, man, title, color, rot=(0, 0, 0), order=0, note="", max_tris=None):
        man = clean(man)
        P[code] = man
        META[code] = dict(title_ru=title, color=color, rot=tuple(rot), order=order, note=note, max_tris=max_tris)
    t = time.time()
    R = load_raw(["hat_straw", "hat_band", "hat_cord_1", "hat_cord_2", "hat_bow",
                  "hagoromo", "cloud_base", "heel_wisp"])
    hat = clean(R["hat_straw"])
    hband = clean(R["hat_band"])
    cord = clean(R["hat_cord_1"] + R["hat_cord_2"] + R["hat_bow"])
    hag = clean(R["hagoromo"])
    base = clean(R["cloud_base"])
    wisp = clean(R["heel_wisp"])

    # Hat cord & bow in grooves on neck/shirt; ends key into hat sides
    torso_up = cut(torso_up, cord, 0.16)
    shirt = cut(shirt, cord, 0.16)
    head = cut(head, cord, 0.16)
    hat = cut(hat, cord, 0.16)
    hband = cut(hband, cord, 0.16)
    # Hat mounting D-peg from shirt back into hat crown front (hidden)
    hdir = unit((0.0, -0.94, -0.34))
    hboss = sphere((1.6, -12.6, 136.5), 2.7, 20) - dilate(torso_up, 0.25)
    shirt = clean(shirt + hboss)
    shirt = clean(shirt + d_peg((1.6, -12.2, 136.6), tuple(hdir), radius=2.0, length=6.2, chamfer=0.35))
    hat = hat - d_peg((1.6, -12.2, 136.6), tuple(hdir), radius=2.0, length=6.9, clearance=GAP, chamfer=0.35)
    hat = cut(hat, shirt, 0.20)
    hband = cut(hband, shirt, 0.20)
    hband = cut(hband, hat, 0.14)
    hat = cut(hat, hband, 0.14)

    # Hagoromo: clear of shirt/torso/arms/head/hat/cord
    hag = cut(hag, shirt + torso_up + arm_r + arm_l + wig + head + hat + hband + cord, 0.22)
    # Swept relief along hagoromo mounting direction so collar top cannot block insertion
    p_cut0 = np.array([17.5, -13.8, 169.5])
    n_cut0 = unit((12.5, 0.5, 16.5))
    hag_low0 = hag - half_box(p_cut0, n_cut0)
    for bx in (-9.0, 0.5, 10.0):
        seg = hag_low0 ^ box_at((bx, -11.5, 157.0), 8.0)
        if not seg.is_empty():
            shirt = cut(shirt, swept_convex(seg, (0.0, -0.35, 0.94), 11.0), 0.28)
    # Two hidden white support brackets from shirt upper back into hagoromo lower span
    for bx in (-6.2, 7.8):
        b0 = np.array([bx, -9.8, 152.0])
        b1 = np.array([bx * 0.95, -13.0, 157.2])
        bracket = cyl_between(b0, b1, 2.3, 20) + sphere(b0, 2.5, 18)
        shirt = clean(shirt + bracket)
        shirt = cut(shirt, torso_up, 0.25)
        peg_dir = unit((0.0, -0.35, 0.94))
        shirt = clean(shirt + d_peg(tuple(b1 - peg_dir * 0.5), tuple(peg_dir), radius=1.6, length=4.6, chamfer=0.3))
        hag = hag - d_peg(tuple(b1 - peg_dir * 0.8), tuple(peg_dir), radius=1.6, length=5.3, clearance=GAP, chamfer=0.3)
    hag = cut(hag, shirt, 0.20)

    # Split hagoromo into lower (A) and high loop (B) with internal boss + D-peg
    p_cut = np.array([17.5, -13.8, 169.5])
    n_cut = unit((12.5, 0.5, 16.5))
    hag = clean(hag + sphere(p_cut, 4.6, 24))
    hag = cut(hag, shirt + arm_l + wig, 0.22)
    hb = half_box(p_cut, n_cut)
    hag_a = clean(hag - hb)
    hag_b = clean(hag ^ hb)
    hag_a = clean(hag_a + d_peg(tuple(p_cut - n_cut * 0.5), tuple(n_cut), radius=2.1, length=6.8, chamfer=0.4))
    hag_b = hag_b - d_peg(tuple(p_cut - n_cut * 0.8), tuple(n_cut), radius=2.1, length=7.5, clearance=GAP, chamfer=0.4)

    # Heel wisp: cut seat against right leg/sandal/straps, split at Z=16 into base with D-peg
    wisp = cut(wisp, leg_r + sandals["R"] + straps["R"], 0.20)
    wisp = cut(wisp, leg_l + sandals["L"] + straps["L"], 0.20)
    zw = 16.0
    wisp_low_box = half_box((0, 0, zw), (0, 0, 1))
    base = cut(base, wisp, 0.20)
    wisp_hi = cut(wisp, leg_r + leg_l + sandals["R"] + straps["R"], 0.20) ^ wisp_low_box
    wisp_boss = sphere((-12.0, -9.6, zw + 1.0), 5.5, 24) ^ wisp_low_box
    wisp = clean((wisp_hi + wisp_boss) ^ wisp_low_box)
    base = clean(base + (sphere((-12.0, -9.6, zw - 1.2), 5.5, 24) - wisp_low_box))
    base = base - (box_at((-12.0, -9.6, zw + 8.0), 8.0) ^ half_box((0, 0, zw + 0.20), (0, 0, 1)))
    base = cut(base, wisp, 0.20)
    base = base ^ half_box((0, 0, 0.0), (0, 0, 1))
    wisp_peg = d_peg((-12.0, -9.6, zw + 0.4), (0, 0, -1), radius=2.8, length=7.5, chamfer=0.45)
    wisp = clean(wisp + wisp_peg)
    base = base - d_peg((-12.0, -9.6, zw + 0.8), (0, 0, -1), radius=2.8, length=8.2, clearance=GAP, chamfer=0.45)

    # Supporting sandal -> base: 2 keyed pegs under sole + swept downward entry for whole figure
    sand_l = sandals["L"]
    sl_tm = to_trimesh(sand_l)
    sl_c = sl_tm.center_mass
    sl_z0 = sand_l.bounding_box()[2]
    peg_tops = []
    for dy in (-3.2, 3.8):
        px, py = float(sl_c[0]), float(sl_c[1] + dy)
        loc_slice = sand_l ^ box_at((px, py, sl_c[2]), 2.2)
        z_top = loc_slice.bounding_box()[5] if not loc_slice.is_empty() else (sl_z0 + 1.4)
        ptop = np.array([px, py, z_top - 0.45])
        peg_tops.append(ptop)
    for ptop in peg_tops:
        peg = d_peg(tuple(ptop), (0, 0, -1), radius=1.55, length=4.8, chamfer=0.35)
        sand_l = clean(sand_l + peg)
    # Vertical swept seat for sandal (without pegs) so tilted sole never undercuts cloud wall
    sand_shell = cut(sandals["L"], leg_l + straps["L"], 0.15)
    for dy_box in (-4.5, 4.5):
        seg = sand_shell ^ box_at((sl_c[0], sl_c[1] + dy_box, sl_c[2]), 6.5)
        if not seg.is_empty():
            base = cut(base, swept_convex(seg, (0, 0, 1), 15.0), 0.25)
    for ptop in peg_tops:
        base = base - d_peg(tuple(ptop + np.array([0, 0, 0.5])), (0, 0, -1), radius=1.55, length=5.8, clearance=GAP, chamfer=0.35)
    base = cut(base, sand_l + leg_l + straps["L"], 0.22)
    for ptop in peg_tops:
        base = base - d_peg(tuple(ptop + np.array([0, 0, 0.5])), (0, 0, -1), radius=1.55, length=5.8, clearance=GAP, chamfer=0.35)
    # Swept downward clearance for left foot & straps into base
    sw_foot = swept((leg_l + straps["L"]).simplify(0.10), (0, 0, 1), 18.0, step=3.0, bbox_man=bb_cube(base, 2.0))
    base = cut(base, sw_foot, 0.30)
    base = base ^ half_box((0, 0, 0.0), (0, 0, 1))  # guarantee flat Z=0 bottom
    sandals["L"] = sand_l

    # Re-cut parts touched by late-added pegs/cord/brackets
    P["B01_torso"] = clean(torso_up)
    P["H01_head"] = clean(head)
    P["C01_shirt"] = clean(shirt)
    P["B05_leg_R"] = clean(cut(leg_r, wisp, 0.20))
    P["B06_leg_L"] = clean(cut(leg_l, base + sand_l, 0.20))
    P["B08_sandal_R"] = clean(cut(sandals["R"], wisp + P["B05_leg_R"] + straps["R"], 0.18))
    P["B09_sandal_L"] = clean(sand_l)
    P["B10_straps_R"] = clean(cut(straps["R"], wisp, 0.18))
    P["B11_straps_L"] = clean(cut(straps["L"], base, 0.18))

    register("A01_hat_straw", hat, "Соломенная шляпа (плетёные поля и тулья)", "STRAW", rot=(-106, 0, 0), order=13, max_tris=50000)
    register("A02_hat_band", hband, "Красная лента шляпы (надевается сверху тульи)", "RED", rot=(-106, 0, 0), order=14, max_tris=4000)
    register("A03_hat_cord", cord, "Белый витой шнур шляпы с бантом у горла", "WHITE", rot=(90, 0, 0), order=12, max_tris=12000)
    register("W01_hagoromo_low", hag_a, "Хагоромо — нижняя дуга за плечами с завитком", "WHITE", rot=(90, 0, 0), order=24, max_tris=70000)
    register("W02_hagoromo_high", hag_b, "Хагоромо — верхняя петля над головой", "WHITE", rot=(90, 0, 0), order=25, max_tris=70000)
    register("W03_cloud_base", base, "Облачный пьедестал (плоское дно Z=0)", "WHITE", rot=(0, 0, 0), order=0, max_tris=70000)
    register("W04_heel_wisp", wisp, "Облачный вихрь-подпорка под правой пяткой", "WHITE", rot=(25, 0, 0), order=1, max_tris=50000)
    joints.append(dict(a="W02_hagoromo_high", b="W01_hagoromo_low", axis=tuple(-n_cut), dist=10.0, label="Верхняя петля хагоромо"))
    joints.append(dict(a="W04_heel_wisp", b="W03_cloud_base", axis=(0, 0, -1), dist=10.0, label="Облачный вихрь в пьедестал"))
    joints.append(dict(a="W01_hagoromo_low", b="C01_shirt", axis=(0, 0.35, -0.94), dist=10.0, label="Нижняя дуга хагоромо на кронштейны рубашки"))
    joints.append(dict(a="A01_hat_straw", b="C01_shirt", axis=(0, 0.94, 0.34), dist=10.0, label="Шляпа на штифт спинки рубашки"))
    joints.append(dict(a="B09_sandal_L", b="W03_cloud_base", axis=(0, 0, -1), dist=12.0, label="Опорная сандалия на штифты пьедестала"))
    joints.append(dict(a="B06_leg_L", b="W03_cloud_base", axis=(0, 0, -1), dist=18.0, label="Опорная стопа вниз в пьедестал"))
    save_stage("final", P, META, joints)
    log(f"[accessories+clouds] {time.time()-t:.1f}s")



def f32_manifold(man: m3d.Manifold) -> m3d.Manifold:
    """Snap through float32 + 0.05 um merge so binary STL stays manifold after slicer vertex welding."""
    me = man.to_mesh()
    v32 = np.array(me.vert_properties[:, :3], dtype=np.float32, order="C", copy=True)
    f32 = np.array(me.tri_verts, dtype=np.uint32, order="C", copy=True)
    m32 = m3d.Manifold(m3d.Mesh(v32, f32, tolerance=5e-5))
    if m32.status() == m3d.Error.NoError and not m32.is_empty():
        return m32
    return man


def export_stl_checked(man: m3d.Manifold, path: Path) -> tuple[int, float, bool, int]:
    man32 = f32_manifold(man)
    tm = to_trimesh(man32)
    tm.export(path, file_type="stl")
    chk = trimesh.load(path)  # welded float32 STL exactly as a slicer reads it
    return len(tm.faces), float(man32.volume()) / 1000.0, bool(chk.is_watertight), len(chk.split(only_watertight=False))


def audit_and_export(P: dict, META: dict, joints: list[dict]):
    t0 = time.time()
    log("\n=== FINAL COLLISION AUDIT (world space) ===")
    names = list(P)
    bbs = {n: P[n].bounding_box() for n in names}
    bad = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            # skip alternate laugh eyes vs open eye stack (they are mutually exclusive options)
            if ("laugh" in a and any(k in b for k in ("sclera", "iris", "pupil"))) or \
               ("laugh" in b and any(k in a for k in ("sclera", "iris", "pupil"))):
                continue
            ba, bb = bbs[a], bbs[b]
            if not all(ba[k] < bb[k + 3] and bb[k] < ba[k + 3] for k in range(3)):
                continue
            v = intersect_volume(P[a], P[b])
            if v > 0.02:
                bad.append((a, b, v))
                log(f"  COLLISION {a} x {b}: {v:.3f} mm^3")
    log(f"Colliding pairs (>0.02 mm^3): {len(bad)}")

    log("\n=== INSERTION PATH SWEEP CHECK ===")
    path_results = []
    for j in joints:
        b_codes = j["b"] if isinstance(j["b"], list) else [j["b"]]
        if j["a"] not in P or any(bc not in P for bc in b_codes):
            continue
        back_off = unit(-np.asarray(j["axis"], dtype=float))
        pa_c = P[j["a"]].simplify(0.08)
        pb = union_all([P[bc] for bc in b_codes])
        v = 0.0
        for s_dist in np.linspace(1.0, j["dist"], max(3, int(j["dist"] / 2.0))):
            moved = pa_c.translate(tuple(back_off * float(s_dist)))
            bb1, bb2 = moved.bounding_box(), pb.bounding_box()
            if all(bb1[k] < bb2[k + 3] and bb2[k] < bb1[k + 3] for k in range(3)):
                v = max(v, intersect_volume(moved, pb))
        ok = v < 0.05
        path_results.append({"joint": j["label"], "ok": ok, "blocked_mm3": round(v, 4)})
        log(f"  {'OK ' if ok else 'BLOCKED'} {j['label']}: {v:.3f} mm^3")

    log("\n=== SIMPLIFY + EXPORT ===")
    out_parts = ROOT / "parts"
    out_plates = ROOT / "plates"
    out_parts.mkdir(exist_ok=True)
    out_plates.mkdir(exist_ok=True)
    for f in out_parts.glob("*.stl"):
        f.unlink()
    for f in out_plates.glob("*.stl"):
        f.unlink()

    kit_parts: list[KitPart] = []
    manifest_parts = []
    world_dump = {}
    total_tris = 0
    for code in sorted(P, key=lambda c: (META[c]["order"], c)):
        man = P[code]
        before = man.num_tri()
        man = clean(man)
        man_s = man.simplify(0.020) if man.num_tri() > 2000 else man.simplify(0.006)
        man_s = clean(man_s)
        tm = to_trimesh(man_s)
        comps = len(man_s.decompose())
        stl_comps = len(tm.split(only_watertight=False))
        b = man_s.bounding_box()
        dims = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
        color = META[code]["color"]
        rot = META[code]["rot"]
        pm = f32_manifold(orient_on_bed(man_s, rot=rot))
        pb = pm.bounding_box()
        pdims = [round(pb[3] - pb[0], 2), round(pb[4] - pb[1], 2), round(pb[5] - pb[2], 2)]
        kp = KitPart(code=code, title_ru=META[code]["title_ru"], color=color, man=man_s,
                     print_man=pm, rgb=COLOR_RGB[color])
        kit_parts.append(kp)
        tris, vol_cm3, stl_wt, stl_wc = export_stl_checked(pm, out_parts / kp.filename)
        total_tris += tris
        world_dump[code] = (np.asarray(man_s.to_mesh().vert_properties[:, :3], dtype=np.float32),
                            np.asarray(man_s.to_mesh().tri_verts, dtype=np.uint32), COLOR_RGB[color])
        manifest_parts.append({
            "code": code, "file": f"parts/{kp.filename}", "title_ru": META[code]["title_ru"],
            "color": color, "order": META[code]["order"], "note": META[code]["note"],
            "watertight": bool(tm.is_watertight), "winding_consistent": bool(tm.is_winding_consistent),
            "components": comps, "stl_components": stl_comps, "stl_welded_watertight": stl_wt,
            "stl_welded_components": stl_wc, "triangles": tris, "volume_cm3": round(vol_cm3, 3),
            "mass_pla_g": round(vol_cm3 * 1.24, 2),
            "bbox_world_mm": [round(x, 2) for x in dims],
            "bbox_print_mm": pdims, "fits_220x220x250": bool(pdims[0] <= 220 and pdims[1] <= 220 and pdims[2] <= 250),
        })
        log(f"  {code:20s} {color:6s} tris {before:7d}->{tris:7d} comps={comps}/{stl_comps} wt={tm.is_watertight} stl_wt={stl_wt}/{stl_wc} print={pdims}")

    GROUPS = {
        "WHITE": [
            lambda c: c.startswith(("W01_", "W02_", "W03_", "W04_")),
            lambda c: c.startswith(("H02_", "C01_", "C02_")),
            lambda c: True,
        ],
        "SKIN": [
            lambda c: c.startswith(("B01_", "B02_", "B03_", "B04_")),
            lambda c: True,
        ],
    }
    plates = []
    by_col = {}
    for kp in kit_parts:
        by_col.setdefault(kp.color, []).append(kp)
    for col in sorted(by_col):
        plist = by_col[col]
        if col in GROUPS:
            remaining = list(plist)
            batches = []
            for pred in GROUPS[col]:
                batch = [k for k in remaining if pred(k.code)]
                remaining = [k for k in remaining if not pred(k.code)]
                if batch:
                    batches.append(batch)
            sub_plates = []
            for batch in batches:
                sub_plates.extend(pack_color_plates(batch, bed=(220.0, 220.0), margin=8.0, gap=5.0))
            for new_idx, (_, _, merged, codes) in enumerate(sub_plates, start=1):
                plates.append((col, new_idx, merged, codes))
        else:
            plates.extend(pack_color_plates(plist, bed=(220.0, 220.0), margin=8.0, gap=5.0))
    plates_meta = []
    for color, idx, merged, codes in plates:
        fname = f"PLATE_{color}_{idx}.stl"
        tris, vol, pl_wt, pl_wc = export_stl_checked(merged, out_plates / fname)
        mb = merged.bounding_box()
        plates_meta.append({
            "file": f"plates/{fname}", "color": color, "index": idx, "parts": codes,
            "triangles": tris, "volume_cm3": round(vol, 2), "stl_welded_watertight": pl_wt, "stl_welded_components": pl_wc,
            "bbox_mm": [round(mb[3] - mb[0], 2), round(mb[4] - mb[1], 2), round(mb[5] - mb[2], 2)],
            "min_mm": [round(mb[0], 3), round(mb[1], 3), round(mb[2], 3)],
        })
        log(f"  PLATE {fname:22s} parts={len(codes):2d} bbox=({mb[3]-mb[0]:.1f}, {mb[4]-mb[1]:.1f}, {mb[5]-mb[2]:.1f})")

    with open(ROOT / "work" / "kit_world.pkl", "wb") as f:
        pickle.dump(world_dump, f, protocol=4)

    all_b = np.array([P[c].bounding_box() for c in P if "laugh" not in c])
    full_dims = [round(float(all_b[:, 3].max() - all_b[:, 0].min()), 2),
                 round(float(all_b[:, 4].max() - all_b[:, 1].min()), 2),
                 round(float(all_b[:, 5].max() - all_b[:, 2].min()), 2)]
    manifest = {
        "model": "Monkey D. Luffy — Gear 5 (Sun God Nika) — P.O.P-style dynamic NO-AMS kit v2",
        "units": "mm", "nozzle_mm": 0.4, "fit_gap_radial_mm": GAP,
        "assembled_bbox_mm": full_dims,
        "part_count": len(kit_parts),
        "plate_count": len(plates),
        "total_triangles": total_tris,
        "total_volume_cm3": round(sum(p["volume_cm3"] for p in manifest_parts), 2),
        "total_mass_pla_g": round(sum(p["mass_pla_g"] for p in manifest_parts), 1),
        "all_watertight": all(p["watertight"] for p in manifest_parts),
        "all_single_component": all(p["components"] == 1 and p["stl_components"] == 1 for p in manifest_parts),
        "all_stl_welded_watertight": all(p["stl_welded_watertight"] and p["stl_welded_components"] == 1 for p in manifest_parts)
                                     and all(pl["stl_welded_watertight"] for pl in plates_meta),
        "all_fit_220x220x250": all(p["fits_220x220x250"] for p in manifest_parts),
        "collision_count": len(bad),
        "collisions": [{"a": a, "b": b, "mm3": round(v, 4)} for a, b, v in bad],
        "insertion_checks": path_results,
        "parts": manifest_parts,
        "plates": plates_meta,
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"\nDONE in {time.time()-t0:.1f}s | parts={len(kit_parts)} plates={len(plates)} tris={total_tris} dims={full_dims}")
    return manifest


def stage_export():
    P, META, joints = load_stage(["final"])
    audit_and_export(P, META, joints)


if __name__ == "__main__":
    import subprocess
    stages = sys.argv[1:] or ["all"]
    if stages == ["all"]:
        for st in ("head", "body", "clothes", "clouds", "export"):
            log(f"=== SUBPROCESS STAGE: {st} ===")
            subprocess.run([sys.executable, "-u", __file__, st], check=True)
            trim_mem()
    else:
        for st in stages:
            {"head": stage_head, "body": stage_body, "clothes": stage_clothes,
             "clouds": stage_clouds, "export": stage_export}[st]()
