import time
from blib import reset_scene, render_sheet, transform_obj
from head import build_head
from hair import build_hair
from body import build_body, HEAD_MAT

t0 = time.time()
reset_scene()
hp = build_head("open")
wig = build_hair(hp["skin"])
head_objs = [hp["skin"], wig, hp["liner"], hp["teeth_u"], hp["teeth_l"], hp["tongue"], *hp["scar"], *hp["brows"], *hp["eyes"]]
for o in head_objs:
    transform_obj(o, HEAD_MAT)
print(f"head+hair: {time.time()-t0:.1f}s", flush=True)
t1 = time.time()
b = build_body()
print(f"body: {time.time()-t1:.1f}s", flush=True)
objs = [*head_objs, b["torso"], b["arm_R"], b["arm_L"], b["leg_R"], b["leg_L"], *b["sandals"], *b["straps"], *b["scars"]]
render_sheet(
    objs, "work/body_v1.png",
    views=[
        ("FRONT", (0, 420, 120), (0, 5, 115), 225),
        ("3/4 RIGHT", (-230, 350, 150), (0, 5, 115), 225),
        ("3/4 LEFT", (240, 340, 145), (0, 5, 115), 225),
        ("SIDE", (-400, 0, 120), (0, 5, 115), 225),
        ("BACK", (0, -420, 125), (0, 5, 115), 225),
        ("HAND / FIST detail", (140, 260, 200), (8, 20, 153), 85),
    ],
    tile=(500, 620), cols=3, samples=48,
)
print(f"total {time.time()-t0:.1f}s")
