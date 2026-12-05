import time
from blib import reset_scene, render_sheet
from head import build_head, build_laugh_eye
from hair import build_hair

t0 = time.time()
reset_scene()
parts = build_head("open")
print(f"head: {time.time()-t0:.1f}s", flush=True)
t1 = time.time()
wig = build_hair(parts["skin"])
print(f"hair: {time.time()-t1:.1f}s", flush=True)
base = [parts["skin"], wig, parts["liner"], parts["teeth_u"], parts["teeth_l"], parts["tongue"], *parts["scar"], *parts["brows"]]
laugh_eyes = [build_laugh_eye(-1), build_laugh_eye(1)]
objs = [*base, *parts["eyes"]]
render_sheet(
    objs, "work/head_hair_v4.png",
    views=[
        ("FRONT — open Nika rings", (0, 180, 24), (0, 0, 23), 58),
        ("FRONT — laughing ^ ^ swap", (0, 180, 18), (0, 0, 17), 36),
        ("3/4 RIGHT", (-95, 150, 36), (0, 0, 23), 58),
        ("3/4 LEFT", (95, 150, 34), (0, 0, 23), 58),
        ("PROFILE", (-170, 0, 22), (0, 0, 22), 58),
        ("BACK", (0, -180, 26), (0, 0, 23), 58),
    ],
    tile=(480, 540), cols=3, samples=48,
    view_objs=[objs, [*base, *laugh_eyes], objs, objs, objs, objs],
)
print(f"total {time.time()-t0:.1f}s")
