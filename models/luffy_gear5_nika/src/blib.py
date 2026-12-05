"""Blender (bpy) sculpting & studio-render helpers for the Gear 5 Nika NO-AMS kit.

All coordinates are in millimetres (1 Blender unit = 1 mm).
Coordinate convention: +X = character's left (viewer's right when facing front),
+Y = front (towards viewer), +Z = up.
"""
from __future__ import annotations

import math
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

# ---------------------------------------------------------------------------
# Filament palette (sRGB 0..1 floats; converted to linear by shader socket)
# ---------------------------------------------------------------------------
PALETTE = {
    "SKIN":   ((0.87, 0.57, 0.38, 1.0), 0.52),
    "WHITE":  ((0.94, 0.94, 0.96, 1.0), 0.42),
    "PURPLE": ((0.44, 0.24, 0.74, 1.0), 0.45),
    "STRAW":  ((0.86, 0.69, 0.38, 1.0), 0.55),
    "GOLD":   ((0.95, 0.76, 0.22, 1.0), 0.38),
    "RED":    ((0.62, 0.06, 0.09, 1.0), 0.48),
    "DARK":   ((0.035, 0.022, 0.028, 1.0), 0.55),
    "BROWN":  ((0.42, 0.25, 0.13, 1.0), 0.55),
    "PINK":   ((0.93, 0.48, 0.58, 1.0), 0.45),
    "GRAY":   ((0.32, 0.33, 0.38, 1.0), 0.55),
    "SCAR":   ((0.72, 0.33, 0.28, 1.0), 0.55),
    "MOUTH":  ((0.16, 0.025, 0.045, 1.0), 0.72),
}
_MATS: dict[str, bpy.types.Material] = {}


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.edit.use_global_undo = False
    _MATS.clear()
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 0.001  # 1 BU = 1 mm


def get_mat(color: str) -> bpy.types.Material:
    if color in _MATS:
        try:
            if _MATS[color].name in bpy.data.materials:
                return _MATS[color]
        except ReferenceError:
            pass
    rgba, rough = PALETTE[color]
    m = bpy.data.materials.new(f"PLA_{color}")
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = rough
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.32
    m.diffuse_color = rgba
    _MATS[color] = m
    return m


def mesh_obj(name: str, verts, faces, color: str | None = None, smooth: bool = True) -> bpy.types.Object:
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], [tuple(map(int, f)) for f in faces])
    me.validate(verbose=False)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    if color:
        ob.data.materials.append(get_mat(color))
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    return ob


def set_active(ob: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob


def apply_mod(ob: bpy.types.Object, mod: bpy.types.Modifier) -> None:
    set_active(ob)
    bpy.ops.object.modifier_apply(modifier=mod.name)


def subsurf(ob: bpy.types.Object, levels: int = 2, apply: bool = True) -> bpy.types.Object:
    m = ob.modifiers.new("Subsurf", "SUBSURF")
    m.levels = levels
    m.render_levels = levels
    if apply:
        apply_mod(ob, m)
    return ob


def voxel_remesh(ob: bpy.types.Object, voxel: float = 0.25, smooth_iter: int = 2) -> bpy.types.Object:
    set_active(ob)
    ob.data.remesh_voxel_size = float(voxel)
    ob.data.remesh_voxel_adaptivity = 0.0
    bpy.ops.object.voxel_remesh()
    for p in ob.data.polygons:
        p.use_smooth = True
    if smooth_iter > 0:
        laplacian_smooth(ob, factor=0.5, iterations=smooth_iter)
    return ob


def laplacian_smooth(ob: bpy.types.Object, factor: float = 0.5, iterations: int = 3, volume_preserve: bool = True) -> bpy.types.Object:
    m = ob.modifiers.new("Smooth", "LAPLACIANSMOOTH")
    m.lambda_factor = float(factor)
    m.iterations = int(iterations)
    m.use_volume_preserve = volume_preserve
    apply_mod(ob, m)
    return ob


def boolean(target: bpy.types.Object, tool: bpy.types.Object, op: str = "UNION", remove_tool: bool = True) -> bpy.types.Object:
    m = target.modifiers.new(f"Bool_{op}", "BOOLEAN")
    m.operation = op
    m.solver = "EXACT"
    m.object = tool
    apply_mod(target, m)
    if remove_tool:
        bpy.data.objects.remove(tool, do_unlink=True)
    return target


def join_objs(objs: list[bpy.types.Object], name: str | None = None) -> bpy.types.Object:
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    if name:
        ob.name = name
    return ob


def add_uvsphere(name: str, center, scale, color: str | None = None, segments: int = 48, rings: int = 32) -> bpy.types.Object:
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, location=tuple(center))
    ob = bpy.context.object
    ob.name = name
    ob.scale = tuple(scale)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    for p in ob.data.polygons:
        p.use_smooth = True
    if color:
        ob.data.materials.append(get_mat(color))
    return ob


