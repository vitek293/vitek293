#!/usr/bin/env python3
"""
Луффи — Gear 5 (One Piece): сборная NO-AMS фигурка для FDM 3D-печати без покраски.

25 деталей по цветам пластика с D-образными штифтами против проворота (фаска на входе)
и конформными посадочными карманами с зазором 0.15–0.22 мм под суперклей:
  - белый: облачная подставка, шорты с меховыми манжетами, открытая рубашка с рукавами,
           волосы-пламя с завитком на лбу, кудрявые брови Ники, облако-хагоромо, зубы
  - телесный: ноги, руки с кулаками, торс, голова с шрамом под левым глазом
  - фиолетовый: сборчатый пояс с лентами + дьявольский фрукт со спиралями
  - жёлтый: соломенная шляпа с плетёными кольцами + шнурок-бантик на груди
  - красный: Х-шрам на груди + лента шляпы
  - чёрный/тёмный: смеющиеся глаза-полумесяцы `^ ^` + подложка полости рта
  - розовый: язык
  - коричневый: сандалии + стебель фрукта

Скрипт проверяет:
  1) замкнутость каждой детали (manifold3d + trimesh);
  2) ОТСУТСТВИЕ коллизий между всеми деталями в собранном виде (объём пересечений ~ 0);
  3) раскладывает детали по платформам 220×220 мм по цветам (один STL на цвет = одна печать).

Зависимости: pip install numpy scipy scikit-image trimesh manifold3d networkx pillow
Запуск:      python3 generate_noams.py
"""

from __future__ import annotations

import json
import math
import time
import zipfile
from pathlib import Path

import manifold3d as m3d
import numpy as np
import trimesh

from sdf_kit import (
    COLOR_RGB,
    FIT_GAP,
    KitPart,
    Sculpt,
    bezier,
    catmull_rom,
    d_peg,
    export_manifold_stl,
    frame_from_dir,
    intersect_volume,
    orient_on_bed,
    pack_color_plates,
    simplify_manifold,
    to_trimesh,
)

OUT_DIR = Path(__file__).resolve().parent
PARTS_DIR = OUT_DIR / "parts"
PLATES_DIR = OUT_DIR / "plates"

HEAD_PIVOT = (0.0, 0.8, 129.0)
HEAD_TILT_DEG = 8.0


def rot_head_pt(p):
    """Поворот точки из локальных координат головы в мировые (наклон назад +8°)."""
    a = math.radians(HEAD_TILT_DEG)
    ca, sa = math.cos(a), math.sin(a)
    x, y, z = p
    dy, dz = y - HEAD_PIVOT[1], z - HEAD_PIVOT[2]
    return np.array([x, HEAD_PIVOT[1] + ca * dy - sa * dz, HEAD_PIVOT[2] + sa * dy + ca * dz])


def head_dir(local_dir):
    a = math.radians(HEAD_TILT_DEG)
    ca, sa = math.cos(a), math.sin(a)
    x, y, z = local_dir
    return np.array([x, ca * y - sa * z, sa * y + ca * z])


def box_man(bmin, bmax):
    size = tuple(bmax[i] - bmin[i] for i in range(3))
    return m3d.Manifold.cube(size).translate(tuple(bmin))


def boss_cyl(base, direction, radius: float, length: float) -> m3d.Manifold:
    """Цилиндрическая втулка-босс от base вдоль direction (соединяет штифт с телом детали)."""
    r, u, d = frame_from_dir(direction)
    T = np.zeros((3, 4), dtype=np.float64)
    T[:, :3] = np.column_stack([r, u, d])
    T[:, 3] = np.asarray(base, dtype=np.float64) - d * 0.8
    return m3d.Manifold.cylinder(length + 0.8, radius, radius, 36).transform(T)


def halfspace_before(point, outward_dir, size=160.0) -> m3d.Manifold:
    """Сплошной бокс со стороны -outward_dir от плоскости через point (срез по манжете)."""
    r, u, d = frame_from_dir(outward_dir)
    T = np.zeros((3, 4), dtype=np.float64)
    T[:, :3] = np.column_stack([r, u, d])
    T[:, 3] = np.asarray(point, dtype=np.float64)
    return m3d.Manifold.cube((size, size, size)).translate((-size / 2.0, -size / 2.0, -size)).transform(T)


# ---------------------------------------------------------------------------
# 1. Ноги и сандалии
# ---------------------------------------------------------------------------
FOOT_SPECS = {
    "R": {"ankle": (-12.0, 4.0, 16.5), "knee": (-14.5, 6.5, 39.0), "hip": (-8.8, 1.4, 62.0), "yaw": 14.0},
    "L": {"ankle": (12.5, -2.0, 16.5), "knee": (14.5, 1.5, 39.5), "hip": (8.8, -0.6, 62.0), "yaw": -12.0},
}


def build_legs_raw(side: str) -> Sculpt:
    sp = FOOT_SPECS[side]
    sgn = -1.0 if side == "R" else 1.0
    ax, ay, az = sp["ankle"]
    sc = Sculpt((-24, -14, 10), (24, 16, 74), voxel=0.30)
    # Стопа (в сандалии)
    sc.ellipsoid((ax, ay + 1.6, 13.8), (4.4, 8.2, 3.0), k=1.0, rot_z=sp["yaw"])
    for ti in range(5):
        tx = ax + (ti - 2.0) * 1.55 * (1 if side == "L" else -1)
        ty = ay + 8.2 - 0.35 * abs(ti - 1.2)
        rr = 1.15 if ti in (0, 4) else 0.95
        sc.ellipsoid((tx, ty, 13.4), (rr, 1.5, 1.15), k=0.45)
    # Худощавая голень, икра, колено, бедро
    sc.cone((ax, ay, 15.5), sp["knee"], 3.1, 4.0, k=1.8)
    sc.ellipsoid((ax + sgn * 0.3, ay - 1.2, 24.0), (3.6, 4.0, 6.0), k=2.0)
    sc.ellipsoid((sp["knee"][0], sp["knee"][1] + 0.8, sp["knee"][2]), (4.0, 4.1, 4.0), k=2.0)
    sc.cone(sp["knee"], (sp["hip"][0], sp["hip"][1], 65.5), 4.3, 4.9, k=2.2)
    return sc


def build_sandals(legs_men: dict[str, m3d.Manifold], legs_dil: dict[str, m3d.Manifold]):
    parts = {}
    pegs = {}
    for side in ("R", "L"):
        sp = FOOT_SPECS[side]
        ax, ay, _ = sp["ankle"]
        sc = Sculpt((ax - 10, ay - 12, 3.5), (ax + 10, ay + 14, 19.0), voxel=0.25)
        # Подошва с плоским низом на Z = 9.0 и небольшим бортиком
        sc.ellipsoid((ax, ay + 1.5, 10.7), (5.6, 10.2, 2.0), k=0.5, rot_z=sp["yaw"])
        sc.clip_z_min(9.0, k=0.1)
        # Ремешки сандалии поверх подъёма (рельеф поверх стопы — не мешает посадке ноги)
        yaw = math.radians(sp["yaw"])
        dx, dy = math.cos(yaw), math.sin(yaw)
        # Концы V-ремешка уходят внутрь бортов подошвы (z=11.3), образуя единую дугу над подъёмом стопы
        strap_l = (ax - 5.0 * dx, ay + 2.2 - 5.0 * dy, 11.3)
        strap_r = (ax + 5.0 * dx, ay + 2.2 + 5.0 * dy, 11.3)
        mid_l = (ax - 4.5 * dx + 0.4 * dy, ay + 4.2 - 4.5 * dy, 15.6)
        mid_r = (ax + 4.5 * dx + 0.4 * dy, ay + 4.2 + 4.5 * dy, 15.6)
        apex = (ax + 0.4 * dy, ay + 6.4, 17.8)
        sc.cone(strap_l, mid_l, 1.15, 1.10, k=0.6)
        sc.cone(mid_l, apex, 1.10, 1.05, k=0.6)
        sc.cone(strap_r, mid_r, 1.15, 1.10, k=0.6)
        sc.cone(mid_r, apex, 1.10, 1.05, k=0.6)
        # Перемычка между пальцами вниз в подошву — классическая вьетнамка Луффи
        toe_post = (ax + 0.4 * dy - 0.7 * dx, ay + 8.6 - 0.7 * dy, 11.2)
        sc.cone(apex, toe_post, 0.95, 0.95, k=0.5)
        raw = sc.to_manifold()
        # Углубление под стопу + зазор 0.20 мм; ремешки остаются только там, где выше стопы + 0.5 мм
        sole = raw - legs_dil[side]
        # Под штифт в подставку — плоское основание подошвы Z = 9.0
        peg = d_peg((ax, ay + 0.5, 9.4), (0.0, 0.0, -1.0), radius=2.6, length=4.8)
        sole = sole + peg
        pegs[side] = peg
        parts[side] = sole
    return parts, pegs


