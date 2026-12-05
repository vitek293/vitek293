"""
Движок для сборных NO-AMS фигурок: SDF-лепка -> Manifold3D -> точные штифты/пазы,
конформные зазоры под клей, проверка коллизий в сборке и раскладка по платформам.

Единицы: миллиметры. Ось Z — вверх в собранной модели, +Y — вперёд (лицо).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import fast_simplification
import manifold3d as m3d
import numpy as np
import trimesh
from skimage.measure import marching_cubes

FIT_GAP = 0.18  # радиальный зазор под клей на FDM 0.4 мм (0.36 мм в диаметре)


# ---------------------------------------------------------------------------
# Базовые кривые и SDF-функции
# ---------------------------------------------------------------------------
def smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    if k <= 0.0:
        return np.minimum(a, b)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def bezier(p0, p1, p2, p3, n=12):
    t = np.linspace(0.0, 1.0, n)[:, None]
    p0, p1, p2, p3 = (np.asarray(p, dtype=np.float64) for p in (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


def catmull_rom(points, samples=7):
    pts = np.asarray(points, dtype=np.float64)
    ext = np.vstack([pts[0], pts, pts[-1]])
    out = []
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t = np.linspace(0.0, 1.0, samples, endpoint=False)[:, None]
        out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(pts[-1:])
    return np.vstack(out)


def round_cone(xx, yy, zz, a, b, r1, r2):
    """Точный SDF круглого конуса (Inigo Quilez)."""
    bax, bay, baz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    l2 = bax * bax + bay * bay + baz * baz
    if l2 < 1e-12:
        return (np.sqrt((xx - a[0]) ** 2 + (yy - a[1]) ** 2 + (zz - a[2]) ** 2) - max(r1, r2)).astype(np.float32)
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pax, pay, paz = xx - a[0], yy - a[1], zz - a[2]
    y = pax * bax + pay * bay + paz * baz
    z = y - l2
    xwx, xwy, xwz = pax * l2 - bax * y, pay * l2 - bay * y, paz * l2 - baz * y
    x2 = xwx * xwx + xwy * xwy + xwz * xwz
    y2 = y * y * l2
    z2 = z * z * l2
    k = math.copysign(1.0, rr) * rr * rr * x2
    d_b = np.sqrt(np.maximum(x2 + z2, 0.0)) * il2 - r2
    d_a = np.sqrt(np.maximum(x2 + y2, 0.0)) * il2 - r1
    d_s = (np.sqrt(np.maximum(x2 * a2 * il2, 0.0)) + y * rr) * il2 - r1
    return np.where(np.sign(z) * a2 * z2 > k, d_b, np.where(np.sign(y) * a2 * y2 < k, d_a, d_s)).astype(np.float32)


class Sculpt:
    """Локальное SDF-поле в заданном мировом боксе."""

    def __init__(self, bmin, bmax, voxel: float = 0.30):
        self.voxel = float(voxel)
        self.bmin = np.asarray(bmin, dtype=np.float64)
        self.bmax = np.asarray(bmax, dtype=np.float64)
        dims = np.ceil((self.bmax - self.bmin) / self.voxel).astype(int) + 1
        self.nx, self.ny, self.nz = int(dims[0]), int(dims[1]), int(dims[2])
        self.f = np.full((self.nz, self.ny, self.nx), 6.0, dtype=np.float32)
        self.xform = None  # ((px,py,pz), angle_x_deg)

    def _grid(self, bmin, bmax, pad=1.2):
        x0, y0, z0 = self.bmin
        if self.xform is not None:
            (px, py, pz), ang = self.xform
            a = math.radians(ang)
            ca, sa = math.cos(a), math.sin(a)
            xs = (bmin[0] - pad, bmax[0] + pad)
            ys = (bmin[1] - pad - py, bmax[1] + pad - py)
            zs = (bmin[2] - pad - pz, bmax[2] + pad - pz)
            wy = [py + ca * y - sa * z for y in ys for z in zs]
            wz = [pz + sa * y + ca * z for y in ys for z in zs]
            bmin = (xs[0], min(wy), min(wz))
            bmax = (xs[1], max(wy), max(wz))
            pad = 0.4
        ix0 = max(0, int(math.floor((bmin[0] - pad - x0) / self.voxel)))
        iy0 = max(0, int(math.floor((bmin[1] - pad - y0) / self.voxel)))
        iz0 = max(0, int(math.floor((bmin[2] - pad - z0) / self.voxel)))
        ix1 = min(self.nx, int(math.ceil((bmax[0] + pad - x0) / self.voxel)) + 1)
        iy1 = min(self.ny, int(math.ceil((bmax[1] + pad - y0) / self.voxel)) + 1)
        iz1 = min(self.nz, int(math.ceil((bmax[2] + pad - z0) / self.voxel)) + 1)
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return None
        zz, yy, xx = np.meshgrid(
            z0 + np.arange(iz0, iz1, dtype=np.float32) * self.voxel,
            y0 + np.arange(iy0, iy1, dtype=np.float32) * self.voxel,
            x0 + np.arange(ix0, ix1, dtype=np.float32) * self.voxel,
            indexing="ij",
        )
        if self.xform is not None:
            (px, py, pz), ang = self.xform
            a = math.radians(-ang)
            ca, sa = math.cos(a), math.sin(a)
            dy, dz = yy - py, zz - pz
            yy = py + ca * dy - sa * dz
            zz = pz + sa * dy + ca * dz
        return (slice(iz0, iz1), slice(iy0, iy1), slice(ix0, ix1)), xx, yy, zz

    def _apply(self, d, sl, k, op):
        sub = self.f[sl]
        if op == "add":
            self.f[sl] = smin(sub, d, k)
        elif op == "sub":
            self.f[sl] = -smin(-sub, d, k)

    def ellipsoid(self, c, r, k=1.2, op="add", rot_x=0.0, rot_z=0.0):
        rx, ry, rz = r
        rm = max(rx, ry, rz)
        g = self._grid((c[0] - rm, c[1] - rm, c[2] - rm), (c[0] + rm, c[1] + rm, c[2] + rm), pad=k + 1.2)
        if g is None:
            return
        sl, xx, yy, zz = g
        x, y, z = xx - c[0], yy - c[1], zz - c[2]
        if rot_z:
            a = math.radians(-rot_z)
            ca, sa = math.cos(a), math.sin(a)
            x, y = ca * x - sa * y, sa * x + ca * y
        if rot_x:
            a = math.radians(-rot_x)
            ca, sa = math.cos(a), math.sin(a)
            y, z = ca * y - sa * z, sa * y + ca * z
        k0 = np.sqrt((x / rx) ** 2 + (y / ry) ** 2 + (z / rz) ** 2)
        k1 = np.sqrt((x / (rx * rx)) ** 2 + (y / (ry * ry)) ** 2 + (z / (rz * rz)) ** 2)
        d = np.where(k0 > 1e-6, k0 * (k0 - 1.0) / np.maximum(k1, 1e-6), -min(rx, ry, rz)).astype(np.float32)
        self._apply(d, sl, k, op)

    def cone(self, a, b, ra, rb=None, k=1.2, op="add"):
        rb = ra if rb is None else rb
        rm = max(ra, rb)
        bmin = tuple(min(a[i], b[i]) - rm for i in range(3))
        bmax = tuple(max(a[i], b[i]) + rm for i in range(3))
        g = self._grid(bmin, bmax, pad=k + 1.2)
        if g is None:
            return
        sl, xx, yy, zz = g
        self._apply(round_cone(xx, yy, zz, a, b, ra, rb), sl, k, op)

    def sweep(self, pts, radii, k=0.9, op="add"):
        pts = np.asarray(pts, dtype=np.float64)
        rads = np.broadcast_to(np.asarray(radii, dtype=np.float64), (len(pts),))
        rm = float(rads.max())
        g = self._grid(pts.min(axis=0) - rm, pts.max(axis=0) + rm, pad=k * 2.0 + 1.2)
        if g is None:
            return
        sl, xx, yy, zz = g
        acc = None
        for i in range(len(pts) - 1):
            d = round_cone(xx, yy, zz, pts[i], pts[i + 1], float(rads[i]), float(rads[i + 1]))
            acc = d if acc is None else smin(acc, d, min(k, 0.9))
        self._apply(acc, sl, k, op)

    def ribbon(self, pts, half_widths, half_thick, k=0.9, op="add", normal_hint=(0.0, 1.0, 0.0)):
        """Плоская облачная лента вдоль 3D-кривой: широкая в плоскости ленты и тонкая поперёк."""
        pts = np.asarray(pts, dtype=np.float64)
        n = len(pts)
        hw = np.broadcast_to(np.asarray(half_widths, dtype=np.float64), (n,))
        ht = np.broadcast_to(np.asarray(half_thick, dtype=np.float64), (n,))
        rm = float(max(hw.max(), ht.max()))
        g = self._grid(pts.min(axis=0) - rm, pts.max(axis=0) + rm, pad=k * 2.0 + 1.5)
        if g is None:
            return
        sl, xx, yy, zz = g
        nh = np.asarray(normal_hint, dtype=np.float64)
        acc = None
        for i in range(n - 1):
            a, b = pts[i], pts[i + 1]
            T = b - a
            L = np.linalg.norm(T)
            if L < 1e-6:
                continue
            T /= L
            V = nh - T * np.dot(nh, T)
            if np.linalg.norm(V) < 1e-4:
                V = np.array([0.0, 0.0, 1.0]) - T * T[2]
            V /= np.linalg.norm(V)
            U = np.cross(V, T)
            px, py, pz = xx - a[0], yy - a[1], zz - a[2]
            h = np.clip(px * T[0] + py * T[1] + pz * T[2], 0.0, L)
            t = h / L
            w = hw[i] + (hw[i + 1] - hw[i]) * t
            th = ht[i] + (ht[i + 1] - ht[i]) * t
            rx = px - h * T[0]
            ry = py - h * T[1]
            rz = pz - h * T[2]
            u = rx * U[0] + ry * U[1] + rz * U[2]
            v = rx * V[0] + ry * V[1] + rz * V[2]
            # Суперэллипс (p=2.5) — плоские лицевые грани и скруглённые кромки облака
            q = (np.abs(u / w) ** 2.5 + np.abs(v / th) ** 2.5) ** (1.0 / 2.5)
            d_rad = (q - 1.0) * np.minimum(w, th)
            dh = np.maximum(-(px * T[0] + py * T[1] + pz * T[2]), (px * T[0] + py * T[1] + pz * T[2]) - L)
            d = np.where(dh > 0.0, np.sqrt(np.maximum(d_rad, 0.0) ** 2 + dh ** 2) + np.minimum(d_rad, 0.0), d_rad).astype(np.float32)
            acc = d if acc is None else smin(acc, d, min(k, 0.8))
        self._apply(acc, sl, k, op)

    def scroll_xz(self, center, r_outer, turns=1.35, thick_y=2.2, tube=1.6, direction=1.0, k=0.7, start_angle=0.0, op="add"):
        """Спиральный завиток облака в плоскости XZ (спереди виден как улитка Ники)."""
        cx, cy, cz = center
        pts = []
        tubes = []
        steps = max(14, int(turns * 18))
        for t in np.linspace(0.0, 1.0, steps):
            ang = start_angle + direction * t * turns * 2.0 * math.pi
            rr = r_outer * (1.0 - 0.78 * t)
            pts.append((cx + rr * math.cos(ang), cy, cz + rr * math.sin(ang)))
            tubes.append(tube * (1.0 - 0.25 * t))
        self.ribbon(pts, tubes, np.full(len(pts), thick_y), k=k, op=op, normal_hint=(0.0, 1.0, 0.0))

    def clip_z_min(self, z_plane: float, k: float = 0.15):
        zz = (self.bmin[2] + np.arange(self.nz, dtype=np.float32) * self.voxel)[:, None, None]
        self.f[:] = -smin(-self.f, zz - z_plane, k)

    def to_manifold(self, dilate: float = 0.0, taubin_iter: int = 3) -> m3d.Manifold:
        """Извлекает изоповерхность (dilate > 0 — наружу на dilate мм) в точный Manifold.

        Контролирует максимальную длину ребра: если сглаживание Таубина сблизило соседние
        витки тонкой спирали и manifold3d сшил их длинным веером, итерации снижаются 3 -> 1 -> 0.
        """
        level = -float(dilate)
        # Защитная положительная рамка (+6 мм вне тела) закрывает любые выходы за бокс сетки
        f = np.pad(self.f, 1, mode="constant", constant_values=6.0)
        v_zyx, faces, _, _ = marching_cubes(
            -f, level=level, spacing=(self.voxel,) * 3, allow_degenerate=False
        )
        origin = self.bmin - self.voxel
        verts = np.empty_like(v_zyx)
        verts[:, 0] = v_zyx[:, 2] + origin[0]
        verts[:, 1] = v_zyx[:, 1] + origin[1]
        verts[:, 2] = v_zyx[:, 0] + origin[2]
        max_allowed = max(1.2, self.voxel * 3.2)
        base_tm = trimesh.Trimesh(vertices=verts, faces=faces, process=True)

        schedule = [taubin_iter, 1, 0]
        last_err = None
        for it in schedule:
            if it > taubin_iter:
                continue
            tm = base_tm.copy()
            if it > 0:
                trimesh.smoothing.filter_taubin(tm, lamb=0.5, nu=-0.53, iterations=it)
            if tm.volume < 0:
                tm.invert()
            parts = tm.split(only_watertight=False)
            if len(parts) > 1:
                parts = [p for p in parts if abs(p.volume) >= 0.5]
                tm = trimesh.util.concatenate(parts) if parts else tm
            man = m3d.Manifold(
                m3d.Mesh(
                    vert_properties=np.asarray(tm.vertices, dtype=np.float32),
                    tri_verts=np.asarray(tm.faces, dtype=np.uint32),
                )
            )
            if man.status() != m3d.Error.NoError:
                last_err = f"Manifold error: {man.status()}"
                continue
            mm = man.to_mesh()
            vv = np.asarray(mm.vert_properties[:, :3], dtype=np.float64)
            ff = np.asarray(mm.tri_verts, dtype=np.int64)
            e_len = np.linalg.norm(vv[ff[:, [1, 2, 0]]] - vv[ff], axis=-1).max(initial=0.0)
            if e_len <= max_allowed:
                return man
            last_err = f"edge {e_len:.2f} > {max_allowed:.2f}"
        raise RuntimeError(f"Не удалось получить чистый Manifold ({last_err})")

# ---------------------------------------------------------------------------
# Штифты, пазы и утилиты Manifold
# ---------------------------------------------------------------------------
def frame_from_dir(direction):
    d = np.asarray(direction, dtype=np.float64)
    d /= np.linalg.norm(d)
    up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    r = np.cross(up, d)
    r /= np.linalg.norm(r)
    u = np.cross(d, r)
    return r, u, d


def d_peg(base, direction, radius: float, length: float, clearance: float = 0.0, chamfer: float = 0.5) -> m3d.Manifold:
    """D-образный штифт (или резец паза при clearance > 0) со фаской на конце.

    Плоская грань ключа смотрит по local +X в системе frame_from_dir — не даёт детали провернуться.
    """
    r, u, d = frame_from_dir(direction)
    R = radius + clearance
    L = length + (clearance if clearance > 0 else 0.0)
    embed = 0.6  # глубина утопления основания в деталь для надёжного union
    ch = min(chamfer, R * 0.35, L * 0.3)
    body = m3d.Manifold.cylinder(L + embed - ch, R, R, 36)
    tip = m3d.Manifold.cylinder(ch, R, max(0.2, R - ch), 36).translate((0.0, 0.0, L + embed - ch))
    peg = body + tip
    # Срез одной стороны цилиндра -> D-профиль (ключ против проворота)
    flat_x = R * 0.62
    cutter = m3d.Manifold.cube((R * 3.0, R * 4.0, L + embed + 2.0)).translate((flat_x, -R * 2.0, -1.0))
    peg = peg - cutter
    # Ориентируем локальную +Z вдоль direction, +X вдоль r
    M = np.column_stack([r, u, d])  # 3x3
    # manifold3d.transform принимает row-major 3x4
    T = np.zeros((3, 4), dtype=np.float64)
    T[:, :3] = M
    base_pt = np.asarray(base, dtype=np.float64) - d * embed
    T[:, 3] = base_pt
    return peg.transform(T)


def to_trimesh(man: m3d.Manifold) -> trimesh.Trimesh:
    m = man.to_mesh()
    tm = trimesh.Trimesh(vertices=np.array(m.vert_properties[:, :3], dtype=np.float64), faces=np.array(m.tri_verts), process=False)
    if tm.volume < 0:
        tm.invert()
    return tm


def intersect_volume(a: m3d.Manifold, b: m3d.Manifold) -> float:
    inter = a ^ b
    return 0.0 if inter.is_empty() else abs(inter.volume())


def simplify_manifold(man: m3d.Manifold, max_tris: int | None = None) -> m3d.Manifold:
    """Квадратичная декимация с откатом, если нарушилась замкнутость, ориентация или объём."""
    if max_tris is None:
        max_tris = 30000 if man.volume() > 3000.0 else 9000
    if man.num_tri() <= max_tris:
        return man
    tm = to_trimesh(man)
    orig_vol = abs(man.volume())
    for agg in (3.0, 1.0, 0.0):
        v, f = fast_simplification.simplify(
            tm.vertices, tm.faces, target_count=max_tris, agg=agg, verbose=False
        )
        cand_tm = trimesh.Trimesh(vertices=v, faces=f, process=True)
        if len(cand_tm.faces) == 0:
            continue
        if cand_tm.volume < 0:
            cand_tm.invert()
        if not cand_tm.is_watertight or not cand_tm.is_winding_consistent:
            continue

        cand = m3d.Manifold(
            m3d.Mesh(
                vert_properties=np.asarray(cand_tm.vertices, dtype=np.float32),
                tri_verts=np.asarray(cand_tm.faces, dtype=np.uint32),
            )
        )
        if cand.status() != m3d.Error.NoError:
            continue
        if abs(abs(cand.volume()) - orig_vol) / max(orig_vol, 1.0) >= 0.02:
            continue
        rt = to_trimesh(cand)
        if not (rt.is_watertight and rt.is_winding_consistent):
            continue
        return cand
    return man


@dataclass
class KitPart:
    code: str
    title_ru: str
    color: str
    man: m3d.Manifold          # в мировых координатах сборки
    print_man: m3d.Manifold    # повёрнуто на стол Z=0
    rgb: tuple[int, int, int]

    @property
    def filename(self) -> str:
        return f"{self.code}_{self.color}.stl"


COLOR_RGB = {
    "WHITE": (242, 242, 238),
    "SKIN": (232, 178, 134),
    "PURPLE": (150, 82, 214),
    "YELLOW": (238, 198, 92),
    "RED": (206, 54, 62),
    "BLACK": (42, 38, 44),
    "PINK": (232, 112, 138),
    "BROWN": (146, 96, 56),
    "GREEN": (106, 158, 74),
    "GRAY": (160, 166, 176),
}


def orient_on_bed(man: m3d.Manifold, rot=(0.0, 0.0, 0.0), xy=(0.0, 0.0)) -> m3d.Manifold:
    out = man.rotate(rot) if any(rot) else man
    b = np.asarray(out.bounding_box(), dtype=np.float64)  # [xmin, ymin, zmin, xmax, ymax, zmax]
    cx = 0.5 * (b[0] + b[3])
    cy = 0.5 * (b[1] + b[4])
    return out.translate((xy[0] - cx, xy[1] - cy, -b[2]))


def pack_color_plates(parts: list[KitPart], bed=(220.0, 220.0), margin=8.0, gap=6.0):
    """Полочная упаковка печатных деталей каждого цвета на платформы 220×220 мм."""
    plates: list[tuple[str, int, m3d.Manifold, list[str]]] = []
    by_color: dict[str, list[KitPart]] = {}
    for p in parts:
        by_color.setdefault(p.color, []).append(p)

    for color, plist in sorted(by_color.items()):
        items = []
        for p in plist:
            b = p.print_man.bounding_box()
            w, h = b[3] - b[0], b[4] - b[1]
            items.append((max(w, h) * max(w, h), w, h, p))
        items.sort(key=lambda x: -x[0])
        plate_idx = 1
        x, y, row_h = margin, margin, 0.0
        current: list[m3d.Manifold] = []
        names: list[str] = []

        def flush():
            nonlocal current, names, plate_idx, x, y, row_h
            if current:
                merged = current[0]
                for extra in current[1:]:
                    merged = merged + extra
                mb = merged.bounding_box()
                merged = merged.translate((110.0 - 0.5 * (mb[0] + mb[3]), 110.0 - 0.5 * (mb[1] + mb[4]), -mb[2]))
                plates.append((color, plate_idx, merged, names))
                plate_idx += 1
                current, names = [], []
            x, y, row_h = margin, margin, 0.0

        for _, w, h, p in items:
            if x + w > bed[0] - margin:
                x = margin
                y += row_h + gap
                row_h = 0.0
            if y + h > bed[1] - margin and current:
                flush()
            b = p.print_man.bounding_box()
            moved = p.print_man.translate((x - b[0], y - b[1], 0.0))
            current.append(moved)
            names.append(p.code)
            x += w + gap
            row_h = max(row_h, h)
        flush()
    return plates


def export_manifold_stl(man: m3d.Manifold, path: Path) -> tuple[int, float]:
    tm = to_trimesh(man)
    tm.export(path, file_type="stl")
    return len(tm.faces), tm.volume / 1000.0