def transform_obj(ob: bpy.types.Object, mat: np.ndarray | Matrix) -> bpy.types.Object:
    ob.data.transform(Matrix(mat.tolist() if isinstance(mat, np.ndarray) else mat))
    ob.data.update()
    return ob


def trs(location=(0, 0, 0), rot_euler_deg=(0, 0, 0)) -> np.ndarray:
    rx, ry, rz = [math.radians(a) for a in rot_euler_deg]
    Rx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Ry = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Rz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    M = np.eye(4)
    M[:3, :3] = Rz @ Ry @ Rx
    M[:3, 3] = np.asarray(location, dtype=float)
    return M


# ---------------------------------------------------------------------------
# Spline & sweep geometry (flame hair locks, cloud streams, cloth ribbons)
# ---------------------------------------------------------------------------
def catmull_rom(pts, samples_per_seg: int = 8) -> np.ndarray:
    P = np.asarray(pts, dtype=float)
    if len(P) < 3:
        t = np.linspace(0, 1, samples_per_seg + 1)[:, None]
        return P[0] * (1 - t) + P[-1] * t
    ext = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for s in np.linspace(0, 1, samples_per_seg, endpoint=False):
            s2, s3 = s * s, s * s * s
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * s + (2 * p0 - 5 * p1 + 4 * p2 - p3) * s2 + (-p0 + 3 * p1 - 3 * p2 + p3) * s3))
    out.append(P[-1])
    return np.asarray(out)


def rm_frames(path: np.ndarray, up_hint=(0, 1, 0), twist: float = 0.0):
    """Rotation-minimizing frames: returns tangents T, normals N, binormals B."""
    n = len(path)
    T = np.gradient(path, axis=0)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-9)
    up = np.asarray(up_hint, dtype=float)
    up = up / (np.linalg.norm(up) + 1e-9)
    N = np.zeros_like(T)
    B = np.zeros_like(T)
    # initial normal orthogonal to T0
    ref = up if abs(np.dot(up, T[0])) < 0.92 else np.array([1.0, 0.0, 0.0])
    n0 = ref - np.dot(ref, T[0]) * T[0]
    n0 /= np.linalg.norm(n0) + 1e-9
    N[0] = n0
    B[0] = np.cross(T[0], n0)
    for i in range(1, n):
        # project previous normal onto plane orthogonal to T[i]
        ni = N[i - 1] - np.dot(N[i - 1], T[i]) * T[i]
        if np.linalg.norm(ni) < 1e-8:
            ref = up if abs(np.dot(up, T[i])) < 0.92 else np.array([1.0, 0.0, 0.0])
            ni = ref - np.dot(ref, T[i]) * T[i]
        ni /= np.linalg.norm(ni)
        N[i] = ni
        B[i] = np.cross(T[i], ni)
    if twist:
        ts = np.linspace(0.0, math.radians(twist), n)
        for i, ang in enumerate(ts):
            c, s = math.cos(ang), math.sin(ang)
            ni = N[i] * c + B[i] * s
            bi = -N[i] * s + B[i] * c
            N[i], B[i] = ni, bi
    return T, N, B


def interp_param(values, n: int, knots=None) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    if v.ndim == 0:
        return np.full(n, float(v))
    xp = np.asarray(knots, dtype=float) if knots is not None else np.linspace(0.0, 1.0, len(v))
    x = np.linspace(0.0, 1.0, n)
    return np.interp(x, xp, v)