# ---------------------------------------------------------------------------
# 2. Шорты с меховыми манжетами и пояс с лентами
# ---------------------------------------------------------------------------
def build_shorts_raw() -> Sculpt:
    sc = Sculpt((-22, -14, 55), (22, 14, 90), voxel=0.30)
    sc.ellipsoid((0.0, 0.4, 76.5), (14.4, 10.4, 11.5), k=2.5)
    for side, sgn in (("R", -1.0), ("L", 1.0)):
        hip = FOOT_SPECS[side]["hip"]
        # Пышная штанина до колена
        cuff_c = (sgn * 12.2, hip[1] + 0.8, 61.0)
        sc.cone((sgn * 7.5, hip[1], 76.0), cuff_c, 8.6, 8.8, k=2.2)
        # Меховой ворс манжеты — венец мелких округлых пушинок по краю штанины
        axis = np.asarray(cuff_c) - np.asarray((sgn * 7.5, hip[1], 76.0))
        r_vec, u_vec, d_vec = frame_from_dir(axis)
        for i in range(20):
            ang = 2.0 * math.pi * i / 20.0
            rr = 8.4 + 0.3 * math.sin(i * 1.9)
            p = np.asarray(cuff_c) + d_vec * (0.9 + 0.4 * math.cos(i * 2.3)) + (r_vec * math.cos(ang) + u_vec * math.sin(ang)) * rr
            br = 1.9 + 0.4 * math.sin(i * 2.7)
            sc.ellipsoid(tuple(p), (br, br, br), k=1.15)
        for i in range(16):
            ang = 2.0 * math.pi * (i + 0.5) / 16.0
            p = np.asarray(cuff_c) - d_vec * 1.1 + (r_vec * math.cos(ang) + u_vec * math.sin(ang)) * 8.5
            br = 1.55 + 0.25 * math.cos(i * 3.1)
            sc.ellipsoid(tuple(p), (br, br, br), k=1.1)
        # Внутренний канал штанины (чтобы бедро со штифтом входило снизу на 8 мм)
    # Верхний срез пояса шорт на Z = 86.0 выполняется плоским боксом при сборке детали
    return sc


def build_sash_raw() -> Sculpt:
    sc = Sculpt((-26, -14, 60), (30, 14, 94), voxel=0.30)
    # Сборчатый фиолетовый пояс — 5 мягких складок вокруг талии
    for i, z in enumerate((83.6, 85.0, 86.4, 87.8, 89.2)):
        rx = 14.3 - 0.12 * abs(i - 2)
        ry = 10.7 - 0.10 * abs(i - 2)
        sc.ellipsoid((0.0, 0.4, z), (rx, ry, 1.45), k=0.8)
    # Узел на левом бедре (+X)
    sc.ellipsoid((13.6, 4.2, 86.4), (3.2, 2.8, 3.0), k=0.9)
    sc.ellipsoid((14.8, 2.2, 88.0), (2.4, 1.8, 2.0), k=0.8)
    # Две развевающиеся плоские ленты пояса
    tail1 = bezier((14.0, 4.5, 85.5), (22.0, 5.0, 80.0), (17.0, 2.0, 71.0), (25.5, -1.5, 64.0), n=14)
    tail2 = bezier((14.2, 3.5, 86.5), (21.0, -1.0, 82.0), (24.0, -5.0, 75.0), (21.0, -7.5, 68.5), n=14)
    for pts, phase in ((tail1, 0.0), (tail2, 1.3)):
        n = len(pts)
        hw = 2.1 + 0.35 * np.sin(np.linspace(0, 3 * math.pi, n) + phase)
        sc.ribbon(pts, hw, np.full(n, 0.95), k=0.8, normal_hint=(0.0, 1.0, 0.0))
    return sc


# ---------------------------------------------------------------------------
# 3. Торс, Х-шрам и шнурок шляпы
# ---------------------------------------------------------------------------
def chest_y(x: float, z: float) -> float:
    t = 1.0 - (x / 14.5) ** 2 - ((z - 112.0) / 13.0) ** 2
    return 0.5 + 8.8 * math.sqrt(max(0.06, t))


def build_torso_raw() -> Sculpt:
    sc = Sculpt((-20, -13, 83), (20, 13, 133), voxel=0.30)
    sc.ellipsoid((0.0, 0.4, 89.5), (12.2, 8.9, 6.5), k=2.0)
    sc.ellipsoid((0.0, 0.4, 97.0), (11.2, 7.9, 10.0), k=2.5)
    sc.ellipsoid((0.0, 0.5, 112.0), (14.5, 8.8, 13.0), k=3.0)
    for sgn in (-1.0, 1.0):
        sc.ellipsoid((sgn * 5.6, 6.0, 114.2), (6.0, 2.9, 4.4), k=2.2)
        sc.ellipsoid((sgn * 13.2, 0.0, 121.0), (4.9, 5.0, 5.2), k=2.5)
        sc.cone((sgn * 1.4, 6.8, 121.0), (sgn * 10.0, 4.4, 121.8), 0.85, 0.85, k=1.4)
        for z_ab in (105.5, 101.2, 97.2):
            sc.ellipsoid((sgn * 2.3, 7.6, z_ab), (2.1, 1.3, 1.8), k=1.4)
    # Шея и трапеции + плоское кольцо стыка головы на Z = 129.0
    sc.cone((0.0, -0.2, 119.0), (0.0, 0.8, 129.2), 5.0, 5.0, k=2.0)
    for sgn in (-1.0, 1.0):
        sc.cone((sgn * 9.0, -1.5, 122.0), (0.0, -0.5, 126.5), 2.8, 3.2, k=2.5)
    # Пупок
    sc.ellipsoid((0.0, 8.1, 94.8), (0.6, 0.7, 0.75), k=0.25, op="sub")
    return sc


def build_scar_raw() -> Sculpt:
    sc = Sculpt((-11, 2.0, 103), (11, 12.0, 122), voxel=0.22)
    for (xa, za), (xb, zb) in (((-7.2, 118.5), (6.6, 107.2)), ((7.2, 118.5), (-6.6, 107.2))):
        pts = []
        for t in np.linspace(0.0, 1.0, 9):
            x = xa + (xb - xa) * t
            z = za + (zb - za) * t
            pts.append((x, chest_y(x, z) - 0.65, z))
        sc.sweep(pts, np.full(len(pts), 1.25), k=0.35)
        # Поперечные швы ожогового шрама
        for t in (0.18, 0.36, 0.64, 0.82):
            x = xa + (xb - xa) * t
            z = za + (zb - za) * t
            y = chest_y(x, z) + 0.15
            dx, dz = -(zb - za), (xb - xa)
            L = math.hypot(dx, dz)
            dx, dz = dx / L * 1.05, dz / L * 1.05
            sc.cone((x - dx, y - 0.5, z - dz), (x + dx, y - 0.5, z + dz), 0.55, 0.55, k=0.2)
    return sc


def build_cord_bow_raw() -> Sculpt:
    sc = Sculpt((-8, -2, 120), (8, 9, 131), voxel=0.22)
    # Шнурок вокруг передней части шеи + узелок-бантик на груди (из кадра с хохотом)
    pts = catmull_rom([(-4.8, -1.2, 128.2), (-4.9, 3.2, 126.4), (0.0, 5.8, 124.8), (4.9, 3.2, 126.4), (4.8, -1.2, 128.2)], samples=5)
    sc.sweep(pts, np.full(len(pts), 0.95), k=0.4)
    sc.ellipsoid((0.0, 6.4, 124.7), (1.1, 0.95, 1.1), k=0.35)
    sc.ellipsoid((-2.1, 6.1, 125.0), (1.75, 0.8, 1.1), k=0.35, rot_z=18.0)
    sc.ellipsoid((2.1, 6.1, 125.0), (1.75, 0.8, 1.1), k=0.35, rot_z=-18.0)
    sc.cone((-0.4, 6.1, 124.2), (-1.4, 6.2, 121.8), 0.55, 0.45, k=0.25)
    sc.cone((0.4, 6.1, 124.2), (1.6, 6.0, 122.0), 0.55, 0.45, k=0.25)
    return sc


# ---------------------------------------------------------------------------
# 4. Открытая белая рубашка с рукавами и руки
# ---------------------------------------------------------------------------
ARM_AXES = {
    "R": {"shoulder": (-14.2, 0.0, 121.8), "elbow": (-22.5, -1.5, 113.5), "wrist": (-24.8, 3.5, 128.5), "fist": (-25.0, 5.2, 134.0)},
    "L": {"shoulder": (14.2, 0.0, 121.8), "elbow": (22.2, 4.5, 114.0), "wrist": (18.5, 14.5, 107.5), "fist": (17.5, 19.0, 106.2)},
}


def arm_joint_frame(side: str):
    sp = ARM_AXES[side]
    sh = np.asarray(sp["shoulder"], dtype=np.float64)
    el = np.asarray(sp["elbow"], dtype=np.float64)
    d = el - sh
    d /= np.linalg.norm(d)
    base = sh + d * 1.2
    return base, d


