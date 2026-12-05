#!/usr/bin/env python3
"""
Параметрический генератор настенного J-крючка для FDM 3D-печати.

Создаёт два бинарных STL-файла в печатной ориентации (крючок лежит на боку,
плоскость стола — боковая грань шириной WIDTH_MM):
  - wall_hook_screws.stl — с двумя отверстиями под потайные саморезы 4 мм
  - wall_hook_tape.stl   — с ровной спинкой под двусторонний скотч

Печать на боку даёт непрерывные линии слоёв вдоль дуги крючка (максимальная
прочность на изгиб) и не требует поддержек.

Зависимости: pip install manifold3d trimesh
Запуск:      python3 generate_wall_hook.py
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import manifold3d as m3d

# ---------------------------------------------------------------------------
# Размеры в миллиметрах (меняйте под свою задачу и перезапускайте скрипт)
# ---------------------------------------------------------------------------
WIDTH_MM = 22.0          # ширина крючка (высота при печати на боку)
HEIGHT_MM = 72.0         # высота спинки на стене
DEPTH_MM = 50.0          # выступ от стены до края губы
PLATE_THICKNESS_MM = 6.0 # толщина пристенной спинки
ARM_THICKNESS_MM = 8.0   # толщина несущей дуги и губы
LIP_HEIGHT_MM = 20.0     # высота загнутого вверх кончика над полочкой
GUSSET_RADIUS_MM = 8.0   # радиус усиления между спинкой и полочкой

SCREW_HOLE_D_MM = 4.4    # сквозное отверстие под саморез 3.5–4.2 мм
COUNTERSINK_D_MM = 9.2   # зенковка 90° под потайную головку (М4 / DIN 965)
SCREW_Y_LOW_MM = 23.0    # нижний саморез (от низа спинки)
SCREW_Y_HIGH_MM = 57.0   # верхний саморез (от низа спинки)

ARC_SEGMENTS = 32        # сегментов на полный круг для дуг (гладкость кривых)
HOLE_SEGMENTS = 48       # сегментов окружности отверстий


def _arc(cx: float, cy: float, r: float, a0_deg: float, a1_deg: float) -> list[tuple[float, float]]:
    """Точки дуги от a0 до a1 (в градусах, против часовой при a1 > a0)."""
    steps = max(2, math.ceil(abs(a1_deg - a0_deg) / 360.0 * ARC_SEGMENTS))
    return [
        (
            cx + r * math.cos(math.radians(a0_deg + (a1_deg - a0_deg) * i / steps)),
            cy + r * math.sin(math.radians(a0_deg + (a1_deg - a0_deg) * i / steps)),
        )
        for i in range(steps + 1)
    ]


def hook_profile() -> list[tuple[float, float]]:
    """Замкнутый 2D-контур крючка в плоскости (X = от стены, Y = вверх по стене).

    Ось Z — ширина крючка. Профиль выдавливается строго вертикально,
    поэтому вся боковая геометрия печатается без нависаний.
    """
    t_p = PLATE_THICKNESS_MM
    t_a = ARM_THICKNESS_MM
    r_g = GUSSET_RADIUS_MM
    r_top = min(3.0, t_p / 2.0)

    # Центр дуг загнутого кончика: нижняя дуга касается низа (Y = 0),
    # верхняя дуга образует ровную полочку на высоте Y = t_a.
    r_lip_inner = max(3.0, t_a * 0.75)
    r_bottom = r_lip_inner + t_a
    cx = DEPTH_MM - r_bottom
    cy = r_bottom
    shelf_y = cy - r_lip_inner  # высота полочки (= t_a)

    if cx - r_g <= t_p + 1.0:
        raise ValueError("DEPTH_MM слишком мал для выбранных толщин и радиуса усиления")

    tip_r = t_a / 2.0
    tip_cy = shelf_y + LIP_HEIGHT_MM - tip_r
    tip_cx = DEPTH_MM - tip_r

    pts: list[tuple[float, float]] = [(0.0, 0.0), (0.0, HEIGHT_MM), (t_p - r_top, HEIGHT_MM)]
    # Верхний передний скруглённый угол спинки: 90° -> 0°
    pts += _arc(t_p - r_top, HEIGHT_MM - r_top, r_top, 90.0, 0.0)[1:]
    # Передняя грань спинки вниз до усиления
    pts.append((t_p, shelf_y + r_g))
    # Вогнутое усиление (галтель) спинка -> полочка: 180° -> 270°
    pts += _arc(t_p + r_g, shelf_y + r_g, r_g, 180.0, 270.0)[1:]
    # Полочка до внутренней дуги губы
    pts.append((cx, shelf_y))
    # Внутренняя дуга губы: 270° -> 360°
    pts += _arc(cx, cy, r_lip_inner, 270.0, 360.0)[1:]
    # Внутренняя стенка губы вверх
    pts.append((cx + r_lip_inner, tip_cy))
    # Полукруглый безопасный кончик губы: 180° -> 0° через верх (90°)
    pts += _arc(tip_cx, tip_cy, tip_r, 180.0, 0.0)[1:]
    # Внешняя стенка губы вниз
    pts.append((DEPTH_MM, cy))
    # Внешняя нижняя дуга крючка: 0° -> -90°
    pts += _arc(cx, cy, r_bottom, 0.0, -90.0)[1:]
    # Низ крючка обратно к (0, 0) замыкается автоматически

    # Контур сейчас идёт по часовой стрелке — разворачиваем в CCW для FillRule.Positive.
    pts.reverse()
    return pts


def screw_cutter(y: float) -> m3d.Manifold:
    """Цилиндр + конус зенковки 90° вдоль оси X на высоте y и центре ширины Z."""
    r_hole = SCREW_HOLE_D_MM / 2.0
    r_sink = COUNTERSINK_D_MM / 2.0
    sink_depth = r_sink - r_hole  # угол 45° к оси -> 90° потайная головка
    x_front = PLATE_THICKNESS_MM
    x_cone_start = x_front - sink_depth
    over = 1.0  # небольшой вылет резца за грани для чистого булева вычитания

    shaft_len = x_cone_start + over
    shaft = m3d.Manifold.cylinder(shaft_len, r_hole, r_hole, HOLE_SEGMENTS)
    shaft = shaft.rotate((0.0, 90.0, 0.0)).translate((-over, y, WIDTH_MM / 2.0))

    cone_len = sink_depth + over
    cone = m3d.Manifold.cylinder(cone_len, r_hole, r_sink + over, HOLE_SEGMENTS)
    cone = cone.rotate((0.0, 90.0, 0.0)).translate((x_cone_start, y, WIDTH_MM / 2.0))
    return shaft + cone


def build(with_screws: bool) -> m3d.Mesh:
    section = m3d.CrossSection([hook_profile()], m3d.FillRule.Positive)
    body = section.extrude(WIDTH_MM)
    if with_screws:
        for y in (SCREW_Y_LOW_MM, SCREW_Y_HIGH_MM):
            if not (GUSSET_RADIUS_MM + ARM_THICKNESS_MM / 2.0 < y < HEIGHT_MM - COUNTERSINK_D_MM / 2.0 - 2.0):
                raise ValueError(f"Отверстие на высоте {y} мм выходит за допустимую зону спинки")
            body = body - screw_cutter(y)
    return body.to_mesh()


def write_binary_stl(mesh: m3d.Mesh, path: Path) -> tuple[int, float]:
    """Пишет бинарный STL (читается ОртоСлайсером и любыми слайсерами)."""
    verts = mesh.vert_properties[:, :3]
    tris = mesh.tri_verts
    with path.open("wb") as f:
        f.write(b"OrthoSlicer wall hook (mm)".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            va, vb, vc = verts[a], verts[b], verts[c]
            ux, uy, uz = vb - va
            vx, vy, vz = vc - va
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            norm = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            f.write(
                struct.pack(
                    "<12fH",
                    nx / norm, ny / norm, nz / norm,
                    *va, *vb, *vc,
                    0,
                )
            )
    # Объём по формуле ориентированных тетраэдров (см³).
    vol6 = 0.0
    for a, b, c in tris:
        va, vb, vc = verts[a], verts[b], verts[c]
        vol6 += (
            va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
            - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
            + va[2] * (vb[0] * vc[1] - vb[1] * vc[0])
        )
    return len(tris), vol6 / 6000.0


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    for name, with_screws in (("wall_hook_screws.stl", True), ("wall_hook_tape.stl", False)):
        mesh = build(with_screws)
        target = out_dir / name
        tris, volume_cm3 = write_binary_stl(mesh, target)
        print(f"{name}: {tris} треугольников, объём {volume_cm3:.2f} см³, {target.stat().st_size / 1024:.1f} КБ")


if __name__ == "__main__":
    main()