def cross_section(kind: str, sides: int) -> tuple[np.ndarray, np.ndarray]:
    """Return (u, v) in [-1, 1] for cross-section along N (width) and B (thickness)."""
    th = np.linspace(0, 2 * math.pi, sides, endpoint=False)
    if kind == "lens":
        # Pointed ridge at u=+-1 (front/back crest), rounded sides: anime hair / flame fin
        u = np.sin(th)
        v = np.sign(np.cos(th)) * (np.abs(np.cos(th)) ** 1.65)
    elif kind == "teardrop":
        u = np.sin(th) * (0.75 + 0.25 * np.cos(th))
        v = np.cos(th)
    elif kind == "flat":
        u = np.sign(np.sin(th)) * (np.abs(np.sin(th)) ** 0.35)
        v = np.sign(np.cos(th)) * (np.abs(np.cos(th)) ** 1.4)
    else:  # ellipse / puffy
        u = np.sin(th)
        v = np.cos(th)
    return u, v


def sweep(
    name: str,
    pts,
    widths,
    thicknesses=None,
    color: str | None = None,
    up_hint=(0, 1, 0),
    sides: int = 16,
    profile: str = "lens",
    samples_per_seg: int = 8,
    twist: float = 0.0,
    billow: float = 0.0,
    billow_freq: float = 3.0,
    taper_power: float = 1.0,
    min_tip: float = 0.0,
) -> bpy.types.Object:
    path = catmull_rom(pts, samples_per_seg)
    n = len(path)
    T, N, B = rm_frames(path, up_hint=up_hint, twist=twist)
    w = interp_param(widths, n)
    h = interp_param(thicknesses if thicknesses is not None else widths, n)
    ts = np.linspace(0.0, 1.0, n)
    taper = np.clip(1.0 - ts, 0.0, 1.0) ** taper_power
    w = np.maximum(w * taper, min_tip * (1 - ts) + 0.02 * ts)
    h = np.maximum(h * taper, min_tip * 0.55 * (1 - ts) + 0.02 * ts)
    if billow > 0:
        mod = 1.0 + billow * np.sin(ts * math.pi * 2.0 * billow_freq) * np.sin(ts * math.pi)
        w = w * mod
        h = h * (2.0 - mod) if profile == "lens" else h * mod
    u, v = cross_section(profile, sides)
    verts = []
    for i in range(n):
        ring = path[i][None, :] + w[i] * u[:, None] * N[i][None, :] + h[i] * v[:, None] * B[i][None, :]
        verts.append(ring)
    V = np.vstack(verts)
    faces = []
    for i in range(n - 1):
        for j in range(sides):
            j2 = (j + 1) % sides
            faces.append((i * sides + j, i * sides + j2, (i + 1) * sides + j2, (i + 1) * sides + j))
    # end caps (ngon fans via bmesh later; Blender handles ngon caps cleanly)
    faces.append(tuple(reversed(range(sides))))
    faces.append(tuple((n - 1) * sides + j for j in range(sides)))
    ob = mesh_obj(name, V, faces, color=color)
    # triangulate caps cleanly
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    return ob


def spiral_pts(center, u_dir, v_dir, n_dir, r_start: float, r_end: float, turns: float = 1.15,
               lead_in=None, axial_shift: float = 0.0, steps: int = 36) -> list:
    """Logarithmic/Archimedean spiral curl in plane(u,v) advancing along n_dir."""
    c = np.asarray(center, dtype=float)
    u = np.asarray(u_dir, dtype=float); u /= np.linalg.norm(u)
    v = np.asarray(v_dir, dtype=float); v /= np.linalg.norm(v)
    nd = np.asarray(n_dir, dtype=float); nd /= np.linalg.norm(nd)
    pts = []
    if lead_in is not None:
        pts.extend([np.asarray(p, dtype=float) for p in lead_in])
    for t in np.linspace(0, 1, steps):
        ang = turns * 2 * math.pi * t
        r = r_start * (1 - t) + r_end * t
        p = c + r * (math.cos(ang) * u + math.sin(ang) * v) + axial_shift * t * nd
        pts.append(p)
    return pts