def build_shirt_raw() -> Sculpt:
    sc = Sculpt((-32, -16, 90), (32, 16, 132), voxel=0.30)
    # Корпус рубашки поверх торса (спинка, бока, плечи, воротник)
    sc.ellipsoid((0.0, -0.2, 110.5), (16.2, 11.2, 18.2), k=1.5)
    # Передняя драпировка ткани поверх грудных мышц и ключиц — рубашка не прорезается торсом
    sc.ellipsoid((0.0, 2.0, 115.5), (15.2, 10.6, 11.5), k=1.8)
    sc.ellipsoid((0.0, -1.2, 98.5), (14.8, 9.6, 6.5), k=1.5)
    sc.ellipsoid((0.0, -2.0, 124.5), (9.0, 7.5, 5.0), k=1.5)
    for side in ("R", "L"):
        sp = ARM_AXES[side]
        sh, el = sp["shoulder"], sp["elbow"]
        sc.ellipsoid(sh, (6.2, 6.2, 6.2), k=1.8)
        # Рукав 3/4 с расклешённой манжетой у локтя
        d = np.asarray(el) - np.asarray(sh)
        u = d / np.linalg.norm(d)
        cuff_in = np.asarray(el) - u * 3.2
        cuff_out = np.asarray(el) + u * 0.6
        sc.cone(sh, tuple(cuff_in), 6.1, 5.7, k=1.6)
        sc.cone(tuple(cuff_in), tuple(cuff_out), 6.1, 7.1, k=0.7)
        # Неровный рваный край манжеты — 5 зубцов вокруг
        rv, uv, dv = frame_from_dir(u)
        for k_i in range(5):
            ang = k_i * 2.0 * math.pi / 5.0
            p = cuff_out + (rv * math.cos(ang) + uv * math.sin(ang)) * 5.6 + u * (0.7 if k_i % 2 == 0 else -0.3)
            sc.cone(tuple(cuff_in + (rv * math.cos(ang) + uv * math.sin(ang)) * 5.2), tuple(p), 1.6, 1.1, k=0.8)
    # Отвороты/лацканы вдоль раскрытой груди
    for sgn in (-1.0, 1.0):
        lapel = bezier((sgn * 4.8, 5.6, 126.5), (sgn * 10.5, 8.6, 118.0), (sgn * 11.8, 8.2, 106.0), (sgn * 13.2, 6.0, 94.8), n=6)
        sc.ribbon(lapel, np.full(len(lapel), 2.1), np.full(len(lapel), 1.25), k=2.6, normal_hint=(1.0, 0.0, 0.0))
        # Пуговицы-овалки на отвороте (рельеф)
        sc.ellipsoid((sgn * 11.2, 9.2, 112.5), (0.9, 0.55, 1.35), k=0.3)
    return sc


def sculpt_fist(sc: Sculpt, center, face_dir, up_dir, size=1.0):
    c = np.asarray(center, dtype=np.float64)
    f = np.asarray(face_dir, dtype=np.float64)
    f /= np.linalg.norm(f)
    u = np.asarray(up_dir, dtype=np.float64)
    u = u - f * np.dot(u, f)
    u /= np.linalg.norm(u)
    r = np.cross(u, f)
    sc.ellipsoid(tuple(c), (4.2 * size, 3.9 * size, 4.1 * size), k=1.0)
    for i in range(4):
        off = (i - 1.5) * 1.85 * size
        kp = c + r * off + f * (2.9 * size) + u * (1.2 * size)
        fp = c + r * off + f * (2.7 * size) - u * (1.3 * size)
        sc.ellipsoid(tuple(kp), (1.2 * size, 1.35 * size, 1.45 * size), k=0.5)
        sc.ellipsoid(tuple(fp), (1.1 * size, 1.15 * size, 1.55 * size), k=0.5)
        # Бороздка между пальцами
        if i < 3:
            gp = c + r * (off + 0.92 * size) + f * (3.6 * size) - u * (0.2 * size)
            sc.cone(tuple(gp + u * 1.6 * size), tuple(gp - u * 1.6 * size), 0.32 * size, 0.32 * size, k=0.1, op="sub")
    t0 = c - r * (3.3 * size) + f * (1.1 * size) + u * (0.9 * size)
    t1 = c - r * (1.7 * size) + f * (3.3 * size) - u * (0.5 * size)
    sc.cone(tuple(t0), tuple(t1), 1.55 * size, 1.3 * size, k=0.65)


def build_arm_parts(side: str) -> tuple[Sculpt, Sculpt]:
    """Отдельно плечо (внутри рукава) и предплечье с локтевым шаром и кулаком — сгиб не обрезается."""
    sp = ARM_AXES[side]
    sh = np.asarray(sp["shoulder"], dtype=np.float64)
    el = np.asarray(sp["elbow"], dtype=np.float64)
    wr = np.asarray(sp["wrist"], dtype=np.float64)
    sc_up = Sculpt((-34, -10, 100), (30, 28, 142), voxel=0.28)
    u_sh = (el - sh) / np.linalg.norm(el - sh)
    start = sh + u_sh * 1.5
    sc_up.cone(tuple(start), tuple(el), 4.0, 3.6, k=1.2)

    sc_fore = Sculpt((-34, -10, 100), (30, 28, 142), voxel=0.28)
    sc_fore.ellipsoid(tuple(el), (3.6, 3.6, 3.6), k=0.8)
    sc_fore.cone(tuple(el), tuple(wr), 3.7, 3.0, k=1.8)
    mid_fore = (el + wr) * 0.5
    sc_fore.ellipsoid(tuple(mid_fore), (3.9, 3.9, 4.6), k=2.0)
    sc_fore.cone(tuple(wr), sp["fist"], 3.0, 3.2, k=1.2)
    if side == "R":
        sculpt_fist(sc_fore, sp["fist"], face_dir=(-0.25, 0.85, 0.45), up_dir=(0.0, 0.35, 1.0), size=1.02)
    else:
        sculpt_fist(sc_fore, sp["fist"], face_dir=(-0.15, 1.0, -0.1), up_dir=(0.0, 0.0, 1.0), size=1.05)
    return sc_up, sc_fore


def build_arm_raw(side: str) -> Sculpt:
    up, fore = build_arm_parts(side)
    up.f = np.minimum(up.f, fore.f)
    return up


