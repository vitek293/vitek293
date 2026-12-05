"""Export lightweight colored GLB preview (via Blender) and build the distributable full-kit ZIP."""
from __future__ import annotations

import json
import pickle
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ZIP_NAME = "luffy_gear5_NIKA_v2_NO_AMS_full_kit.zip"
GLB_NAME = "luffy_gear5_nika_preview.glb"


def export_glb() -> None:
    import bpy
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT.parent / "luffy_gear5_noams"))
    import manifold3d as m3d
    from blib import reset_scene, mesh_obj
    from render_kit import mat_for
    from sdf_kit import to_trimesh

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    from kit_build import load_stage
    P, META, _ = load_stage(["final"])

    reset_scene()
    for code, man in P.items():
        if code.startswith(("H13_", "H14_")):  # default GLB shows open Nika-ring eyes
            continue
        col = META[code]["color"]
        tol = 0.08 if man.num_tri() > 4000 else 0.02
        ms = man.simplify(tol)
        tm = to_trimesh(ms)
        ob = mesh_obj(code, np.asarray(tm.vertices) * 0.001, np.asarray(tm.faces), color=None, smooth=True)
        ob.data.materials.clear()
        ob.data.materials.append(mat_for(col))
    out = ROOT / GLB_NAME
    bpy.ops.export_scene.gltf(
        filepath=str(out), export_format="GLB", use_visible=True,
        export_apply=True, export_yup=True, export_animations=False, export_cameras=False, export_lights=False,
    )
    print(f"GLB saved: {out} ({out.stat().st_size / 1e6:.2f} MB)")


def build_zip() -> None:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    out = ROOT / ZIP_NAME
    top = "luffy_gear5_nika_v2"
    files: list[tuple[Path, str]] = [
        (ROOT / "README.md", f"{top}/README.md"),
        (ROOT / "manifest.json", f"{top}/manifest.json"),
    ]
    if (ROOT / GLB_NAME).exists():
        files.append((ROOT / GLB_NAME, f"{top}/{GLB_NAME}"))
    for png in sorted((ROOT / "previews").glob("*.png")):
        if not png.name.startswith("_tile_"):
            files.append((png, f"{top}/previews/{png.name}"))
    for p in manifest["parts"]:
        files.append((ROOT / p["file"], f"{top}/{p['file']}"))
    for pl in manifest["plates"]:
        files.append((ROOT / pl["file"], f"{top}/{pl['file']}"))
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, arc in files:
            if not src.exists():
                raise FileNotFoundError(src)
            zf.write(src, arc)
    print(f"ZIP saved: {out} ({out.stat().st_size / 1e6:.2f} MB, {len(files)} files)")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "zip"
    if what in ("all", "glb"):
        export_glb()
    if what in ("all", "zip"):
        build_zip()
