#!/usr/bin/env python3
"""
Процедурный фан-арт скульпт: Луффи в форме Gear 5 (One Piece) — STL для 3D-печати.

Модель строится как знаковое поле расстояний (SDF) на 3D-сетке:
тело, мышцы, лицо с широкой ухмылкой, кольца радужки Gear 5, шрамы,
кудрявые облачные волосы, парящий шарф-облако (хагоромо), шорты, сандалии,
соломенная шляпа за спиной и подставка из облаков. Затем marching cubes ->
сглаживание Таубина -> проверка замкнутости -> бинарный STL в миллиметрах.

Координаты: X — влево/вправо, Y — вперёд (лицо смотрит в +Y), Z — вверх (0 — стол).

Зависимости: pip install numpy scipy scikit-image trimesh fast-simplification
Запуск:      python3 generate_luffy_gear5.py
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import fast_simplification
import numpy as np
import trimesh
from skimage.measure import marching_cubes

# ---------------------------------------------------------------------------
# Параметры сетки и вывода
# ---------------------------------------------------------------------------
VOXEL_MM = 0.32
BOUNDS_MIN = (-40.0, -32.0, -1.5)
BOUNDS_MAX = (40.0, 34.0, 138.0)
TARGET_TRIANGLES = 220_000

X0, Y0, Z0 = BOUNDS_MIN
X1, Y1, Z1 = BOUNDS_MAX
NX = int(math.ceil((X1 - X0) / VOXEL_MM)) + 1
NY = int(math.ceil((Y1 - Y0) / VOXEL_MM)) + 1
NZ = int(math.ceil((Z1 - Z0) / VOXEL_MM)) + 1

FIELD = np.full((NZ, NY, NX), 8.0, dtype=np.float32)
# Активный поворот локальной системы координат: (pivot_xyz, angle_x_deg) или None
ACTIVE_XFORM = None


# ---------------------------------------------------------------------------
# SDF-примитивы и гладкие булевы операции (работают только в локальном AABB)
# ---------------------------------------------------------------------------
def smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    if k <= 0.0:
        return np.minimum(a, b)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def _slices_for_box(bmin, bmax, pad: float = 1.5):
    if ACTIVE_XFORM is not None:
        # Точный мировой AABB: поворачиваем 8 углов локального бокса (с запасом pad) вокруг pivot
        (px, py, pz), ang_deg = ACTIVE_XFORM
        a = math.radians(ang_deg)
        ca, sa = math.cos(a), math.sin(a)
        xs = (bmin[0] - pad, bmax[0] + pad)
        ys = (bmin[1] - pad - py, bmax[1] + pad - py)
        zs = (bmin[2] - pad - pz, bmax[2] + pad - pz)
        wy = [py + ca * y - sa * z for y in ys for z in zs]
        wz = [pz + sa * y + ca * z for y in ys for z in zs]
        bmin = (xs[0], min(wy), min(wz))
        bmax = (xs[1], max(wy), max(wz))
        pad = 0.5
    ix0 = max(0, int(math.floor((bmin[0] - pad - X0) / VOXEL_MM)))
    iy0 = max(0, int(math.floor((bmin[1] - pad - Y0) / VOXEL_MM)))
    iz0 = max(0, int(math.floor((bmin[2] - pad - Z0) / VOXEL_MM)))
    ix1 = min(NX, int(math.ceil((bmax[0] + pad - X0) / VOXEL_MM)) + 1)
    iy1 = min(NY, int(math.ceil((bmax[1] + pad - Y0) / VOXEL_MM)) + 1)
    iz1 = min(NZ, int(math.ceil((bmax[2] + pad - Z0) / VOXEL_MM)) + 1)
    if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
        return None
    zz, yy, xx = np.meshgrid(
        Z0 + np.arange(iz0, iz1, dtype=np.float32) * VOXEL_MM,
        Y0 + np.arange(iy0, iy1, dtype=np.float32) * VOXEL_MM,
        X0 + np.arange(ix0, ix1, dtype=np.float32) * VOXEL_MM,
        indexing="ij",
    )
    if ACTIVE_XFORM is not None:
        (px, py, pz), ang_deg = ACTIVE_XFORM
        # Обратный поворот мировых точек в локальные координаты головы (вокруг оси X)
        a = math.radians(-ang_deg)
        ca, sa = math.cos(a), math.sin(a)
        dy = yy - py
        dz = zz - pz
        yy = py + ca * dy - sa * dz
        zz = pz + sa * dy + ca * dz
    return (slice(iz0, iz1), slice(iy0, iy1), slice(ix0, ix1)), xx, yy, zz


def _apply(d: np.ndarray, sl, k: float, op: str):
    sub = FIELD[sl]
    if op == "add":
        FIELD[sl] = smin(sub, d, k)
    elif op == "sub":
        FIELD[sl] = -smin(-sub, d, k)


def add_ellipsoid(center, radii, k: float = 1.5, op: str = "add", rot_z_deg: float = 0.0, rot_x_deg: float = 0.0):
    cx, cy, cz = center
    rx, ry, rz = radii
    rmax = max(rx, ry, rz)
    sl_data = _slices_for_box((cx - rmax, cy - rmax, cz - rmax), (cx + rmax, cy + rmax, cz + rmax), pad=k + 1.2)
    if sl_data is None:
        return
    sl, xx, yy, zz = sl_data
    x = xx - cx
    y = yy - cy
    z = zz - cz
    if rot_z_deg:
        a = math.radians(-rot_z_deg)
        ca, sa = math.cos(a), math.sin(a)
        x, y = ca * x - sa * y, sa * x + ca * y
    if rot_x_deg:
        a = math.radians(-rot_x_deg)
        ca, sa = math.cos(a), math.sin(a)
        y, z = ca * y - sa * z, sa * y + ca * z
    k0 = np.sqrt((x / rx) ** 2 + (y / ry) ** 2 + (z / rz) ** 2)
    k1 = np.sqrt((x / (rx * rx)) ** 2 + (y / (ry * ry)) ** 2 + (z / (rz * rz)) ** 2)
    d = np.where(k0 > 1e-6, k0 * (k0 - 1.0) / np.maximum(k1, 1e-6), -min(rx, ry, rz)).astype(np.float32)
    _apply(d, sl, k, op)


def _round_cone_exact(xx, yy, zz, a, b, r1, r2):
    """Точный SDF круглого конуса / капсулы (Inigo Quilez, sdRoundCone)."""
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
    xwx = pax * l2 - bax * y
    xwy = pay * l2 - bay * y
    xwz = paz * l2 - baz * y
    x2 = xwx * xwx + xwy * xwy + xwz * xwz
    y2 = y * y * l2
    z2 = z * z * l2

    k = math.copysign(1.0, rr) * rr * rr * x2
    sz = math.copysign(1.0, z) if isinstance(z, float) else np.sign(z)
    sy = np.sign(y)

    d_end_b = np.sqrt(np.maximum(x2 + z2, 0.0)) * il2 - r2
    d_end_a = np.sqrt(np.maximum(x2 + y2, 0.0)) * il2 - r1
    d_side = (np.sqrt(np.maximum(x2 * a2 * il2, 0.0)) + y * rr) * il2 - r1

    out = np.where(sz * a2 * z2 > k, d_end_b, np.where(sy * a2 * y2 < k, d_end_a, d_side))
    return out.astype(np.float32)


def add_cone(a, b, ra, rb=None, k: float = 1.5, op: str = "add"):
    rb = ra if rb is None else rb
    rmax = max(ra, rb)
    bmin = (min(a[0], b[0]) - rmax, min(a[1], b[1]) - rmax, min(a[2], b[2]) - rmax)
    bmax = (max(a[0], b[0]) + rmax, max(a[1], b[1]) + rmax, max(a[2], b[2]) + rmax)
    sl_data = _slices_for_box(bmin, bmax, pad=k + 1.2)
    if sl_data is None:
        return
    sl, xx, yy, zz = sl_data
    d = _round_cone_exact(xx, yy, zz, a, b, ra, rb)
    _apply(d, sl, k, op)


def add_sweep(points, radii, k: float = 1.2, op: str = "add"):
    """Гладкая трубка по ломаной с переменным радиусом (сглаживание стыков k)."""
    pts = np.asarray(points, dtype=np.float64)
    rads = np.broadcast_to(np.asarray(radii, dtype=np.float64), (len(pts),))
    rmax = float(rads.max())
    bmin = pts.min(axis=0) - rmax
    bmax = pts.max(axis=0) + rmax
    sl_data = _slices_for_box(bmin, bmax, pad=k * 2.0 + 1.2)
    if sl_data is None:
        return
    sl, xx, yy, zz = sl_data
    acc = None
    for i in range(len(pts) - 1):
        d = _round_cone_exact(xx, yy, zz, pts[i], pts[i + 1], float(rads[i]), float(rads[i + 1]))
        acc = d if acc is None else smin(acc, d, min(k, 1.0))
    _apply(acc, sl, k, op)


def add_torus(center, R, r, k: float = 1.0, op: str = "add", scale_xy=(1.0, 1.0), tilt_x_deg: float = 0.0):
    cx, cy, cz = center
    sx, sy = scale_xy
    rmax = R * max(sx, sy) + r
    sl_data = _slices_for_box((cx - rmax, cy - rmax, cz - rmax), (cx + rmax, cy + rmax, cz + rmax), pad=k + 1.2)
    if sl_data is None:
        return
    sl, xx, yy, zz = sl_data
    x, y, z = xx - cx, yy - cy, zz - cz
    if tilt_x_deg:
        a = math.radians(-tilt_x_deg)
        ca, sa = math.cos(a), math.sin(a)
        y, z = ca * y - sa * z, sa * y + ca * z
    q = np.sqrt((x / sx) ** 2 + (y / sy) ** 2) - R
    d = (np.sqrt(q * q + z * z) - r).astype(np.float32)
    _apply(d, sl, k, op)


def bezier(p0, p1, p2, p3, n=12):
    t = np.linspace(0.0, 1.0, n)[:, None]
    p0, p1, p2, p3 = map(lambda p: np.asarray(p, dtype=np.float64), (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


def catmull_rom(points, samples_per_seg=8):
    pts = np.asarray(points, dtype=np.float64)
    ext = np.vstack([pts[0], pts, pts[-1]])
    out = []
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t = np.linspace(0.0, 1.0, samples_per_seg, endpoint=False)[:, None]
        out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(pts[-1:])
    return np.vstack(out)


# ---------------------------------------------------------------------------
# Скульпт персонажа
# ---------------------------------------------------------------------------
def build_base():
    # Диск подставки с мягким краем
    add_ellipsoid((0.0, 0.0, 2.6), (31.0, 28.0, 3.2), k=0.8)
    # Пушистые облака по краю подставки (в духе пара Gear 5)
    for i in range(10):
        ang = 2.0 * math.pi * i / 10.0 + 0.15
        rx = 27.0 * math.cos(ang)
        ry = 24.5 * math.sin(ang)
        r = 5.2 + 1.1 * math.sin(i * 2.3)
        add_ellipsoid((rx, ry, 4.6 + 0.5 * math.cos(i)), (r, r * 0.92, r * 0.75), k=1.8)
    # Восходящие завитки пара за пятками — поддерживают стойку и задают динамику
    for sgn in (-1.0, 1.0):
        pts = bezier((sgn * 11, -4, 5), (sgn * 18, -14, 8), (sgn * 22, -16, 15), (sgn * 17, -13, 20), n=10)
        rads = np.linspace(3.4, 2.3, len(pts))
        add_sweep(pts, rads, k=1.4)
        add_ellipsoid(pts[-1], (2.8, 2.8, 2.8), k=1.2)
    # Выравниваем низ подставки строго в Z = 0
    sl = (slice(None), slice(None), slice(None))
    zz = (Z0 + np.arange(NZ, dtype=np.float32) * VOXEL_MM)[:, None, None]
    FIELD[:] = -smin(-FIELD, zz, 0.25)


def build_legs_and_sandals():
    for sgn, y_off in ((-1.0, 2.5), (1.0, -1.0)):
        ax = sgn * 11.0
        kx = sgn * 12.8
        hx = sgn * 7.5
        # Сандалия (подошва) и стопа
        add_ellipsoid((ax, y_off + 1.5, 6.8), (4.7, 8.6, 1.9), k=0.6, rot_z_deg=sgn * 12.0)
        add_ellipsoid((ax, y_off + 1.2, 9.2), (4.0, 7.4, 3.0), k=1.2, rot_z_deg=sgn * 12.0)
        # Пальцы ног (крупные читаемые бугорки спереди)
        for t_i in range(4):
            tx = ax + (t_i - 1.5) * 1.65
            add_ellipsoid((tx, y_off + 7.3 - 0.25 * abs(t_i - 1), 8.6), (1.0, 1.5, 1.1), k=0.6)
        # Ремешки сандалии
        add_cone((ax - 3.4, y_off + 3.2, 9.6), (ax + 0.3, y_off + 6.0, 11.0), 0.95, 0.95, k=0.4)
        add_cone((ax + 3.4, y_off + 3.2, 9.6), (ax - 0.3, y_off + 6.0, 11.0), 0.95, 0.95, k=0.4)
        # Голень, икра, колено, бедро
        add_cone((ax, y_off, 10.5), (kx, y_off + 2.2, 25.0), 3.0, 3.9, k=1.8)
        add_ellipsoid((ax + sgn * 0.4, y_off - 1.2, 16.5), (3.5, 3.8, 5.2), k=2.0)
        add_ellipsoid((kx, y_off + 3.0, 25.5), (3.8, 3.9, 3.8), k=2.0)
        add_cone((kx, y_off + 2.0, 25.5), (hx, 0.0, 42.0), 4.1, 5.0, k=2.2)




def build_shorts_and_sash():
    # Таз и пышные шорты — только аддитивные объёмы, без касательных вырезов
    add_ellipsoid((0.0, 0.0, 47.5), (12.2, 8.6, 9.0), k=2.5)
    for sgn in (-1.0, 1.0):
        add_cone((sgn * 6.5, 0.2, 47.0), (sgn * 10.8, 1.5, 39.2), 6.9, 7.0, k=2.0)
        # Расклешённый манжет подола
        add_cone((sgn * 10.6, 1.45, 40.0), (sgn * 11.5, 1.7, 37.0), 7.55, 7.85, k=0.9)
        # Мягкая складка сверху манжета (объёмная, а не прорезь)
        add_cone((sgn * 9.8, 0.9, 43.5), (sgn * 10.5, 1.4, 40.2), 7.25, 7.45, k=1.4)
    # Пояс-шарф на талии с двумя поверхностными бороздами
    add_torus((0.0, 0.0, 54.2), 10.4, 2.5, k=1.2, scale_xy=(1.05, 0.80))
    add_torus((0.0, 0.0, 55.3), 12.75, 0.45, k=0.2, scale_xy=(1.05, 0.80), op="sub")
    add_torus((0.0, 0.0, 53.1), 12.75, 0.45, k=0.2, scale_xy=(1.05, 0.80), op="sub")
    # Узел пояса слева и два свисающих конца
    add_ellipsoid((10.8, 3.8, 54.2), (2.8, 2.4, 2.6), k=0.8)
    for dx, dz in ((0.0, 0.0), (1.8, 2.2)):
        pts = bezier((11.2 + dx * 0.4, 4.0, 53.5), (13.2 + dx, 5.0, 49.0), (11.8 + dx, 5.2, 45.0), (13.8 + dx, 4.5, 41.8 + dz), n=8)
        add_sweep(pts, np.linspace(1.9, 1.5, len(pts)), k=0.9)

def _chest_front_y(x: float, z: float) -> float:
    """Приближённая Y-координата передней поверхности груди для наложения рельефа."""
    term = 1.0 - (x / 12.5) ** 2 - ((z - 75.0) / 11.0) ** 2
    return 0.5 + 7.5 * math.sqrt(max(0.05, term))


def build_torso():
    # Живот и грудная клетка
    add_ellipsoid((0.0, 0.0, 62.0), (9.6, 6.4, 10.5), k=2.5)
    add_ellipsoid((0.0, 0.4, 75.0), (12.4, 7.4, 11.0), k=3.0)
    # Грудные мышцы
    for sgn in (-1.0, 1.0):
        add_ellipsoid((sgn * 5.0, 5.4, 77.2), (5.8, 3.0, 4.4), k=2.2)
        # Широчайшие / дельты
        add_ellipsoid((sgn * 12.8, 0.2, 82.0), (5.6, 5.6, 5.8), k=2.5)
        add_ellipsoid((sgn * 9.5, -2.5, 76.5), (4.8, 4.2, 7.5), k=2.5)
        # Ключица
        add_cone((sgn * 1.2, 5.6, 83.0), (sgn * 9.5, 3.8, 83.8), 0.9, 0.9, k=1.5)
        # Пресс (3 пары кубиков)
        for z_ab in (70.2, 66.2, 62.4):
            y_ab = _chest_front_y(sgn * 2.1, z_ab) - (1.4 if z_ab > 68 else 0.6)
            add_ellipsoid((sgn * 2.2, y_ab, z_ab), (2.1, 1.6, 1.8), k=1.4)
    # Пупок
    add_ellipsoid((0.0, 6.2, 60.8), (0.6, 0.8, 0.8), k=0.3, op="sub")
    # Шея и трапеции
    add_cone((0.0, -0.4, 80.0), (0.0, 0.6, 96.5), 5.0, 4.4, k=2.5)
    add_cone((-8.5, -1.5, 83.5), (0.0, -1.2, 90.5), 3.0, 3.4, k=2.5)
    add_cone((8.5, -1.5, 83.5), (0.0, -1.2, 90.5), 3.0, 3.4, k=2.5)

    # Знаменитый X-образный шрам на груди (рельеф ~0.9 мм — отлично читается на FDM)
    for (x_a, z_a), (x_b, z_b) in (((-6.8, 81.2), (6.2, 69.8)), ((6.8, 81.2), (-6.2, 69.8))):
        pts = []
        for t in np.linspace(0.0, 1.0, 7):
            x = x_a + (x_b - x_a) * t
            z = z_a + (z_b - z_a) * t
            y = _chest_front_y(x, z) - 0.55
            pts.append((x, y, z))
        add_sweep(pts, np.full(len(pts), 1.35), k=0.5)
    # Небольшие зазубрины ожогового шрама поперёк основных линий
    for (x_a, z_a), (x_b, z_b) in (((-6.8, 81.2), (6.2, 69.8)), ((6.8, 81.2), (-6.2, 69.8))):
        for t in (0.22, 0.42, 0.62, 0.82):
            x = x_a + (x_b - x_a) * t
            z = z_a + (z_b - z_a) * t
            y = _chest_front_y(x, z) + 0.35
            dx, dz = -(z_b - z_a), (x_b - x_a)
            L = math.hypot(dx, dz)
            dx, dz = dx / L * 0.9, dz / L * 0.9
            add_cone((x - dx, y - 0.3, z - dz), (x + dx, y - 0.3, z + dz), 0.5, 0.5, k=0.25)


def build_fist(center, face_dir=(0.0, 1.0, 0.0), up_dir=(0.0, 0.0, 1.0), size=1.0):
    """Кулак с 4 буграми костяшек и большим пальцем; вектор face_dir — куда смотрят костяшки."""
    c = np.asarray(center, dtype=np.float64)
    f = np.asarray(face_dir, dtype=np.float64)
    f /= np.linalg.norm(f)
    u = np.asarray(up_dir, dtype=np.float64)
    u = u - f * np.dot(u, f)
    u /= np.linalg.norm(u)
    r = np.cross(u, f)  # поперёк пальцев
    add_ellipsoid(c, (4.3 * size, 4.0 * size, 4.2 * size), k=1.0)
    for i in range(4):
        off = (i - 1.5) * 1.9 * size
        kp = c + r * off + f * (3.0 * size) + u * (1.2 * size)
        add_ellipsoid(kp, (1.25 * size, 1.4 * size, 1.5 * size), k=0.55)
        # Фаланги пальцев загнуты вниз
        fp = c + r * off + f * (2.8 * size) - u * (1.4 * size)
        add_ellipsoid(fp, (1.15 * size, 1.2 * size, 1.6 * size), k=0.55)
    # Большой палец сбоку
    t0 = c - r * (3.4 * size) + f * (1.2 * size) + u * (0.8 * size)
    t1 = c - r * (1.8 * size) + f * (3.4 * size) - u * (0.6 * size)
    add_cone(t0, t1, 1.6 * size, 1.35 * size, k=0.7)


def build_arms():
    # Правая рука (X < 0): локоть опущен, кулак поднят вверх у плеча — пружинящая стойка Gear 5
    add_cone((-12.8, 0.2, 82.0), (-20.2, -1.2, 73.5), 4.6, 3.9, k=2.2)
    add_ellipsoid((-17.2, 1.0, 78.5), (4.3, 4.4, 5.2), k=2.0)  # бицепс
    add_cone((-20.2, -1.2, 73.5), (-22.8, 3.2, 85.0), 4.1, 3.2, k=2.0)
    add_ellipsoid((-21.8, 0.8, 79.5), (4.2, 4.2, 5.0), k=2.0)  # предплечье
    build_fist((-23.0, 4.6, 89.6), face_dir=(-0.25, 0.9, 0.35), up_dir=(0.0, 0.2, 1.0), size=1.02)

    # Левая рука (X > 0): выброшена вперёд кулаком к зрителю
    add_cone((12.8, 0.2, 82.0), (20.5, 4.5, 75.5), 4.6, 4.0, k=2.2)
    add_ellipsoid((17.2, 3.2, 79.0), (4.4, 4.6, 5.0), k=2.0)
    add_cone((20.5, 4.5, 75.5), (17.2, 13.5, 70.8), 4.2, 3.3, k=2.0)
    add_ellipsoid((19.2, 9.2, 73.0), (4.2, 5.0, 4.2), k=2.0)
    build_fist((16.2, 17.6, 70.0), face_dir=(-0.15, 1.0, -0.1), up_dir=(0.0, 0.0, 1.0), size=1.06)



def build_head():
    # Череп, челюсть и округлый подбородок
    add_ellipsoid((0.0, 1.0, 109.2), (10.0, 9.4, 11.0), k=2.0)
    add_ellipsoid((0.0, 2.8, 101.8), (7.3, 7.2, 6.6), k=2.4)
    add_ellipsoid((0.0, 5.4, 98.8), (4.3, 3.2, 3.0), k=2.0)
    for sgn in (-1.0, 1.0):
        add_ellipsoid((sgn * 5.6, 5.6, 104.2), (3.8, 3.4, 3.6), k=2.2)
        # Уши
        add_ellipsoid((sgn * 9.8, 0.6, 106.8), (1.6, 2.4, 3.0), k=0.8)
        add_ellipsoid((sgn * 10.4, 1.0, 106.8), (0.7, 1.2, 1.6), k=0.3, op="sub")

    # Глаза Луффи: пологий глазной купол + КРУПНЫЙ углубленный зрачок (в аниме почти весь глаз тёмный)
    # и фирменное кольцо радужки Gear 5 вокруг него
    for sgn in (-1.0, 1.0):
        ex = sgn * 3.7
        add_ellipsoid((ex, 9.2, 110.0), (2.9, 1.7, 2.9), k=0.7)
        # Кольцо Gear 5 (внешний ободок радужки)
        add_torus((ex, 10.72, 110.0), 2.05, 0.28, k=0.12, op="sub", tilt_x_deg=90.0)
        # Большой зрачок — глубокая круглая лунка Ø3.2 мм, отлично ловит тень и краску
        add_ellipsoid((ex, 11.05, 110.0), (1.60, 0.95, 1.60), k=0.15, op="sub")
        # Верхнее веко слегка накрывает зрачок сверху — азартный взгляд, а не удивление
        lid_pts = bezier((ex - 2.7, 9.2, 110.6), (ex - 1.2, 10.3, 112.1), (ex + 1.2, 10.3, 112.1), (ex + 2.7, 9.2, 110.6), n=8)
        add_sweep(lid_pts, np.full(len(lid_pts), 0.62), k=0.3)
        # Бровь — характерный решительный излом к переносице
        add_cone((sgn * 1.4, 9.85, 112.9), (sgn * 6.7, 8.1, 114.8), 0.88, 0.70, k=0.45)

    # Шрам под левым глазом (+X)
    add_cone((4.2, 9.65, 107.4), (4.2, 9.25, 104.8), 0.45, 0.45, k=0.2, op="sub")
    for zs in (106.7, 105.5):
        add_cone((3.1, 9.55, zs), (5.3, 9.35, zs), 0.38, 0.38, k=0.2, op="sub")

    # Аккуратный аниме-нос
    add_ellipsoid((0.0, 10.35, 106.9), (1.15, 1.35, 1.45), k=0.8)

    # Широкий открытый смех Gear 5 — полость полумесяцем с высоко поднятыми уголками
    add_ellipsoid((0.0, 8.8, 101.3), (6.3, 4.5, 3.3), k=0.55, op="sub")
    for sgn in (-1.0, 1.0):
        add_cone((sgn * 4.4, 8.1, 102.0), (sgn * 6.4, 6.7, 104.0), 1.35, 1.15, k=0.5, op="sub")

    # Верхние зубы идут ДУГОЙ УЛЫБКИ вверх; отдельные бугорки дают читаемые промежутки между зубами
    for i in range(9):
        x_t = (i - 4) * 1.18
        u = x_t / 5.2
        z_t = 101.85 + 1.45 * u * u          # дуга улыбки: центр 101.85, края 103.3
        y_t = 6.35 - 0.9 * u * u             # повторяет изгиб челюсти вглубь рта
        add_ellipsoid((x_t, y_t, z_t), (0.68, 1.7, 0.88), k=0.18)
    # Перемычка за зубами объединяет ряд в единую дугу внутри рта
    arc_pts = [(x, 5.6 - 0.8 * (x / 5.2) ** 2, 101.9 + 1.45 * (x / 5.2) ** 2) for x in np.linspace(-4.8, 4.8, 9)]
    add_sweep(arc_pts, np.full(len(arc_pts), 0.75), k=0.2)

    # Нижние зубы — глубже и ниже по дуге, между рядами открытая тёмная щель смеха ~1.8 мм
    for i in range(7):
        x_t = (i - 3) * 1.22
        u = x_t / 4.2
        z_t = 99.15 + 1.05 * u * u
        y_t = 4.9 - 0.6 * u * u
        add_ellipsoid((x_t, y_t, z_t), (0.66, 1.3, 0.68), k=0.18)
    # Мягкий валик нижней губы тоже дугой вверх
    lip_pts = [(x, 7.1 - 0.5 * (x / 4.2) ** 2, 97.85 + 0.9 * (x / 4.2) ** 2) for x in np.linspace(-4.0, 4.0, 7)]
    add_sweep(lip_pts, np.full(len(lip_pts), 0.65), k=0.7)


def build_gear5_hair():
    # Основная масса волос смещена чуть назад — лоб открыт естественно, без прямого среза
    add_ellipsoid((0.0, -0.8, 115.6), (10.7, 9.6, 6.6), k=2.0)
    # Пышные облачные пряди на линии лба (волнистый край вместо «шапочки»)
    for bx, bz, rr in ((-6.2, 115.2, 3.2), (-2.2, 116.3, 3.3), (2.2, 116.3, 3.3), (6.2, 115.2, 3.2)):
        add_ellipsoid((bx, 6.8, bz), (rr, 3.2, rr * 0.82), k=1.8)

    # Кудри-пламя: кончики загибаются крючком внутрь, как клубы пара Gear 5
    locks = [
        # Чёлка вверх и крючком к центру
        ((-6.2, 6.0, 115.8), (-9.8, 9.2, 120.0), (-8.5, 10.8, 125.0), (-5.2, 9.6, 123.6), 2.4),
        ((-2.2, 7.4, 116.8), (-4.0, 10.6, 122.0), (-1.0, 11.4, 126.8), (2.0, 9.8, 125.2), 2.5),
        ((2.4, 7.4, 116.8), (5.0, 10.6, 121.5), (8.0, 10.8, 125.2), (5.8, 9.2, 124.0), 2.4),
        ((6.2, 6.0, 115.8), (10.2, 8.8, 119.5), (11.8, 8.2, 123.5), (9.0, 6.8, 122.6), 2.4),
        # Верхняя корона — высокие волны пламени
        ((-5.0, 1.0, 119.0), (-8.8, 2.0, 125.5), (-7.5, 3.5, 131.2), (-3.8, 2.8, 129.8), 2.7),
        ((-0.5, 0.5, 120.0), (1.8, 1.5, 126.5), (4.0, 0.2, 132.4), (0.8, -1.2, 131.6), 2.8),
        ((4.5, 0.2, 119.0), (8.5, 0.0, 125.0), (9.5, -2.5, 130.2), (5.8, -3.0, 129.2), 2.7),
        # Боковые крылья облаков у висков
        ((-9.5, 2.5, 114.0), (-14.8, 4.5, 117.5), (-16.5, 3.0, 123.0), (-12.8, 1.2, 122.2), 2.6),
        ((9.5, 2.5, 114.0), (14.8, 4.5, 117.5), (16.5, 3.0, 123.0), (12.8, 1.2, 122.2), 2.6),
        ((-10.0, -1.5, 111.8), (-15.2, -2.5, 113.0), (-16.0, -5.0, 117.5), (-12.4, -5.8, 116.8), 2.5),
        ((10.0, -1.5, 111.8), (15.2, -2.5, 113.0), (16.0, -5.0, 117.5), (12.4, -5.8, 116.8), 2.5),
        # Затылок — пышные клубы назад и вверх
        ((-6.5, -6.5, 116.0), (-11.5, -10.5, 120.5), (-11.0, -13.5, 126.0), (-6.8, -12.2, 125.0), 2.8),
        ((0.0, -8.0, 117.0), (0.0, -14.0, 122.5), (-3.0, -16.0, 127.8), (1.8, -14.8, 127.0), 2.9),
        ((6.5, -6.5, 116.0), (11.5, -10.5, 120.5), (12.0, -13.5, 125.5), (7.8, -12.5, 124.5), 2.8),
        ((-5.5, -8.0, 110.5), (-9.5, -12.0, 109.5), (-11.5, -12.8, 114.0), (-8.0, -11.8, 113.8), 2.6),
        ((5.5, -8.0, 110.5), (9.5, -12.0, 109.5), (11.5, -12.8, 114.0), (8.0, -11.8, 113.8), 2.6),
    ]
    for p0, p1, p2, p3, r_tip in locks:
        pts = bezier(p0, p1, p2, p3, n=11)
        rads = np.linspace(3.5, r_tip * 0.85, len(pts))
        add_sweep(pts, rads, k=1.7)
        add_ellipsoid(p3, (r_tip, r_tip, r_tip), k=1.3)
        # Дополнительный пушистый клубок на середине пряди — эффект кипящего облака
        mid = pts[5]
        add_ellipsoid(mid, (r_tip * 1.02, r_tip * 0.95, r_tip * 1.08), k=1.5)

    # Фирменная спираль Gear 5 по центру чёлки — смотрит вперёд
    spiral = []
    for t in np.linspace(0.0, 1.0, 16):
        ang = -0.4 + t * 1.8 * 2.0 * math.pi
        rr = 3.1 * (1.0 - 0.68 * t)
        spiral.append((-0.8 + rr * math.cos(ang), 10.4 - 0.6 * t, 119.8 + rr * math.sin(ang)))
    add_sweep(spiral, np.linspace(1.55, 1.1, len(spiral)), k=0.55)

    # Боковые облачные спирали у висков — усиливают сходство с клубами пара Gear 5
    for sgn in (-1.0, 1.0):
        sp = []
        for t in np.linspace(0.0, 1.0, 14):
            ang = sgn * (0.3 + t * 1.7 * 2.0 * math.pi)
            rr = 3.4 * (1.0 - 0.62 * t)
            sp.append((sgn * 12.2 + rr * math.cos(ang) * 0.85, 4.2 - 0.8 * t, 118.2 + rr * math.sin(ang)))
        add_sweep(sp, np.linspace(1.75, 1.2, len(sp)), k=0.7)



def build_cloud_scarf():
    ctrl = [
        (-29.5, -14.5, 99.5),
        (-31.5, -9.5, 92.5),
        (-26.5, -2.5, 88.2),
        (-17.0, -0.5, 88.0),
        (-8.5, -4.5, 89.2),
        (0.0, -5.8, 89.8),
        (8.5, -4.5, 89.2),
        (17.0, -0.5, 88.0),
        (26.5, -3.0, 89.0),
        (31.5, -10.0, 95.5),
        (28.5, -15.5, 103.0),
    ]
    pts = catmull_rom(ctrl, samples_per_seg=7)
    n = len(pts)
    t = np.linspace(0.0, 1.0, n)
    base_r = 3.0 + 1.0 * np.sin(t * 10.0 * math.pi) ** 2
    add_sweep(pts, base_r, k=1.6)
    for idx in range(3, n - 3, 5):
        c = pts[idx]
        rr = 3.2 + 0.7 * math.sin(idx * 1.7)
        add_ellipsoid(c + np.array([0.0, -0.4, 0.8]), (rr * 1.1, rr, rr), k=1.6)

    # Крупные кучевые облака на концах + спираль спереди (силуэт клуба пара, а не руки)
    for end, sgn in ((np.array(ctrl[0]), -1.0), (np.array(ctrl[-1]), 1.0)):
        for off, r in (((0, 0, 0), 4.4), ((sgn * 2.8, 0.8, 2.6), 3.7), ((-sgn * 1.6, 1.8, 3.2), 3.4), ((sgn * 1.2, -1.5, -2.8), 3.5)):
            add_ellipsoid(end + np.array(off), (r, r, r), k=1.8)
        sp = []
        for tt in np.linspace(0.0, 1.0, 14):
            ang = sgn * (tt * 1.75 * 2.0 * math.pi)
            rr = 3.2 * (1.0 - 0.62 * tt)
            sp.append(end + np.array([rr * math.cos(ang) * sgn, 3.6, 2.0 + rr * math.sin(ang)]))
        add_sweep(sp, np.linspace(1.6, 1.1, len(sp)), k=0.6)

def build_straw_hat():
    tilt = 22.0
    add_ellipsoid((0.0, -9.8, 74.5), (11.8, 2.0, 11.8), k=0.6, rot_x_deg=tilt)
    add_ellipsoid((0.0, -12.2, 76.0), (6.6, 4.6, 6.6), k=0.9, rot_x_deg=tilt)
    add_torus((0.0, -11.8, 75.6), 6.35, 0.95, k=0.35, scale_xy=(1.0, 1.0), tilt_x_deg=90.0 + tilt)
    # Бортик полей шляпы — тонкий кант по краю
    add_torus((0.0, -9.8, 74.5), 11.1, 0.75, k=0.3, tilt_x_deg=90.0 + tilt)


def build_head_tilted():
    global ACTIVE_XFORM
    ACTIVE_XFORM = ((0.0, 0.0, 95.0), 7.0)
    try:
        build_head()
    finally:
        ACTIVE_XFORM = None


def build_hair_tilted():
    global ACTIVE_XFORM
    ACTIVE_XFORM = ((0.0, 0.0, 95.0), 7.0)
    try:
        build_gear5_hair()
    finally:
        ACTIVE_XFORM = None


# ---------------------------------------------------------------------------
# Экспорт сетки
# ---------------------------------------------------------------------------
def export_stl(out_path: Path):
    print(f"Marching cubes на сетке {NX}×{NY}×{NZ} ({NX * NY * NZ / 1e6:.1f} млн вокселей)…")
    t0 = time.time()
    verts_zyx, faces, _, _ = marching_cubes(-FIELD, level=0.0, spacing=(VOXEL_MM, VOXEL_MM, VOXEL_MM))
    verts = np.empty_like(verts_zyx)
    verts[:, 0] = verts_zyx[:, 2] + X0
    verts[:, 1] = verts_zyx[:, 1] + Y0
    verts[:, 2] = verts_zyx[:, 0] + Z0
    print(f"  исходная сетка: {len(faces):,} треугольников ({time.time() - t0:.1f} с)")

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    # Оставляем только основной связный компонент (убираем возможные микро-островки < 1 мм³)
    parts = mesh.split(only_watertight=False)
    if len(parts) > 1:
        parts.sort(key=lambda m: m.volume, reverse=True)
        main = parts[0]
        stray = [p for p in parts[1:] if p.volume > 1.0]
        for sp in stray:
            print(f"  ! отдельный фрагмент {sp.volume:.2f} мм³ в {sp.bounds.round(1).tolist()} — удалён")
        print(f"  компонентов: {len(parts)} -> основное тело {main.volume / 1000:.2f} см³")
        mesh = main

    # Сглаживание Таубина убирает «воксельную лесенку» без усадки объёма
    trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=-0.53, iterations=8)
    if mesh.volume < 0:
        mesh.invert()

    # Упрощение с сохранением формы — подбираем агрессивность так, чтобы сетка осталась 100% замкнутой
    if len(mesh.faces) > TARGET_TRIANGLES:
        ratio = TARGET_TRIANGLES / len(mesh.faces)
        src_v = np.asarray(mesh.vertices, dtype=np.float32)
        src_f = np.asarray(mesh.faces, dtype=np.int32)
        for agg in (3.0, 2.0, 1.0, 0.5):
            v_s, f_s = fast_simplification.simplify(src_v, src_f, target_reduction=1.0 - ratio, agg=agg)
            cand = trimesh.Trimesh(vertices=v_s, faces=f_s, process=True)
            cand.update_faces(cand.nondegenerate_faces())
            cand.merge_vertices()
            trimesh.repair.fill_holes(cand)
            if cand.is_watertight:
                mesh = cand
                print(f"  упрощение agg={agg}: {len(mesh.faces):,} треугольников, watertight=True")
                break
        else:
            print("  ! упрощение пропущено ради 100% замкнутости исходной сетки")

    # Строго на стол Z = 0
    mesh.vertices[:, 2] -= mesh.bounds[0, 2]
    if mesh.volume < 0:
        mesh.invert()
    mesh.export(out_path, file_type="stl")

    ext = mesh.extents
    print(f"Сохранено: {out_path}")
    print(f"  треугольников: {len(mesh.faces):,}")
    print(f"  watertight: {mesh.is_watertight} | winding: {mesh.is_winding_consistent}")
    print(f"  габариты (мм): X={ext[0]:.1f}, Y={ext[1]:.1f}, Z={ext[2]:.1f}")
    print(f"  объём: {mesh.volume / 1000.0:.1f} см³ | размер файла: {out_path.stat().st_size / (1024 * 1024):.2f} МБ")
    return mesh


def main():
    t_start = time.time()
    steps = [
        ("Подставка из облаков", build_base),
        ("Ноги и сандалии", build_legs_and_sandals),
        ("Шорты и пояс", build_shorts_and_sash),
        ("Торс и X-шрам", build_torso),
        ("Руки и кулаки", build_arms),
        ("Голова и смех (наклон +7°)", build_head_tilted),
        ("Облачные волосы Gear 5", build_hair_tilted),
        ("Парящий шарф-облако", build_cloud_scarf),
        ("Соломенная шляпа за спиной", build_straw_hat),
    ]
    for name, fn in steps:
        t0 = time.time()
        fn()
        print(f"[{time.time() - t0:5.1f} с] {name}")
    out = Path(__file__).resolve().parent / "luffy_gear5.stl"
    export_stl(out)
    print(f"Готово за {time.time() - t_start:.1f} с")


if __name__ == "__main__":
    main()