# ---------------------------------------------------------------------------
# 5. Голова хохочущего Ники: рот, зубы, язык, глаза `^ ^`, кудрявые брови
# ---------------------------------------------------------------------------
def build_head_set():
    # --- 5a. Основа головы из кожи (в локальных координатах с наклоном +8°)
    sc_head = Sculpt((-18, -15, 127), (18, 18, 170), voxel=0.28)
    sc_head.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    sc_head.ellipsoid((0.0, 1.4, 150.0), (12.6, 11.6, 13.6), k=2.0)
    sc_head.ellipsoid((0.0, 3.2, 140.8), (9.9, 9.5, 8.8), k=2.6)
    sc_head.ellipsoid((0.0, 5.8, 135.8), (5.4, 4.2, 3.8), k=2.0)
    for sgn in (-1.0, 1.0):
        sc_head.ellipsoid((sgn * 7.6, 7.4, 143.0), (4.6, 4.2, 4.6), k=2.4)  # скулы
        sc_head.ellipsoid((sgn * 12.4, 1.0, 146.5), (2.0, 3.0, 3.8), k=0.8)  # ухо
        sc_head.ellipsoid((sgn * 13.2, 1.4, 146.5), (0.9, 1.5, 2.0), k=0.3, op="sub")
    sc_head.ellipsoid((0.0, 12.5, 146.0), (1.45, 1.75, 1.75), k=0.8)  # нос-пуговка
    # Шрам под левым глазом (+X) — прорезь и 3 стежка
    sc_head.cone((5.1, 11.3, 143.2), (5.1, 10.9, 139.6), 0.5, 0.5, k=0.15, op="sub")
    for zs in (142.4, 141.4, 140.4):
        sc_head.cone((3.8, 11.35, zs), (6.4, 11.1, zs), 0.42, 0.42, k=0.15, op="sub")
    # Нижняя губа под ртом — мягкая дуга
    lip = [(x, 10.6 - 0.6 * (x / 6.5) ** 2, 134.4 + 1.0 * (x / 6.5) ** 2) for x in np.linspace(-6.0, 6.0, 9)]
    sc_head.sweep(lip, np.full(len(lip), 0.85), k=0.8)
    head_raw = sc_head.to_manifold()

    # --- 5b. Полость огромного смеха + тёмная вставка задней стенки рта
    sc_mouth = Sculpt((-13, 3.0, 132), (13, 16.0, 147), voxel=0.24)
    sc_mouth.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    sc_mouth.ellipsoid((0.0, 10.4, 139.4), (9.7, 5.4, 4.7), k=0.55)
    for sgn in (-1.0, 1.0):
        sc_mouth.cone((sgn * 7.2, 9.2, 140.8), (sgn * 9.8, 7.4, 143.4), 1.75, 1.45, k=0.5)
    mouth_exact = sc_mouth.to_manifold()
    mouth_cutter = sc_mouth.to_manifold(dilate=0.15)

    # --- 5c. Зубы: широкая верхняя дуга с загибом у уголков + нижний полумесяц под языком
    sc_tu = Sculpt((-11, 4.0, 139), (11, 14.0, 146), voxel=0.22)
    sc_tu.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    upper_pts = []
    for i in range(11):
        x = (i - 5) * 1.68
        u = x / 8.6
        z = 141.3 + 1.9 * u * u
        y = 9.9 - 1.6 * u * u
        upper_pts.append((x, y - 1.0, z))
        sc_tu.ellipsoid((x, y, z), (0.92, 1.9, 1.25 if abs(i - 5) < 4 else 1.4), k=0.30, rot_z=-x * 2.5)
    sc_tu.sweep(upper_pts, np.full(len(upper_pts), 1.0), k=0.35)
    teeth_upper_raw = sc_tu.to_manifold()

    sc_tl = Sculpt((-8, 4.0, 133), (8, 13.0, 138.5), voxel=0.22)
    sc_tl.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    lower_pts = []
    for i in range(7):
        x = (i - 3) * 1.65
        u = x / 5.2
        z = 135.3 + 0.85 * u * u
        y = 8.9 - 0.8 * u * u
        lower_pts.append((x, y - 0.8, z))
        sc_tl.ellipsoid((x, y, z), (0.88, 1.6, 0.85), k=0.30)
    sc_tl.sweep(lower_pts, np.full(len(lower_pts), 0.8), k=0.35)
    teeth_lower_raw = sc_tl.to_manifold()
    teeth_raw = teeth_upper_raw + teeth_lower_raw
    teeth_cutter = sc_tu.to_manifold(dilate=0.15) + sc_tl.to_manifold(dilate=0.15)

    # --- 5d. Розовый купол языка внизу рта
    sc_tongue = Sculpt((-8, 4.0, 133), (8, 13.0, 142), voxel=0.22)
    sc_tongue.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    sc_tongue.ellipsoid((0.0, 7.9, 137.2), (6.2, 3.1, 2.6), k=0.6)
    # Бороздка посередине языка
    sc_tongue.cone((0.0, 10.6, 138.0), (0.0, 10.2, 139.2), 0.28, 0.28, k=0.1, op="sub")
    tongue_raw = sc_tongue.to_manifold()
    tongue_cutter = sc_tongue.to_manifold(dilate=0.15)

    # Собираем ротовой узел без единого пересечения:
    # тёмная подложка занимает глубокую часть полости (до локального Y = 8.4 вдоль наклонённой оси)
    back_clip = box_man((-20, -20, 120), (20, rot_head_pt((0, 8.3, 139.4))[1], 155))
    mouth_dark = (mouth_exact ^ back_clip) - teeth_cutter - tongue_cutter
    tongue = tongue_raw - teeth_cutter
    head = head_raw - mouth_cutter - teeth_cutter - tongue_cutter

    # --- 5e. Смеющиеся глаза-полумесяцы `^ ^` (чёрные вставки в конформные пазы)
    sc_eyes = Sculpt((-12, 7.0, 143), (12, 15.0, 152), voxel=0.20)
    sc_eyes.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    for sgn in (-1.0, 1.0):
        ex = sgn * 5.1
        pts = bezier((ex - 3.5, 10.6, 146.2), (ex - 1.5, 12.4, 148.7), (ex + 1.5, 12.4, 148.7), (ex + 3.5, 10.6, 146.2), n=10)
        # Толще в центре дуги, тоньше к кончикам — аниме-полумесяц смеха
        rads = 0.45 + 0.85 * np.sin(np.linspace(0.0, math.pi, len(pts)))
        sc_eyes.sweep(pts, rads, k=0.35)
    # Обрезаем вставки по поверхности лица: оставляем только слой у кожи (глубина ~1.3 мм)
    eyes_all = sc_eyes.to_manifold() ^ sc_head.to_manifold(dilate=0.35)
    eye_L = eyes_all ^ box_man((0.2, -30, 100), (30, 30, 200))
    eye_R = eyes_all ^ box_man((-30, -30, 100), (-0.2, 30, 200))
    head_core = sc_head.to_manifold(dilate=-2.2)
    eyes_cutter = sc_eyes.to_manifold(dilate=0.15) - head_core
    head = head - eyes_cutter

    # --- 5f. Кудрявые белые брови Ники (завитки-запятые над глазами)
    sc_brows = Sculpt((-12, 6.0, 149), (12, 14.0, 156), voxel=0.20)
    sc_brows.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    for sgn in (-1.0, 1.0):
        ex = sgn * 5.0
        pts = bezier(
            (ex - sgn * 3.2, 11.1, 150.6),
            (ex - sgn * 0.8, 12.0, 153.1),
            (ex + sgn * 2.8, 10.8, 153.2),
            (ex + sgn * 2.4, 10.6, 151.6),
            n=10,
        )
        rads = np.linspace(0.95, 0.60, len(pts))
        sc_brows.sweep(pts, rads, k=0.3)
        sc_brows.ellipsoid(pts[-1], (0.72, 0.72, 0.72), k=0.25)
    brows_all = sc_brows.to_manifold() ^ sc_head.to_manifold(dilate=0.45)
    brow_L = brows_all ^ box_man((0.2, -30, 100), (30, 30, 200))
    brow_R = brows_all ^ box_man((-30, -30, 100), (-0.2, 30, 200))
    brows_cutter = sc_brows.to_manifold(dilate=0.15) - head_core
    head = head - brows_cutter

    # Плоское основание шеи головы на мировой Z = 129.05 + паз под шейный штифт торса
    neck_fill = m3d.Manifold.cylinder(4.2, 4.85, 4.6, 40).translate((HEAD_PIVOT[0], HEAD_PIVOT[1], 129.05))
    head = (head + neck_fill) - box_man((-30, -30, 110), (30, 30, 129.05))
    return {
        "head": head,
        "mouth_dark": mouth_dark,
        "tongue": tongue,
        "teeth_upper": teeth_upper_raw,
        "teeth_lower": teeth_lower_raw,
        "eye_L": eye_L,
        "eye_R": eye_R,
        "brow_L": brow_L,
        "brow_R": brow_R,
        "head_sculpt": sc_head,
    }


# ---------------------------------------------------------------------------
# 6. Белые волосы-пламя Gear 5 со спиральным завитком на лбу
# ---------------------------------------------------------------------------
def build_hair_raw() -> Sculpt:
    sc = Sculpt((-23, -20, 144), (23, 18, 180), voxel=0.30)
    sc.xform = (HEAD_PIVOT, HEAD_TILT_DEG)
    sc.ellipsoid((0.0, 0.0, 157.0), (14.0, 12.8, 10.8), k=2.0)
    # Зигзаг вдовьего пика на лбу (из крупного кадра аниме)
    for bx, tip_z, y_f in ((-8.5, 152.5, 8.8), (-4.2, 151.8, 10.6), (0.0, 150.8, 11.4), (4.2, 152.2, 10.6), (8.5, 152.8, 8.8)):
        sc.cone((bx * 0.9, y_f - 2.5, 157.5), (bx, y_f, tip_z), 3.2, 1.6, k=1.4)
    # Пряди-пламя с закрученными кончиками
    locks = [
        ((-8.0, 6.5, 157.0), (-12.5, 9.5, 162.5), (-10.5, 11.0, 168.0), (-6.5, 9.8, 166.8), 2.4),
        ((-3.0, 8.2, 158.0), (-4.8, 11.2, 164.5), (-1.0, 12.0, 170.2), (2.8, 10.2, 168.4), 2.5),
        ((3.0, 8.2, 158.0), (6.2, 11.0, 164.0), (10.0, 10.8, 168.5), (7.2, 9.2, 167.2), 2.4),
        ((8.0, 6.5, 157.0), (12.8, 9.0, 162.0), (14.5, 8.2, 166.8), (10.8, 7.0, 166.0), 2.4),
        ((-6.0, 1.0, 162.0), (-10.5, 2.0, 169.0), (-8.5, 3.5, 175.5), (-4.2, 2.8, 174.0), 2.7),
        ((0.0, 0.5, 163.0), (2.0, 1.5, 170.5), (4.5, 0.0, 177.2), (0.8, -1.5, 176.2), 2.8),
        ((5.5, 0.2, 162.0), (10.0, 0.0, 168.5), (11.0, -2.5, 174.2), (6.5, -3.0, 173.2), 2.7),
        ((-12.0, 2.5, 156.5), (-18.0, 4.5, 160.5), (-19.5, 3.0, 166.5), (-15.2, 1.2, 165.5), 2.6),
        ((12.0, 2.5, 156.5), (18.0, 4.5, 160.5), (19.5, 3.0, 166.5), (15.2, 1.2, 165.5), 2.6),
        ((-12.6, -1.5, 152.5), (-18.2, -2.5, 154.0), (-18.8, -5.0, 159.0), (-14.8, -5.8, 158.2), 2.5),
        ((12.6, -1.5, 152.5), (18.2, -2.5, 154.0), (18.8, -5.0, 159.0), (14.8, -5.8, 158.2), 2.5),
        ((-8.0, -7.0, 158.0), (-13.5, -11.5, 163.0), (-13.0, -14.5, 169.0), (-8.0, -13.0, 168.0), 2.8),
        ((0.0, -8.5, 159.0), (0.0, -15.0, 165.0), (-3.5, -17.0, 171.0), (2.0, -15.8, 170.2), 2.9),
        ((8.0, -7.0, 158.0), (13.5, -11.5, 163.0), (14.0, -14.5, 168.5), (9.2, -13.2, 167.5), 2.8),
        ((-7.5, -8.5, 150.0), (-11.5, -12.5, 149.0), (-13.5, -13.0, 153.5), (-10.0, -12.0, 153.2), 2.6),
        ((7.5, -8.5, 150.0), (11.5, -12.5, 149.0), (13.5, -13.0, 153.5), (10.0, -12.0, 153.2), 2.6),
    ]
    for p0, p1, p2, p3, rt in locks:
        pts = bezier(p0, p1, p2, p3, n=11)
        sc.sweep(pts, np.linspace(3.6, rt * 0.85, len(pts)), k=1.6)
        sc.ellipsoid(p3, (rt, rt, rt), k=1.2)
        sc.ellipsoid(tuple(pts[5]), (rt * 1.05, rt * 0.95, rt * 1.1), k=1.4)
    # Фирменная спираль `6` на лбу справа от центра (как в кадре хохота Ники)
    sc.scroll_xz((2.0, 12.3, 155.6), r_outer=3.1, turns=1.25, thick_y=1.4, tube=1.25, direction=-1.0, k=0.45, start_angle=math.radians(110))
    # Боковые спирали у висков
    for sgn in (-1.0, 1.0):
        sc.scroll_xz((sgn * 14.2, 4.5, 161.0), r_outer=3.6, turns=1.15, thick_y=1.8, tube=1.5, direction=sgn, k=0.6, start_angle=0.4)
    return sc


