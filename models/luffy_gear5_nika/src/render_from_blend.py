"""Fast re-render of the cached work/sculpt.blend without rebuilding the sculpt."""
import sys
import bpy
from blib import render_sheet

bpy.ops.wm.open_mainfile(filepath="work/sculpt.blend")

out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "work/full_v3.png"
objs = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.name.startswith("_") and not o.name.startswith("eye_laugh")]
# exclude laugh-eye alternates by exact names if present
laugh_names = {"eye_laugh_-1", "eye_laugh_1"}
objs = [o for o in objs if o.name not in laugh_names]
print("Rendering", len(objs), "objects:", [o.name for o in objs][:12], "...")
render_sheet(
    objs, out,
    views=[
        ("FRONT", (0, 430, 132), (4, 0, 124), 258),
        ("3/4 RIGHT (fist side)", (-250, 350, 150), (4, 0, 124), 258),
        ("3/4 LEFT (open hand)", (250, 350, 150), (4, 0, 124), 258),
        ("SIDE", (-430, 0, 132), (4, 0, 124), 258),
        ("BACK", (0, -430, 135), (4, 0, 124), 258),
        ("TORSO / FACE close-up", (110, 290, 170), (4, 4, 150), 105),
    ],
    tile=(520, 640), cols=3, samples=48,
)