# ---------------------------------------------------------------------------
# Studio rendering (Cycles CPU + OIDN denoise)
# ---------------------------------------------------------------------------
def setup_studio(bg=(0.055, 0.06, 0.075), floor_z: float | None = None) -> None:
    sc = bpy.context.scene
    for old in list(sc.objects):
        if old.type == "LIGHT" or old.name.startswith("_StudioFloor"):
            bpy.data.objects.remove(old, do_unlink=True)
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 56
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 6
    sc.cycles.diffuse_bounces = 3
    sc.cycles.glossy_bounces = 3
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    world = bpy.data.worlds.new("StudioWorld")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.22, 0.24, 0.28, 1.0)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.60
    sc.world = world

    def area(name, loc, energy, size, target, rgb=(1, 1, 1)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = energy
        ld.shape = "DISK"
        ld.size = size
        ld.color = rgb
        lo = bpy.data.objects.new(name, ld)
        bpy.context.collection.objects.link(lo)
        lo.location = loc
        lo["base_off"] = list(Vector(loc) - Vector(target))
        d = Vector(target) - Vector(loc)
        lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()

    area("Key", (70, 150, 170), 28000, 110, (0, 0, 90), (1.0, 0.96, 0.92))
    area("Fill", (-110, 130, 90), 16000, 120, (0, 0, 90), (0.88, 0.93, 1.0))
    area("Rim", (30, -120, 190), 32000, 80, (0, 0, 110), (1.0, 1.0, 1.0))

    if floor_z is not None:
        bpy.ops.mesh.primitive_plane_add(size=1200, location=(0, 0, floor_z))
        pl = bpy.context.object
        pl.name = "_StudioFloor"
        m = bpy.data.materials.new("_FloorMat")
        m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*bg, 1.0)
        m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.85
        pl.data.materials.append(m)
        pl["studio_helper"] = True