# ---------------------------------------------------------------------------
# 7. Облако-хагоромо со спиральными свитками и соломенная шляпа
# ---------------------------------------------------------------------------
HAGOROMO_PEGS = [((-5.5, -5.5, 125.0), (0.0, -1.0, 0.0), 2.2, 7.5), ((5.5, -5.5, 125.0), (0.0, -1.0, 0.0), 2.2, 7.5)]
HAT_PEG = ((0.0, -6.5, 107.5), (0.0, -1.0, 0.0), 2.6, 10.5)
# Рубашка разделена по центру спинки на R/L половины: боковые штифты в торс и штифты шва
# направлены строго вдоль X — обе половины надеваются одним прямым движением с боков без изгиба.
SHIRT_SIDE_PEGS = {
    "R": ((-9.5, -2.5, 113.0), (-1.0, 0.0, 0.0), 2.2, 6.0),
    "L": ((9.5, -2.5, 113.0), (1.0, 0.0, 0.0), 2.2, 6.0),
}
SHIRT_SEAM_PEGS = [
    ((-1.5, -8.55, 102.0), (1.0, 0.0, 0.0), 1.2, 3.4),
    ((-1.5, -8.85, 118.0), (1.0, 0.0, 0.0), 1.2, 3.4),
]


def build_hagoromo_raw() -> Sculpt:
    sc = Sculpt((-42, -22, 116), (42, 12, 148), voxel=0.30)
    ctrl = [
        (-31.0, -12.5, 134.0),
        (-32.5, -7.0, 128.5),
        (-25.5, -2.0, 125.2),
        (-16.5, -1.5, 125.8),
        (-8.0, -6.2, 126.2),
        (0.0, -8.2, 126.8),
        (8.0, -6.2, 126.2),
        (16.5, -1.5, 125.8),
        (25.5, -2.5, 126.2),
        (32.5, -7.5, 131.0),
        (30.5, -13.0, 137.5),
    ]
    pts = catmull_rom(ctrl, samples=6)
    n = len(pts)
    hw = 3.2 + 0.8 * np.sin(np.linspace(0.0, 9.0 * math.pi, n)) ** 2
    ht = np.full(n, 2.1)
    sc.ribbon(pts, hw, ht, k=1.3, normal_hint=(0.0, 1.0, 0.0))
    # Крупные спиральные свитки на концах — облака в стиле укиё-э, как в Gear 5
    sc.scroll_xz((-31.5, -12.5, 136.5), r_outer=7.2, turns=1.35, thick_y=2.1, tube=2.2, direction=1.0, k=0.9, start_angle=math.radians(-30))
    sc.scroll_xz((31.0, -13.0, 139.5), r_outer=7.6, turns=1.35, thick_y=2.1, tube=2.3, direction=-1.0, k=0.9, start_angle=math.radians(210))
    # Малые завитки над плечами
    sc.scroll_xz((-21.5, -2.5, 130.0), r_outer=4.2, turns=1.15, thick_y=1.9, tube=1.6, direction=-1.0, k=0.8, start_angle=math.radians(90))
    sc.scroll_xz((21.5, -2.5, 130.5), r_outer=4.4, turns=1.15, thick_y=1.9, tube=1.6, direction=1.0, k=0.8, start_angle=math.radians(90))
    return sc


HAT_CENTER = (0.0, -15.2, 106.5)
HAT_TILT = 28.0


def build_hat_raw() -> Sculpt:
    sc = Sculpt((-19, -28, 86), (19, -2, 126), voxel=0.28)
    # Поля и тулья (в локальном наклоне вокруг центра шляпы)
    sc.xform = (HAT_CENTER, HAT_TILT)
    cx, cy, cz = HAT_CENTER
    sc.ellipsoid((cx, cy, cz), (15.2, 2.0, 15.2), k=0.5)
    sc.ellipsoid((cx, cy - 2.3, cz), (8.6, 5.2, 8.6), k=0.8)
    # Плетёные кольца соломы на тулье и полях (рельефные тонкие торусы через витки в XZ)
    for rr in (10.2, 11.8, 13.4, 14.8):
        pts = [(cx + rr * math.cos(a), cy + 0.6, cz + rr * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 49)]
        sc.sweep(pts, np.full(len(pts), 0.45), k=0.2)
    for rr in (4.2, 6.2, 7.4):
        yy = cy - 2.2 - 4.8 * math.sqrt(max(0.05, 1.0 - (rr / 8.2) ** 2)) + 0.15
        pts = [(cx + rr * math.cos(a), yy, cz + rr * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 41)]
        sc.sweep(pts, np.full(len(pts), 0.42), k=0.2)
    return sc


def build_hat_band_raw() -> Sculpt:
    sc = Sculpt((-12, -27, 92), (12, -4, 122), voxel=0.22)
    sc.xform = (HAT_CENTER, HAT_TILT)
    cx, cy, cz = HAT_CENTER
    # Красная лента у основания тульи — по наклонному эллипсу тульи
    rr = 8.15
    yy = cy - 2.3 - 5.2 * math.sqrt(1.0 - (rr / 8.6) ** 2) * 0.35
    pts = []
    for a in np.linspace(0, 2 * math.pi, 45):
        pts.append((cx + rr * math.cos(a), yy - 2.0, cz + rr * math.sin(a)))
    sc.ribbon(pts, np.full(len(pts), 1.15), np.full(len(pts), 1.35), k=0.25, normal_hint=(0.0, 1.0, 0.0))
    return sc


# ---------------------------------------------------------------------------
# 8. Облачная подставка и дьявольский фрукт Хито Хито но Ми (Ника)
# ---------------------------------------------------------------------------
FRUIT_CENTER = (-24.0, 19.0, 13.2)


def build_base_raw() -> Sculpt:
    sc = Sculpt((-42, -38, -1.0), (42, 38, 20.0), voxel=0.32)
    sc.ellipsoid((0.0, 0.0, 3.6), (37.0, 33.0, 4.4), k=1.2)
    # Облачный холмик под дьявольский фрукт — фрукт лежит в нём, а не висит в воздухе
    fx, fy, _ = FRUIT_CENTER
    sc.ellipsoid((fx, fy, 5.4), (10.8, 10.2, 3.4), k=1.4)
    sc.ellipsoid((fx - 5.5, fy - 3.5, 6.2), (4.5, 4.5, 2.6), k=1.2)
    sc.ellipsoid((fx + 5.2, fy + 3.2, 6.2), (4.8, 4.4, 2.6), k=1.2)
    sc.clip_z_min(0.0, k=0.1)
    # Спиральные морские/облачные завитки на верхней площадке (лежат в плоскости XY)
    swirls = [(-24, -16, 7.0, 6.5, 1.0), (24, -18, 7.0, 7.0, -1.0), (-28, 6, 7.2, 5.5, -1.0), (27, 8, 7.2, 6.0, 1.0), (4, 22, 7.0, 7.5, 1.0), (-6, -23, 7.0, 6.0, -1.0)]
    for sx, sy, sz, ro, dr in swirls:
        pts = []
        for t in np.linspace(0.0, 1.0, 22):
            ang = dr * t * 1.35 * 2.0 * math.pi + 0.4
            rr = ro * (1.0 - 0.78 * t)
            pts.append((sx + rr * math.cos(ang), sy + rr * math.sin(ang), sz + 0.6 * (1 - t)))
        # Горизонтальная плоская лента завитка (нормаль вдоль Z)
        sc.ribbon(pts, np.linspace(1.9, 1.1, len(pts)), np.full(len(pts), 1.7), k=0.8, normal_hint=(0.0, 0.0, 1.0))
    # Подъём волны пара за спиной — придаёт динамику и опору
    for sgn in (-1.0, 1.0):
        pts = bezier((sgn * 16, -18, 5), (sgn * 26, -24, 10), (sgn * 24, -20, 17), (sgn * 18, -17, 16), n=10)
        sc.ribbon(pts, np.linspace(3.2, 2.0, len(pts)), np.full(len(pts), 2.0), k=1.2, normal_hint=(0.0, 1.0, 0.0))
        sc.scroll_xz((sgn * 20.0, -18.5, 16.5), r_outer=4.2, turns=1.15, thick_y=1.9, tube=1.6, direction=sgn, k=0.8)
    return sc


def build_fruit_raw() -> Sculpt:
    cx, cy, cz = FRUIT_CENTER
    sc = Sculpt((cx - 11, cy - 11, 3.5), (cx + 11, cy + 11, cz + 11), voxel=0.25)
    sc.ellipsoid((cx, cy, cz), (8.4, 8.4, 8.0), k=0.8)
    # Характерные S-спирали дьявольского фрукта по всей поверхности
    for lat_deg in (-45, -15, 15, 45):
        lat = math.radians(lat_deg)
        rr = 8.25 * math.cos(lat)
        zz = cz + 7.85 * math.sin(lat)
        count = 4 if abs(lat_deg) < 30 else 3
        for k_i in range(count):
            ang0 = 2.0 * math.pi * k_i / count + (0.4 if lat_deg > 0 else 0.0)
            pts = []
            for t in np.linspace(0.0, 1.0, 12):
                ang = ang0 + t * 1.6 * math.pi
                r_sp = 2.0 * (1.0 - 0.7 * t)
                bx = rr * math.cos(ang0)
                by = rr * math.sin(ang0)
                tx, ty = -math.sin(ang0), math.cos(ang0)
                px = bx + tx * r_sp * math.sin(t * 2 * math.pi) * 0.9 + math.cos(ang0) * (r_sp * math.cos(t * 2 * math.pi) - r_sp) * 0.35
                py = by + ty * r_sp * math.sin(t * 2 * math.pi) * 0.9 + math.sin(ang0) * (r_sp * math.cos(t * 2 * math.pi) - r_sp) * 0.35
                pz = zz + r_sp * math.cos(ang) * 0.45
                # Держим завиток на сфере радиуса ~8.25 от центра
                v = np.array([px - cx, py - cy, pz - cz])
                v *= 8.1 / np.linalg.norm(v)
                pts.append((cx + v[0], cy + v[1], cz + v[2]))
            sc.sweep(pts, np.linspace(0.85, 0.55, len(pts)), k=0.35)
    # Углубление сверху под стебель
    sc.ellipsoid((cx, cy, cz + 7.8), (2.2, 2.2, 0.9), k=0.4)
    return sc


