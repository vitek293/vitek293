#!/usr/bin/env python3
"""Цветной рендер собранной NO-AMS модели, крупного плана лица и взрыв-схемы."""

from __future__ import annotations

import math
import time
from pathlib import Path

import fast_simplification
import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BG = (16, 19, 26)
PANEL = (26, 30, 40)
TEXT = (242, 244, 248)
MUTED = (165, 174, 192)

COLOR_RGB = {
    "WHITE": (242, 242, 238),
    "SKIN": (232, 178, 134),
    "PURPLE": (150, 82, 214),
    "YELLOW": (238, 198, 92),
    "RED": (206, 54, 62),
    "BLACK": (42, 38, 44),
    "PINK": (232, 112, 138),
    "BROWN": (146, 96, 56),
    "GRAY": (160, 166, 176),
}


def norm(v):
    return v / (np.linalg.norm(v) + 1e-12)


def load_render_parts(decimate_to=6000):
    """Загружает детали из GLB в МИРОВЫХ координатах сборки (parts/*.stl лежат на столе для печати)."""
    scene = trimesh.load(HERE / "luffy_gear5_assembled_preview.glb", force="scene")
    stl_names = {stl.stem.split("_")[0]: stl.stem.split("_")[-1] for stl in sorted((HERE / "parts").glob("*.stl"))}
    parts = []
    for name in sorted(scene.geometry.keys()):
        code = name.split("_")[0]
        color = stl_names.get(code, "WHITE")
        rgb = COLOR_RGB[color]
        tm = scene.geometry[name].copy()
        if len(tm.faces) > decimate_to:
            v, f = fast_simplification.simplify(
                tm.vertices, tm.faces, target_count=decimate_to, agg=1.0, verbose=False
            )
            if len(f) > 0:
                tm = trimesh.Trimesh(vertices=v, faces=f, process=True)
                tm.update_faces(tm.nondegenerate_faces(height=1e-5))
                tm.remove_unreferenced_vertices()
        tm.visual = trimesh.visual.ColorVisuals(tm, vertex_colors=np.tile([*rgb, 255], (len(tm.vertices), 1)))
        parts.append((f"{code}_{color}", color, tm))
    return parts