def render_sheet(objs: list[bpy.types.Object], out_path: str, views: list[tuple[str, tuple, tuple, float]],
                 tile=(520, 620), cols: int | None = None, samples: int = 48, floor_z: float | None = None,
                 view_objs: list[list[bpy.types.Object]] | None = None) -> None:
    """Render several orthographic views with Cycles and assemble a PNG contact sheet.

    views: list of (label, cam_location, look_at, ortho_scale_mm)
    """
    from PIL import Image, ImageDraw, ImageFont

    # hide everything first
    for o in bpy.context.scene.objects:
        if o.type == "MESH":
            o.hide_render = True
    for o in objs:
        o.hide_render = False
    setup_studio(floor_z=floor_z)
    sc = bpy.context.scene
    sc.cycles.samples = samples
    sc.render.resolution_x, sc.render.resolution_y = tile
    sc.render.image_settings.file_format = "PNG"
    sc.render.film_transparent = False

    cam_d = bpy.data.cameras.new("_Cam")
    cam_d.type = "ORTHO"
    cam_d.clip_start = 0.1
    cam_d.clip_end = 5000.0
    cam = bpy.data.objects.new("_Cam", cam_d)
    bpy.context.collection.objects.link(cam)
    sc.camera = cam

    tiles = []
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    for idx, (label, loc, target, ortho) in enumerate(views):
        if view_objs is not None:
            for o in bpy.context.scene.objects:
                if o.type == "MESH":
                    o.hide_render = True
            for o in view_objs[idx]:
                o.hide_render = False
        # scale lights with subject scale
        k = ortho / 200.0
        for lo in [o for o in sc.objects if o.type == "LIGHT" and "base_off" in o]:
            base = Vector(lo["base_off"])
            t = Vector(target)
            lo.location = t + base * k
            d = t - lo.location
            lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
            lo.data.size = {"Key": 90, "Fill": 100, "Rim": 80}[lo.data.name.split(".")[0]] * k
            dist2 = max((lo.location - t).length_squared, 1.0)
            lo.data.energy = {"Key": 16.0, "Fill": 9.0, "Rim": 22.0}[lo.data.name.split(".")[0]] * dist2
        cam.location = loc
        direction = Vector(target) - Vector(loc)
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        cam_d.ortho_scale = ortho
        tmp = out.parent / f"_tile_{idx}.png"
        sc.render.filepath = str(tmp)
        bpy.ops.render.render(write_still=True)
        im = Image.open(tmp).convert("RGB")
        draw = ImageDraw.Draw(im)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        except Exception:
            font = ImageFont.load_default()
        draw.text((14, 12), label, fill=(255, 214, 110), font=font)
        tiles.append(im)
        tmp.unlink(missing_ok=True)

    # remove studio helpers so next call starts clean
    for o in list(sc.objects):
        if o.type in {"LIGHT", "CAMERA"} or o.get("studio_helper"):
            bpy.data.objects.remove(o, do_unlink=True)

    n = len(tiles)
    c = cols or min(n, 4)
    r = math.ceil(n / c)
    tw, th = tile
    header = 44
    sheet = Image.new("RGB", (c * tw, header + r * th), (18, 20, 26))
    dr = ImageDraw.Draw(sheet)
    try:
        tf = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
    except Exception:
        tf = ImageFont.load_default()
    dr.text((18, 10), "LUFFY GEAR 5 NIKA — NO-AMS 47-part kit (~250 mm)", fill=(245, 245, 245), font=tf)
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % c) * tw, header + (i // c) * th))
    sheet.save(out)
    # restore visibility
    for o in objs:
        o.hide_render = False


def obj_to_trimesh(ob: bpy.types.Object):
    import trimesh
    me = ob.data
    me.calc_loop_triangles()
    verts = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", verts)
    verts = verts.reshape(-1, 3)
    M = np.array(ob.matrix_world)
    verts = verts @ M[:3, :3].T + M[:3, 3]
    faces = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", faces)
    faces = faces.reshape(-1, 3)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def export_stl(ob: bpy.types.Object, path: str) -> None:
    import trimesh
    tm = obj_to_trimesh(ob)
    tm.export(path)


# ---------------------------------------------------------------------------
# Fast watertight CSG via manifold3d (milliseconds instead of Blender Exact)
# ---------------------------------------------------------------------------
def to_manifold(ob: bpy.types.Object):
    import manifold3d as m3d
    me = ob.data
    me.calc_loop_triangles()
    M = np.array(ob.matrix_world)
    verts = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", verts)
    verts = verts.reshape(-1, 3)
    if not np.allclose(M, np.eye(4)):
        verts = verts @ M[:3, :3].T.astype(np.float32) + M[:3, 3].astype(np.float32)
    faces = np.empty(len(me.loop_triangles) * 3, dtype=np.uint32)
    me.loop_triangles.foreach_get("vertices", faces)
    faces = faces.reshape(-1, 3)
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    area2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    faces = np.ascontiguousarray(faces[area2 > 1e-9], dtype=np.uint32)
    m = m3d.Mesh(vert_properties=np.ascontiguousarray(verts, dtype=np.float32), tri_verts=faces)
    man = m3d.Manifold(m)
    if man.status() != m3d.Error.NoError:
        # fallback: fine voxel remesh in Blender heals stray non-manifold edges
        cp = bpy.data.objects.new(ob.name + "_heal", ob.data.copy())
        bpy.context.collection.objects.link(cp)
        cp.matrix_world = ob.matrix_world.copy()
        voxel_remesh(cp, voxel=0.20, smooth_iter=0)
        me2 = cp.data; me2.calc_loop_triangles()
        v2 = np.array([v.co[:] for v in me2.vertices], dtype=np.float32)
        f2 = np.array([t.vertices[:] for t in me2.loop_triangles], dtype=np.uint32)
        bpy.data.objects.remove(cp, do_unlink=True)
        m2 = m3d.Mesh(vert_properties=v2, tri_verts=f2)
        man = m3d.Manifold(m2)
        if man.status() != m3d.Error.NoError:
            raise RuntimeError(f"to_manifold({ob.name}) failed even after heal: {man.status()}")
    return man


def from_manifold(man, name: str, color: str | None = None) -> bpy.types.Object:
    m = man.to_mesh()
    verts = np.asarray(m.vert_properties)[:, :3]
    faces = np.asarray(m.tri_verts)
    return mesh_obj(name, verts, faces, color=color)


def m_bool(target: bpy.types.Object, tool: bpy.types.Object, op: str = "UNION", remove_tool: bool = True) -> bpy.types.Object:
    a = to_manifold(target)
    b = to_manifold(tool)
    if op == "UNION":
        r = a + b
    elif op == "DIFFERENCE":
        r = a - b
    else:
        r = a ^ b
    color = target.data.materials[0].name.replace("PLA_", "") if target.data.materials else None
    name = target.name
    if remove_tool:
        bpy.data.objects.remove(tool, do_unlink=True)
    bpy.data.objects.remove(target, do_unlink=True)
    ob = from_manifold(r, name, color)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    return ob


def m_union_list(objs: list[bpy.types.Object], name: str, color: str, voxel: float = 0.0, smooth_iter: int = 1) -> bpy.types.Object:
    import manifold3d as m3d
    mans = [to_manifold(o) for o in objs]
    res = mans[0]
    for i in range(1, len(mans), 6):
        grp = m3d.Manifold.batch_boolean(mans[i:i + 6], m3d.OpType.Add) if len(mans[i:i + 6]) > 1 else mans[i]
        res = res + grp
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    ob = from_manifold(res, name, color)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    if voxel > 0:
        ob = voxel_remesh(ob, voxel=voxel, smooth_iter=smooth_iter)
    return ob


def add_cyl_d(name: str, base, direction, radius: float, length: float, flat: float = 0.70,
              color: str | None = None, chamfer: float = 0.35, sides: int = 32) -> bpy.types.Object:
    """D-profiled anti-rotation peg / socket along direction with entry chamfer."""
    import manifold3d as m3d
    d = np.asarray(direction, float); d /= np.linalg.norm(d)
    b = np.asarray(base, float)
    up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(up, d); u /= np.linalg.norm(u)
    v = np.cross(d, u)
    th = np.linspace(0, 2 * math.pi, sides, endpoint=False)
    ring = []
    for a in th:
        cu, sv = math.cos(a), math.sin(a)
        if cu > flat:
            cu = flat  # D-flat
        ring.append((radius * cu, radius * sv))
    sec = np.array(ring, dtype=np.float32)
    # clip D-flat cleanly on 2D cross-section via manifold CrossSection polygon
    pts2 = []
    for a in th:
        x, y = radius * math.cos(a), radius * math.sin(a)
        pts2.append((min(x, radius * flat), y))
    cs = m3d.CrossSection([np.array(pts2, dtype=np.float64)])
    c0 = cs.extrude(max(length - chamfer, 0.1))
    # chamfered tip via scaled hull approximation (second short frustum)
    cs_tip = cs.scale(1.0 - chamfer / max(radius, 0.5))
    # build rings manually for exact chamfer
    rings_z = [(0.0, 1.0 - (chamfer / max(radius, 0.5)) * 0.6), (chamfer, 1.0), (length, 1.0)]
    V = []
    for z, sc in rings_z:
        for x, y in pts2:
            pt = b + d * z + u * (x * sc) + v * (y * sc)
            V.append(pt)
    n = len(pts2)
    F = [tuple(reversed(range(n))), tuple(2 * n + j for j in range(n))]
    for r in range(2):
        for j in range(n):
            j2 = (j + 1) % n
            F.append((r * n + j, r * n + j2, (r + 1) * n + j2, (r + 1) * n + j))
    ob = mesh_obj(name, V, F, color=color, smooth=False)
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data); bm.free()
    return ob