def build_fruit_stem_raw() -> Sculpt:
    cx, cy, cz = FRUIT_CENTER
    sc = Sculpt((cx - 6, cy - 6, cz + 6.5), (cx + 7, cy + 6, cz + 17), voxel=0.22)
    pts = bezier((cx, cy, cz + 7.6), (cx - 0.5, cy, cz + 11.5), (cx + 2.5, cy + 0.5, cz + 13.5), (cx + 4.5, cy, cz + 12.2), n=10)
    sc.sweep(pts, np.linspace(1.05, 0.75, len(pts)), k=0.4)
    # Второй маленький усик Т-образного стебля Гому Гому но Ми
    pts2 = bezier((cx + 0.6, cy, cz + 11.6), (cx - 1.5, cy, cz + 13.2), (cx - 3.2, cy, cz + 13.0), (cx - 3.6, cy, cz + 11.6), n=8)
    sc.sweep(pts2, np.linspace(0.85, 0.65, len(pts2)), k=0.4)
    return sc


# ---------------------------------------------------------------------------
# Сборка всего набора, стыки, проверка коллизий и экспорт
# ---------------------------------------------------------------------------
def main():
    t0 = time.time()
    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    PLATES_DIR.mkdir(parents=True, exist_ok=True)
    parts: list[KitPart] = []

    def add_part(code, title_ru, color, man, rot=(0.0, 0.0, 0.0)):
        # Убираем любые замкнутые внутренние пустоты (отрицательный объём) — деталь сплошная внутри
        pos_shells = [c for c in man.decompose() if c.volume() > 1e-4]
        if len(pos_shells) == 1:
            man = pos_shells[0]
        man = simplify_manifold(man)
        tm_check = to_trimesh(man)
        comps = tm_check.split(only_watertight=False)
        if not tm_check.is_watertight:
            raise RuntimeError(f"{code}: сетка не замкнута!")
        if len(comps) != 1:
            vols = [round(c.volume / 1000.0, 4) for c in comps]
            raise RuntimeError(f"{code}: ожидалось 1 цельное тело, получено {len(comps)} (см³: {vols})")
        pm = orient_on_bed(man, rot=rot)
        parts.append(KitPart(code, title_ru, color, man, pm, COLOR_RGB[color]))
        print(f"  [{time.time() - t0:5.1f}s] {code} {title_ru:<28} {color:<6} vol={man.volume() / 1000:6.2f} см³  tris={man.num_tri()}")

    print("1/8 Ноги и сандалии…")
    legs_raw = {s: build_legs_raw(s) for s in ("R", "L")}
    legs_men = {s: legs_raw[s].to_manifold() for s in ("R", "L")}
    legs_dil = {s: legs_raw[s].to_manifold(dilate=0.20) for s in ("R", "L")}
    sandals, sandal_pegs = build_sandals(legs_men, legs_dil)
    for side in ("R", "L"):
        hip = FOOT_SPECS[side]["hip"]
        leg_peg = d_peg((hip[0], hip[1], 62.5), (0.0, 0.0, 1.0), radius=3.1, length=7.5)
        legs_men[side] = legs_men[side] + leg_peg
        add_part(f"0{1 if side == 'R' else 2}_sandal_{side}", f"Сандалия {'правая' if side == 'R' else 'левая'}", "BROWN", sandals[side], rot=(0.0, 0.0, 0.0))
        add_part(f"0{3 if side == 'R' else 4}_leg_{side}", f"Нога {'правая' if side == 'R' else 'левая'}", "SKIN", legs_men[side], rot=(90.0, 0.0, 0.0))

    print("2/8 Шорты и пояс…")
    sc_shorts = build_shorts_raw()
    shorts = sc_shorts.to_manifold() - box_man((-30, -30, 86.0), (30, 30, 100))
    shorts_dil = sc_shorts.to_manifold(dilate=0.20) - box_man((-30, -30, 86.2), (30, 30, 100))
    for side in ("R", "L"):
        hip = FOOT_SPECS[side]["hip"]
        leg_peg = d_peg((hip[0], hip[1], 62.5), (0.0, 0.0, 1.0), radius=3.1, length=7.5)
        leg_socket = d_peg((hip[0], hip[1], 62.5), (0.0, 0.0, 1.0), radius=3.1, length=7.5, clearance=FIT_GAP)
        shorts = shorts - legs_raw[side].to_manifold(dilate=0.20) - leg_socket
        _ = leg_peg
    waist_peg = d_peg((0.0, 0.4, 88.0), (0.0, 0.0, -1.0), radius=6.0, length=4.5)
    shorts = shorts - d_peg((0.0, 0.4, 88.0), (0.0, 0.0, -1.0), radius=6.0, length=4.5, clearance=FIT_GAP)

    sc_sash = build_sash_raw()
    sash = sc_sash.to_manifold() - shorts_dil
    add_part("05_shorts", "Шорты с меховыми манжетами", "WHITE", shorts, rot=(180.0, 0.0, 0.0))

    print("3/8 Торс, Х-шрам, шнурок…")
    sc_torso = build_torso_raw()
    # Плоский низ торса на Z=86.2 (стык с шортами Z=86.0) и плоская шея на Z=129.0 (голова Z=129.05)
    z_clip = box_man((-40, -40, 86.2), (40, 40, 129.0))
    torso = (sc_torso.to_manifold() ^ z_clip) + waist_peg
    torso_dil = sc_torso.to_manifold(dilate=0.22) ^ box_man((-40, -40, 86.2), (40, 40, 129.0))
    shorts = shorts - torso_dil
    # Обновляем шорты в списке после вычитания расширенного торса
    parts[-1].man = shorts
    parts[-1].print_man = orient_on_bed(shorts, rot=(180.0, 0.0, 0.0))
    sash = sash - torso_dil
    add_part("06_sash", "Пояс с узлом и лентами", "PURPLE", sash, rot=(0.0, 0.0, 0.0))

    sc_scar = build_scar_raw()
    scar = sc_scar.to_manifold()
    torso = torso - sc_scar.to_manifold(dilate=0.15)
    sc_cord = build_cord_bow_raw()
    cord = sc_cord.to_manifold()
    cord_cut = sc_cord.to_manifold(dilate=0.15)
    torso = torso - cord_cut

    neck_peg = d_peg((HEAD_PIVOT[0], HEAD_PIVOT[1], 128.6), (0.0, 0.0, 1.0), radius=3.9, length=8.2)
    torso = torso + neck_peg
    # Пазы спины под штифты рубашки, хагоромо и шляпы (сквозные через рубашку в торс)
    for base, d, r, L in [SHIRT_SIDE_PEGS["R"], SHIRT_SIDE_PEGS["L"]] + SHIRT_SEAM_PEGS + HAGOROMO_PEGS + [HAT_PEG]:
        torso = torso - d_peg(base, d, r, L, clearance=FIT_GAP)
    add_part("07_torso", "Торс с шеей", "SKIN", torso, rot=(90.0, 0.0, 0.0))
    add_part("08_chest_scar", "Х-образный шрам на грудь", "RED", scar, rot=(90.0, 0.0, 0.0))

    print("4/8 Рубашка и руки…")
    sc_shirt = build_shirt_raw()
    shirt = sc_shirt.to_manifold() - torso_dil - cord_cut
    # Раскрытый V-вырез спереди груди (открывает пресс и Х-шрам)
    sc_open = Sculpt((-16, 2.0, 90), (16, 22.0, 130), voxel=0.30)
    sc_open.ellipsoid((0.0, 13.5, 109.0), (10.8, 8.5, 17.5), k=1.2)
    shirt = shirt - sc_open.to_manifold()
    # Плоский подол рубашки на Z = 94.0 — широкое кольцо на столе
    shirt = shirt - box_man((-40, -40, 80), (40, 40, 94.0))
    for side in ("R", "L"):
        base, d, r, L = SHIRT_SIDE_PEGS[side]
        shirt = shirt + d_peg(base, d, r, L)
    for base, d, r, L in HAGOROMO_PEGS + [HAT_PEG]:
        shirt = shirt - d_peg(base, d, r, L, clearance=FIT_GAP)
    arm_dils = []
    arms_men = {}
    arm_data = {}
    for side in ("R", "L"):
        sp = ARM_AXES[side]
        sh = np.asarray(sp["shoulder"], dtype=np.float64)
        el = np.asarray(sp["elbow"], dtype=np.float64)
        u = (el - sh) / np.linalg.norm(el - sh)
        peg_base = el - u * 1.2
        sc_up, sc_fore = build_arm_parts(side)
        arm_data[side] = (sc_up, sc_fore, u, peg_base)
        # Точная посадка 0.18 мм в собранном положении + вычитание заметаемого объёма предплечья
        # вдоль оси вставки u (0..15 мм): кулак и D-штифт входят строго соосно без зацепов за манжету
        fore_fit = simplify_manifold(sc_fore.to_manifold(dilate=0.22), 30000)
        sweep_fore = fore_fit
        for st in (2.0, 4.0, 6.0, 9.0, 12.0, 15.0):
            sweep_fore = sweep_fore + fore_fit.translate(tuple(u * st))
        full_arm_dil = sc_up.to_manifold(dilate=0.18) + fore_fit + sweep_fore
        sock = d_peg(tuple(peg_base), tuple(-u), 2.5, 7.5, clearance=FIT_GAP)
        shirt = shirt - full_arm_dil - sock
        torso = torso - sock
    # Вычитаем также шейный штифт из воротника рубашки
    neck_sock = d_peg((HEAD_PIVOT[0], HEAD_PIVOT[1], 128.6), (0.0, 0.0, 1.0), radius=3.9, length=8.2, clearance=FIT_GAP)
    shirt = shirt - neck_sock
    parts[-2].man = torso
    parts[-2].print_man = orient_on_bed(torso, rot=(90.0, 0.0, 0.0))
    shirt_dil = sc_shirt.to_manifold(dilate=0.20)
    # Делим рубашку по X=0 на две половины с D-штифтами по шву спинки
    shirt_R = shirt ^ box_man((-40, -40, 80), (0.0, 40, 140))
    shirt_L = shirt ^ box_man((0.0, -40, 80), (40, 40, 140))
    for base, d, r, L in SHIRT_SEAM_PEGS:
        shirt_R = shirt_R + d_peg(base, d, r, L)
        shirt_L = shirt_L - d_peg(base, d, r, L, clearance=FIT_GAP)
    # Заметаемый объём препятствий при прямом сдвиге половин по оси X (снимает ~1 мм скрытого подреза изнутри)
    # Зацеп при сдвиге по X возможен только у воротника вокруг шеи (Z >= 119.5, задняя/боковая часть Y <= 4).
    # Передние полы и отвороты рубашки не затрагиваются вообще.
    neck_block_zone = box_man((-40.0, -20.0, 119.5), (40.0, 4.0, 140.0))
    torso_core = simplify_manifold(torso_dil ^ neck_block_zone, 40000)
    for st in (1.5, 3.0, 5.0, 7.0, 9.0):
        shirt_R = shirt_R - torso_core.translate((st, 0.0, 0.0))
        shirt_L = shirt_L - torso_core.translate((-st, 0.0, 0.0))
    add_part("09_shirt_R", "Рубашка: правая половина", "WHITE", shirt_R, rot=(0.0, 0.0, 0.0))
    add_part("10_shirt_L", "Рубашка: левая половина", "WHITE", shirt_L, rot=(0.0, 0.0, 0.0))
    add_part("11_hat_cord_bow", "Шнурок-бантик шляпы", "YELLOW", cord, rot=(90.0, 0.0, 0.0))

    for side, code in (("R", "12_arm_R"), ("L", "13_arm_L")):
        sc_up, sc_fore, u, peg_base = arm_data[side]
        # Предплечье и локтевой шар целиком; плечо остаётся только снаружи рубашки; D-штифт из локтя в рукав
        upper_outside = sc_up.to_manifold() - sc_shirt.to_manifold(dilate=0.15)
        arm = sc_fore.to_manifold() + upper_outside + d_peg(tuple(peg_base), tuple(-u), 2.5, 7.5)
        arm = arm - torso_dil
        # Штифт может заходить в торс — там для него уже прорезан точный паз, вернём пересечение с пазом:
        arm = arm + (d_peg(tuple(peg_base), tuple(-u), 2.5, 7.5) - torso)
        arms_men[side] = arm
        arm_dils.append(sc_up.to_manifold(dilate=0.30) + sc_fore.to_manifold(dilate=0.30))
        add_part(code, f"Рука {'правая (кулак вверх)' if side == 'R' else 'левая (вперёд)'}", "SKIN", arm, rot=(90.0, 0.0, 0.0))

    print("5/8 Голова хохочущего Ники и вставки лица…")
    hs = build_head_set()
    head = hs["head"]
    head = head - d_peg((HEAD_PIVOT[0], HEAD_PIVOT[1], 128.6), (0.0, 0.0, 1.0), radius=3.9, length=8.2, clearance=FIT_GAP)
    # Пазы в черепе под штифты парика (наклонены вместе с головой)
    hair_pegs_local = [((-5.2, 0.5, 159.5), (0.0, 0.0, -1.0)), ((5.2, 0.5, 159.5), (0.0, 0.0, -1.0))]
    for lp, ld in hair_pegs_local:
        wp, wd = rot_head_pt(lp), head_dir(ld)
        head = head - d_peg(tuple(wp), tuple(wd), 2.0, 5.5, clearance=FIT_GAP)
        head = head - boss_cyl(tuple(wp), tuple(-wd), 3.2 + FIT_GAP, 4.5)
    head_dil = hs["head_sculpt"].to_manifold(dilate=0.22)

    add_part("14_head", "Голова с шрамом под глазом", "SKIN", head, rot=(0.0, 0.0, 0.0))
    add_part("15_mouth_liner", "Тёмная полость рта", "BLACK", hs["mouth_dark"], rot=(-90.0, 0.0, 0.0))
    add_part("16_tongue", "Язык", "PINK", hs["tongue"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("17_teeth_upper", "Верхние зубы (дуга)", "WHITE", hs["teeth_upper"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("18_teeth_lower", "Нижние зубы (дуга)", "WHITE", hs["teeth_lower"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("19_eye_R", "Глаз-полумесяц правый", "BLACK", hs["eye_R"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("20_eye_L", "Глаз-полумесяц левый", "BLACK", hs["eye_L"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("21_brow_R", "Кудрявая бровь правая", "WHITE", hs["brow_R"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))
    add_part("22_brow_L", "Кудрявая бровь левая", "WHITE", hs["brow_L"], rot=(-90.0 + HEAD_TILT_DEG, 0.0, 0.0))

    print("6/8 Волосы-пламя…")
    sc_hair = build_hair_raw()
    hair = sc_hair.to_manifold() - head_dil
    for lp, ld in hair_pegs_local:
        wp, wd = rot_head_pt(lp), head_dir(ld)
        hair = hair + boss_cyl(tuple(wp), tuple(-wd), 3.2, 4.5) + d_peg(tuple(wp), tuple(wd), 2.0, 5.5)
    hair = hair - hs["brow_L"] - hs["brow_R"]
    hair_dil = sc_hair.to_manifold(dilate=0.30)
    add_part("23_hair", "Волосы-пламя с завитком", "WHITE", hair, rot=(-115.0, 0.0, 0.0))

    print("7/8 Облако-хагоромо и соломенная шляпа…")
    sc_hag = build_hagoromo_raw()
    hag = sc_hag.to_manifold() - shirt_dil - torso_dil - head_dil - hair_dil
    for ad in arm_dils:
        hag = hag - ad
    for base, d, r, L in HAGOROMO_PEGS:
        hag = hag + d_peg(base, d, r, L)
    hag_dil = sc_hag.to_manifold(dilate=0.25)
    add_part("24_hagoromo", "Облако-шарф со спиралями", "WHITE", hag, rot=(-90.0, 0.0, 0.0))

    sc_band = build_hat_band_raw()
    band = sc_band.to_manifold()
    band_cut = sc_band.to_manifold(dilate=0.15)
    sc_hat = build_hat_raw()
    hat = sc_hat.to_manifold() - band_cut - shirt_dil - torso_dil - hag_dil
    hb, hd, hr, hL = HAT_PEG
    hat = hat + d_peg(hb, hd, hr, hL)
    add_part("25_straw_hat", "Соломенная шляпа", "YELLOW", hat, rot=(HAT_TILT + 90.0, 0.0, 0.0))
    add_part("26_hat_band", "Красная лента шляпы", "RED", band, rot=(HAT_TILT + 90.0, 0.0, 0.0))

    print("8/8 Облачная подставка и дьявольский фрукт…")
    sc_fruit = build_fruit_raw()
    fruit_raw = sc_fruit.to_manifold()
    fruit_peg = d_peg((FRUIT_CENTER[0], FRUIT_CENTER[1], 8.6), (0.0, 0.0, -1.0), radius=2.2, length=4.5)
    stem_peg = d_peg((FRUIT_CENTER[0], FRUIT_CENTER[1], FRUIT_CENTER[2] + 7.4), (0.0, 0.0, -1.0), radius=1.2, length=3.0)
    sp_top = (FRUIT_CENTER[0], FRUIT_CENTER[1], FRUIT_CENTER[2] + 7.4)
    stem_boss = boss_cyl((FRUIT_CENTER[0], FRUIT_CENTER[1], FRUIT_CENTER[2] + 7.7), (0.0, 0.0, 1.0), 1.85, 2.6)
    fruit = (
        fruit_raw
        + fruit_peg
        - d_peg(sp_top, (0.0, 0.0, -1.0), radius=1.2, length=3.0, clearance=0.15)
        - boss_cyl((FRUIT_CENTER[0], FRUIT_CENTER[1], FRUIT_CENTER[2] + 7.7), (0.0, 0.0, 1.0), 1.85 + 0.15, 2.6)
    )
    sc_stem = build_fruit_stem_raw()
    stem = sc_stem.to_manifold() - sc_fruit.to_manifold(dilate=0.15) + stem_boss + stem_peg

    sc_base = build_base_raw()
    base = sc_base.to_manifold() - sc_fruit.to_manifold(dilate=0.25)
    base = base - d_peg((FRUIT_CENTER[0], FRUIT_CENTER[1], 8.6), (0.0, 0.0, -1.0), radius=2.2, length=4.5, clearance=FIT_GAP)
    for side in ("R", "L"):
        sp = FOOT_SPECS[side]["ankle"]
        base = base - d_peg((sp[0], sp[1] + 0.5, 9.4), (0.0, 0.0, -1.0), radius=2.6, length=4.8, clearance=FIT_GAP)
        base = base - sandals[side]
    add_part("27_base_clouds", "Подставка из облаков", "GRAY", base, rot=(0.0, 0.0, 0.0))
    add_part("28_devil_fruit", "Дьявольский фрукт Ники", "PURPLE", fruit, rot=(180.0, 0.0, 0.0))
    add_part("29_fruit_stem", "Стебель фрукта", "BROWN", stem, rot=(0.0, 0.0, 0.0))

    # -------------------------------------------------------------------
    # Проверка коллизий всех деталей в собранном виде
    # -------------------------------------------------------------------
    print("\nФинальная валидация всех деталей (watertight + 1 компонент + влезает в 220×220×250)…")
    for p in parts:
        tm_w = to_trimesh(p.man)
        n_comp = len(tm_w.split(only_watertight=False))
        assert tm_w.is_watertight, f"{p.code}: не замкнута в сборке"
        max_e = float(tm_w.edges_unique_length.max())
        assert max_e < 80.0, f"{p.code}: аномально длинное ребро {max_e:.2f} мм"
        assert n_comp == 1, f"{p.code}: {n_comp} компонентов вместо 1"
        bb = p.print_man.bounding_box()
        dims_p = (bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])
        assert dims_p[0] <= 215.0 and dims_p[1] <= 215.0 and dims_p[2] <= 245.0, f"{p.code}: не влезает на стол {dims_p}"
        assert bb[2] >= -1e-4, f"{p.code}: минимальный Z на печати {bb[2]} < 0"
    print(f"  OK: {len(parts)} из {len(parts)} деталей замкнуты, цельные и влезают на стол 220×220×250!")

    print("\nПроверка траекторий сборки (чтобы каждую деталь реально можно было надеть без изгиба)…")
    by_prefix = {p.code.split("_")[0]: p.man for p in parts}
    tilt_axis = head_dir((0.0, 0.0, 1.0))
    path_specs = [
        ("06", ["07", "08"], (0.0, 0.0, -1.0), 22, "пояс снизу на торс"),
        ("07", ["05"], (0.0, 0.0, 1.0), 20, "торс сверху в шорты"),
        ("09", ["07", "08", "11"], (-1.0, 0.0, 0.0), 18, "правая половина рубашки сбоку"),
        ("10", ["07", "08", "11", "09"], (1.0, 0.0, 0.0), 18, "левая половина рубашки сбоку на штифты шва"),
        ("14", ["07", "09", "10", "11"], (0.0, 0.0, 1.0), 14, "голова сверху на шею"),
        ("23", ["14", "21", "22"], tuple(tilt_axis), 10, "парик вдоль оси наклона головы"),
        ("24", ["09", "10", "07", "12", "13", "14"], (0.0, -1.0, 0.0), 20, "облако-хагоромо сзади"),
        ("25", ["09", "10", "07", "24"], (0.0, -1.0, 0.0), 20, "шляпа сзади"),
    ]
    path_failures = []
    for mv_code, fixed_codes, vec, steps, label in path_specs:
        v_arr = np.asarray(vec, dtype=np.float64)
        worst = 0.0
        for st in np.linspace(float(steps), 0.0, int(steps) + 1):
            moved = by_prefix[mv_code].translate(tuple(v_arr * st))
            for fc in fixed_codes:
                worst = max(worst, intersect_volume(moved, by_prefix[fc]))
        status = "OK" if worst <= 2.0 else f"БЛОК ({worst:.1f} мм³)"
        print(f"  {label:<44} max пересечение на пути: {worst:6.2f} мм³ [{status}]")
        if worst > 2.0:
            path_failures.append((label, round(worst, 2)))
    for side, code, sh, el in (
        ("R", "12", (-14.2, 0.0, 121.8), (-22.5, -1.5, 113.5)),
        ("L", "13", (14.2, 0.0, 121.8), (22.2, 4.5, 114.0)),
    ):
        u = (np.asarray(el) - np.asarray(sh)) / np.linalg.norm(np.asarray(el) - np.asarray(sh))
        worst = 0.0
        for st in np.linspace(16.0, 0.0, 17):
            moved = by_prefix[code].translate(tuple(u * st))
            for fc in ("09", "10", "07"):
                worst = max(worst, intersect_volume(moved, by_prefix[fc]))
        status = "OK" if worst <= 2.0 else f"БЛОК ({worst:.1f} мм³)"
        print(f"  рука {side} в манжету вдоль оси плеча              max пересечение на пути: {worst:6.2f} мм³ [{status}]")
        if worst > 2.0:
            path_failures.append((f"arm_{side}", round(worst, 2)))

    print("\nПроверка попарных пересечений в сборке (допуск < 2.0 мм³ на воксельную погрешность)…")
    collisions = []
    boxes = [p.man.bounding_box() for p in parts]
    for i in range(len(parts)):
        bi = boxes[i]
        for j in range(i + 1, len(parts)):
            bj = boxes[j]
            if any(bi[k + 3] < bj[k] - 0.01 or bj[k + 3] < bi[k] - 0.01 for k in range(3)):
                continue
            v = intersect_volume(parts[i].man, parts[j].man)
            if v > 2.0:
                collisions.append((parts[i].code, parts[j].code, v))
                print(f"  ! {parts[i].code} ∩ {parts[j].code}: {v:.2f} мм³")
    if not collisions:
        print("  OK: 0 коллизий — все детали встают друг в друга с зазором под клей!")

    # -------------------------------------------------------------------
    # Экспорт отдельных деталей (на столе Z=0) и цветных платформ 220×220
    # -------------------------------------------------------------------
    print("\nЭкспорт STL…")
    for old in PARTS_DIR.glob("*.stl"):
        old.unlink()
    for old in PLATES_DIR.glob("*.stl"):
        old.unlink()

    manifest = []
    all_bounds_min = np.array([1e9, 1e9, 1e9])
    all_bounds_max = -all_bounds_min
    for p in parts:
        tris, vol = export_manifold_stl(p.print_man, PARTS_DIR / p.filename)
        tm = to_trimesh(p.print_man)
        b = p.man.bounding_box()
        all_bounds_min = np.minimum(all_bounds_min, b[:3])
        all_bounds_max = np.maximum(all_bounds_max, b[3:])
        manifest.append({
            "code": p.code,
            "file": f"parts/{p.filename}",
            "title_ru": p.title_ru,
            "color": p.color,
            "triangles": tris,
            "volume_cm3": round(vol, 2),
            "watertight": bool(tm.is_watertight),
        })
        if not tm.is_watertight:
            print(f"  ! НЕ ЗАМКНУТА: {p.filename}")

    plates = pack_color_plates(parts)
    for color, idx, pman, codes in plates:
        path = PLATES_DIR / f"PLATE_{color}_{idx}.stl"
        export_manifold_stl(pman, path)
        print(f"  Платформа {path.name}: {', '.join(codes)}")

    size_mm = (all_bounds_max - all_bounds_min).round(1).tolist()
    report = {
        "assembled_size_mm": {"X": size_mm[0], "Y": size_mm[1], "Z": size_mm[2]},
        "fit_clearance_mm": FIT_GAP,
        "parts_count": len(parts),
        "collisions": collisions,
        "assembly_path_failures": path_failures,
        "parts": manifest,
        "plates": [f"plates/PLATE_{c}_{i}.stl" for c, i, _, _ in plates],
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Полная сборка (в /tmp, в git не коммитится) + лёгкая цветная GLB для 3D-просмотра на телефоне
    import fast_simplification

    scene_full = trimesh.Scene()
    scene_light = trimesh.Scene()
    for p in parts:
        tm = to_trimesh(p.man)
        tm.visual = trimesh.visual.ColorVisuals(tm, vertex_colors=np.tile([*p.rgb, 255], (len(tm.vertices), 1)))
        scene_full.add_geometry(tm, geom_name=p.code)
        tl = tm.copy()
        if len(tl.faces) > 1800:
            vv, ff = fast_simplification.simplify(tl.vertices, tl.faces, target_count=1800, agg=3.0, verbose=False)
            if len(ff) > 0:
                tl = trimesh.Trimesh(vertices=vv, faces=ff, process=True)
        tl.visual = trimesh.visual.ColorVisuals(tl, face_colors=np.array([*p.rgb, 255], dtype=np.uint8))
        scene_light.add_geometry(tl, geom_name=p.code)
    scene_full.export(OUT_DIR / "luffy_gear5_assembled_preview.glb")
    scene_light.export(OUT_DIR / "luffy_gear5_preview.glb")

    zip_path = OUT_DIR / "luffy_gear5_NO_AMS_full_kit.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in sorted(PARTS_DIR.glob("*.stl")):
            zf.write(f, f.relative_to(OUT_DIR))
        for f in sorted(PLATES_DIR.glob("*.stl")):
            zf.write(f, f.relative_to(OUT_DIR))
        zf.write(OUT_DIR / "manifest.json", "manifest.json")
        for extra in ("README.md", "exploded.png", "preview.png", "plates_preview.png", "luffy_gear5_preview.glb"):
            if (OUT_DIR / extra).exists():
                zf.write(OUT_DIR / extra, extra)

    print(f"\nГотово за {time.time() - t0:.1f} с: {len(parts)} деталей, {len(plates)} платформ, габариты в сборке {size_mm} мм")
    print(f"Архив: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} МБ)")


if __name__ == "__main__":
    main()