def render_scene(meshes, size, eye_dir, target, up=(0, 0, 1), ortho_span=190.0, ss=2):
    W, H = size[0] * ss, size[1] * ss
    img = np.empty((H, W, 3), dtype=np.float32)
    grad = np.linspace(1.15, 0.82, H, dtype=np.float32)[:, None, None]
    img[:] = np.array(PANEL, dtype=np.float32)[None, None, :] * grad
    zbuf = np.full((H, W), -1e30, dtype=np.float32)

    f = norm(np.array(eye_dir, dtype=np.float64))
    r = norm(np.cross(np.array(up, dtype=np.float64), f))
    u = np.cross(f, r)
    t = np.asarray(target, dtype=np.float64)
    scale = min(W, H) / ortho_span

    key = norm(f * 0.60 + u * 0.80 + r * 0.45)
    fill = norm(f * 0.5 + u * 0.1 - r * 0.8)
    rim = norm(-f * 0.7 + u * 0.55 - r * 0.25)
    half_v = norm(key + f)

    for tm in meshes:
        V = np.asarray(tm.vertices, dtype=np.float64)
        F = np.asarray(tm.faces, dtype=np.int32)
        if len(F) == 0:
            continue
        VN = np.asarray(tm.vertex_normals, dtype=np.float64)
        FN = np.asarray(tm.face_normals, dtype=np.float64)
        vc_in = np.asarray(tm.visual.vertex_colors[:, :3], dtype=np.float64)

        rel = V - t
        sx = (rel @ r) * scale + W / 2.0
        sy = H / 2.0 - (rel @ u) * scale
        sz = rel @ f
        P = np.stack([sx, sy, sz], axis=-1)

        diff_k = np.clip(VN @ key, 0.0, 1.0)
        diff_f = np.clip(VN @ fill, 0.0, 1.0)
        rim_t = np.clip(VN @ rim, 0.0, 1.0) ** 2.2
        spec = np.clip(VN @ half_v, 0.0, 1.0) ** 32
        is_white = (vc_in.mean(axis=1) > 225)
        vcol = (
            vc_in * (0.28 + 0.55 * diff_k[:, None] + 0.18 * diff_f[:, None])
            + np.where(is_white[:, None], np.array([125, 150, 215]), np.array([90, 110, 170]))
            * (0.22 * rim_t[:, None])
            + 255.0 * (0.18 * spec[:, None])
        )
        vcol = np.clip(vcol, 0.0, 255.0).astype(np.float32)

        vis = (FN @ f) > -0.08
        tri_idx = np.nonzero(vis)[0]
        tri_idx = tri_idx[np.argsort(sz[F[tri_idx]].mean(axis=1))]
        for ti in tri_idx:
            i0, i1, i2 = F[ti]
            x0, y0, z0 = P[i0]
            x1, y1, z1 = P[i1]
            x2, y2, z2 = P[i2]
            minx = max(0, int(min(x0, x1, x2)))
            maxx = min(W - 1, int(max(x0, x1, x2)) + 1)
            miny = max(0, int(min(y0, y1, y2)))
            maxy = min(H - 1, int(max(y0, y1, y2)) + 1)
            if minx > maxx or miny > maxy:
                continue
            denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denom) < 1e-9:
                continue
            gx, gy = np.meshgrid(
                np.arange(minx, maxx + 1, dtype=np.float32) + 0.5,
                np.arange(miny, maxy + 1, dtype=np.float32) + 0.5,
            )
            inv_d = 1.0 / denom
            w0 = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) * inv_d
            w1 = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) * inv_d
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-5) & (w1 >= -1e-5) & (w2 >= -1e-5)
            if not inside.any():
                continue
            zz = w0 * z0 + w1 * z1 + w2 * z2
            sub_z = zbuf[miny:maxy + 1, minx:maxx + 1]
            mask = inside & (zz > sub_z)
            if not mask.any():
                continue
            sub_z[mask] = zz[mask]
            cc = (
                w0[mask, None] * vcol[i0][None, :]
                + w1[mask, None] * vcol[i1][None, :]
                + w2[mask, None] * vcol[i2][None, :]
            )
            img[miny:maxy + 1, minx:maxx + 1][mask] = cc

    out = img.reshape(size[1], ss, size[0], ss, 3).mean(axis=(1, 3)).astype(np.uint8)
    return Image.fromarray(out)



COLOR_RU = {
    "WHITE": "БЕЛЫЙ",
    "SKIN": "ТЕЛЕСНЫЙ",
    "PURPLE": "ФИОЛЕТОВЫЙ",
    "YELLOW": "ЖЁЛТЫЙ",
    "RED": "КРАСНЫЙ",
    "BLACK": "ЧЁРНЫЙ / ТЁМНЫЙ",
    "PINK": "РОЗОВЫЙ",
    "BROWN": "КОРИЧНЫЙ",
    "GRAY": "СЕРЫЙ (или белый)",
}