def clone_obj(ob: bpy.types.Object, name: str | None = None) -> bpy.types.Object:
    me = ob.data.copy()
    me.transform(ob.matrix_world)
    new = bpy.data.objects.new(name or (ob.name + "_copy"), me)
    bpy.context.scene.collection.objects.link(new)
    return new


def dilate_man(m: m3d.Manifold, gap: float) -> m3d.Manifold:
    """Approximate outward offset by `gap` mm along smooth vertex normals (for joint clearances)."""
    import trimesh
    import manifold3d as m3d
    me = m.to_mesh()
    v = np.asarray(me.vert_properties[:, :3], dtype=np.float64)
    f = np.asarray(me.tri_verts, dtype=np.int64)
    tm = trimesh.Trimesh(vertices=v, faces=f, process=True)
    vn = np.asarray(tm.vertex_normals)
    v2 = np.asarray(tm.vertices) + vn * gap
    f2 = np.asarray(tm.faces)
    return m3d.Manifold(m3d.Mesh(
        vert_properties=np.ascontiguousarray(v2, dtype=np.float32),
        tri_verts=np.ascontiguousarray(f2, dtype=np.uint32),
    ))


def solidify_apply(ob: bpy.types.Object, thickness: float = 1.5, offset: float = 1.0) -> bpy.types.Object:
    mod = ob.modifiers.new("Solidify", "SOLIDIFY")
    mod.thickness = thickness
    mod.offset = offset
    mod.use_even_offset = False
    mod.use_rim = True
    apply_mod(ob, mod)
    return ob
