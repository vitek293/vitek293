import pickle
import numpy as np
import bpy
from blib import obj_to_trimesh

bpy.ops.wm.open_mainfile(filepath="work/sculpt.blend")
out = {}
for o in bpy.context.scene.objects:
    if o.type != "MESH" or o.name.startswith("_"):
        continue
    tm = obj_to_trimesh(o)
    out[o.name] = (np.asarray(tm.vertices, dtype=np.float32), np.asarray(tm.faces, dtype=np.uint32))
with open("work/raw_meshes.pkl", "wb") as f:
    pickle.dump(out, f, protocol=4)
print("dumped", len(out), "meshes,", sum(len(v[1]) for v in out.values()), "tris")