def render_plates():
    import json

    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    code_to_title = {pt["code"].split("_")[0]: pt["title_ru"] for pt in manifest["parts"]}
    code_to_color = {pt["code"].split("_")[0]: pt["color"] for pt in manifest["parts"]}

    W, H = 1900, 1400
    canvas = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(canvas)
    fb = ImageFont.truetype(FONT_BOLD, 32)
    fs = ImageFont.truetype(FONT_BOLD, 21)
    fr = ImageFont.truetype(FONT_REG, 16)
    d.text((36, 22), "LUFFY GEAR 5 · 9 ПЛАТФОРМ ПО ЦВЕТАМ (СТОЛ 220×220 ММ, БЕЗ AMS)", font=fb, fill=TEXT)
    d.text((36, 64), "Каждый файл PLATE_<ЦВЕТ>_1.stl — одна смена филамента. Детали уже повернуты и разложены с отступами для бримa.", font=fr, fill=MUTED)

    plate_files = sorted((HERE / "plates").glob("PLATE_*.stl"))
    cell_w, cell_h = 610, 415
    for idx, pf in enumerate(plate_files):
        color = pf.stem.split("_")[1]
        rgb = COLOR_RGB[color]
        col, row = idx % 3, idx // 3
        x0, y0 = 20 + col * 625, 104 + row * 425
        tm = trimesh.load(pf, force="mesh", process=True)
        if len(tm.faces) > 7000:
            v, f = fast_simplification.simplify(tm.vertices, tm.faces, target_count=7000, agg=1.0, verbose=False)
            if len(f) > 0:
                tm = trimesh.Trimesh(vertices=v, faces=f, process=True)
                tm.update_faces(tm.nondegenerate_faces(height=1e-5))
                tm.remove_unreferenced_vertices()
        # Тёмный пластик на тёмном фоне подсвечиваем чуть светлее, чтобы был виден контур
        draw_rgb = (86, 82, 92) if color == "BLACK" else rgb
        tm.visual = trimesh.visual.ColorVisuals(tm, vertex_colors=np.tile([*draw_rgb, 255], (len(tm.vertices), 1)))
        ext = tm.bounds[1] - tm.bounds[0]
        span = max(236.0, 0.0) if max(ext[0], ext[1]) > 100.0 else max(42.0, max(ext[0], ext[1]) + 22.0)
        ctr = (110.0, 110.0, 0.0) if span > 200.0 else (0.5 * (tm.bounds[0][0] + tm.bounds[1][0]), 0.5 * (tm.bounds[0][1] + tm.bounds[1][1]), 0.0)
        iw, ih = cell_w - 20, cell_h - 76
        im = render_scene([tm], (iw, ih), (0.0, 0.0, 1.0), ctr, up=(0.0, 1.0, 0.0), ortho_span=span, ss=2)
        di = ImageDraw.Draw(im)
        sc = min(iw, ih) / span
        if span > 200.0:
            ox = iw / 2.0 - 110.0 * sc
            oy = ih / 2.0 - 110.0 * sc
            di.rectangle((ox, oy, ox + 220 * sc, oy + 220 * sc), outline=(88, 96, 115), width=2)
        else:
            # Показываем увеличенный фрагмент стола: рамка — границы кадра, подпись — реальный размер в мм
            di.rectangle((2, 2, iw - 3, ih - 3), outline=(70, 78, 96), width=1)
            di.text((10, ih - 24), f"Увеличено · занято на столе {ext[0]:.0f}×{ext[1]:.0f} мм из 220×220", font=ImageFont.truetype(FONT_REG, 13), fill=(190, 198, 214))
        canvas.paste(im, (x0 + 10, y0 + 62))
        d.rounded_rectangle((x0 + 10, y0 + 4, x0 + 34, y0 + 28), radius=4, fill=rgb, outline=(120, 126, 140))
        d.text((x0 + 42, y0 + 2), f"{idx + 1}. {COLOR_RU[color]} — {pf.name}", font=fs, fill=TEXT)
        codes = sorted({s for s in code_to_color if code_to_color[s] == color})
        desc = ", ".join(f"{c} {code_to_title[c]}" for c in codes)
        if len(desc) > 72:
            desc = desc[:69] + "…"
        d.text((x0 + 42, y0 + 30), desc, font=ImageFont.truetype(FONT_REG, 14), fill=MUTED)

    canvas.save(HERE / "plates_preview.png")


