import bpy
import numpy as np
import trimesh
from blib import obj_to_trimesh, to_manifold

bpy.ops.wm.open_mainfile(filepath="work/sculpt.blend")
skip = {"eye_laugh_-1", "eye_laugh_1"}
objs = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.name.startswith("_") and o.name not in skip]

mans = {}
print("=== PARTS ===")
for o in objs:
    m = to_manifold(o)
    mans[o.name] = m
    tm = obj_to_trimesh(o)
    comps = len(tm.split(only_watertight=False))
    print(f"{o.name:18s} status={str(m.status()):12s} genus={m.genus():4d} comps={comps:2d} vol={m.volume():9.1f} wt={tm.is_watertight}")

print("\n=== COLLISIONS (> 0.05 mm^3) ===")
names = list(mans)
bbs = {n: mans[n].bounding_box() for n in names}
def bb_overlap(a, b):
    return all(a[i] < b[i+3] and b[i] < a[i+3] for i in range(3))
count = 0
for i in range(len(names)):
    for j in range(i+1, len(names)):
        a, b = names[i], names[j]
        if not bb_overlap(bbs[a], bbs[b]):
            continue
        v = (mans[a] ^ mans[b]).volume()
        if v > 0.05:
            count += 1
            print(f"{a:18s} x {b:18s} : {v:9.2f} mm^3")
print("total colliding pairs:", count)