def main():
    t0 = time.time()
    parts = load_render_parts()
    meshes = [tm for _, _, tm in parts]

    W, H = 1900, 1080
    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    fb = ImageFont.truetype(FONT_BOLD, 32)
    fs = ImageFont.truetype(FONT_BOLD, 22)
    fr = ImageFont.truetype(FONT_REG, 18)

    draw.text((36, 22), "LUFFY — GEAR 5 (NIKA) · NO-AMS KIT · 29 COLOR PARTS", font=fb, fill=TEXT)
    draw.text((36, 66), "В сборке ~178 мм · D-штифты против проворота · зазор под клей 0.18 мм · без покраски", font=fr, fill=MUTED)

    views = [
        ("СПЕРЕДИ", (0.08, 1.0, 0.22), (0, 0, 92), 195.0, (460, 940), (20, 110)),
        ("В ¾", (0.78, 0.85, 0.28), (0, 0, 92), 195.0, (460, 940), (490, 110)),
        ("СЗАДИ", (-0.65, -1.0, 0.25), (0, 0, 92), 195.0, (460, 940), (960, 110)),
        ("ЛИЦО НИКИ", (0.18, 1.0, 0.15), (0, 4, 150), 54.0, (440, 460), (1440, 110)),
        ("ГРУДЬ · X-ШРАМ · ПОЯС", (0.25, 1.0, 0.12), (2, 2, 106), 66.0, (440, 460), (1440, 590)),
    ]
    for title, eye, tgt, span, sz, pos in views:
        im = render_scene(meshes, sz, eye, tgt, ortho_span=span, ss=2)
        canvas.paste(im, pos)
        draw.text((pos[0] + 14, pos[1] + 10), title, font=fs, fill=(255, 190, 90))

    canvas.save(HERE / "preview.png")

    # --- Взрыв-схема: разносим детали в стороны от центра корпуса ---
    exploded = []
    center = np.array([0.0, 0.0, 95.0])
    for name, color, tm in parts:
        code = int(name.split("_")[0])
        offset = np.zeros(3)
        if code in (1, 2):
            offset = np.array([(-42 if code == 1 else 42), 12, -32])
        elif code in (3, 4):
            offset = np.array([(-46 if code == 3 else 46), 6, -10])
        elif code == 27:
            offset = np.array([0, 0, -40])
        elif code == 28:
            offset = np.array([-38, 24, -20])
        elif code == 29:
            offset = np.array([-38, 24, -6])
        elif code == 5:
            offset = np.array([0, 0, -12])
        elif code == 6:
            offset = np.array([-36, 14, -8])
        elif code == 8:
            offset = np.array([16, 34, 2])
        elif code == 9:
            offset = np.array([-38, -12, 6])
        elif code == 10:
            offset = np.array([38, -12, 6])
        elif code == 11:
            offset = np.array([-24, 30, 8])
        elif code == 12:
            offset = np.array([-44, 6, 8])
        elif code == 13:
            offset = np.array([44, 10, -4])
        elif code == 24:
            offset = np.array([0, -42, 28])
        elif code == 25:
            offset = np.array([0, -26, -30])
        elif code == 26:
            offset = np.array([28, -14, -26])
        elif code == 14:
            offset = np.array([0, 6, 16])
        elif code == 15:
            offset = np.array([0, 26, 16])
        elif code == 16:
            offset = np.array([0, 48, 12])
        elif code == 17:
            offset = np.array([0, 38, 24])
        elif code == 18:
            offset = np.array([0, 38, 10])
        elif code in (19, 20):
            offset = np.array([(-24 if code == 19 else 24), 30, 28])
        elif code in (21, 22):
            offset = np.array([(-30 if code == 21 else 30), 24, 36])
        elif code == 23:
            offset = np.array([0, -6, 38])
        t2 = tm.copy()
        t2.apply_translation(offset)
        exploded.append((code, color, t2, tm.vertices.mean(axis=0) + offset))

    ex_W, ex_H = 1900, 1400
    ex_canvas = Image.new("RGB", (ex_W, ex_H), BG)
    ed = ImageDraw.Draw(ex_canvas)
    ed.text((36, 22), "LUFFY GEAR 5 · EXPLODED ASSEMBLY / СХЕМА СБОРКИ НА КЛЕЙ", font=fb, fill=TEXT)
    ed.text((36, 66), "Каждый цвет — отдельная печать на обычном принтере без AMS. Штифты D-образные: ошибиться поворотом нельзя.", font=fr, fill=MUTED)

    ex_img = render_scene([t for _, _, t, _ in exploded], (1240, 1080), (0.38, 1.0, 0.16), (0, -4, 102), ortho_span=315.0, ss=2)
    ex_canvas.paste(ex_img, (20, 100))

    # Легенда справа
    lx = 1290
    ed.text((lx, 118), "ДЕТАЛИ ПО ЦВЕТАМ ПЛАСТИКА", font=fs, fill=(255, 190, 90))
    labels = [
        ("01–02", "Сандалии R/L", "BROWN"),
        ("03–04", "Ноги R/L", "SKIN"),
        ("05", "Шорты с меховыми манжетами", "WHITE"),
        ("06", "Пояс с узлом и лентами", "PURPLE"),
        ("07", "Торс с шейным штифтом", "SKIN"),
        ("08", "Х-шрам на грудь (вклейка)", "RED"),
        ("09–10", "Рубашка: правая и левая половины", "WHITE"),
        ("11", "Шнурок-бантик шляпы", "YELLOW"),
        ("12–13", "Руки с кулаками R/L", "SKIN"),
        ("14", "Голова (шрам под глазом)", "SKIN"),
        ("15", "Тёмная полость рта", "BLACK"),
        ("16", "Язык", "PINK"),
        ("17–18", "Зубы: верхняя и нижняя дуги", "WHITE"),
        ("19–20", "Глаза-полумесяцы R/L", "BLACK"),
        ("21–22", "Кудрявые брови Ники R/L", "WHITE"),
        ("23", "Волосы-пламя + завиток", "WHITE"),
        ("24", "Облако-шарф со спиралями", "WHITE"),
        ("25", "Соломенная шляпа", "YELLOW"),
        ("26", "Красная лента шляпы", "RED"),
        ("27", "Подставка из облаков", "GRAY"),
        ("28", "Дьявольский фрукт Ники", "PURPLE"),
        ("29", "Стебель фрукта", "BROWN"),
    ]
    y = 158
    for code, title, color in labels:
        rgb = COLOR_RGB[color]
        ed.rounded_rectangle((lx, y + 2, lx + 24, y + 24), radius=4, fill=rgb, outline=(90, 96, 110))
        ed.text((lx + 34, y), f"{code}  {title}", font=fr, fill=TEXT)
        ed.text((lx + 34, y + 20), color, font=ImageFont.truetype(FONT_REG, 13), fill=MUTED)
        y += 39

    sy = y + 8
    ed.text((lx, sy), "ПОРЯДОК СКЛЕЙКИ (СУПЕРКЛЕЙ)", font=fs, fill=(255, 190, 90))
    steps = [
        "1. Лицо: в голову (14) вклейте рот (15), язык (16),",
        "    зубы (17–18), глаза (19–20), брови (21–22).",
        "    Парик (23) — вдоль наклона головы на 2 втулки.",
        "2. Х-шрам (08) и шнурок (11) — в торс (07).",
        "    Пояс (06) наденьте на торс СНИЗУ со стороны штифта,",
        "    затем вставьте торс в шорты (05).",
        "3. Половины рубашки (09) и (10) сдвиньте с боков по",
        "    оси X: штифты шва спинки и боковые войдут сразу.",
        "    Руки (12–13) — в манжеты соосно штифту до упора.",
        "4. Голову с париком — на шейный штифт.",
        "5. Ноги (03–04) в шорты; сандалии (01–02) на стопы",
        "    и подставку (27). Стебель (29) + фрукт (28) на базу.",
        "6. Лента (26) в паз шляпы (25); шляпу и облако (24)",
        "    вставьте в пазы спины сзади через рубашку.",
    ]
    small = ImageFont.truetype(FONT_REG, 15)
    for line in steps:
        ed.text((lx, sy + 34), line, font=small, fill=TEXT)
        sy += 21

    ex_canvas.save(HERE / "exploded.png")
    render_plates()
    print(f"Рендер готов за {time.time() - t0:.1f} с: preview.png, exploded.png, plates_preview.png")


if __name__ == "__main__":
    main()
