from blib import render_sheet
from figure import build_all, flatten

parts = build_all()
objs = flatten(parts, laugh=False)
render_sheet(
    objs, "work/full_v1.png",
    views=[
        ("FRONT", (0, 430, 132), (4, 0, 124), 258),
        ("3/4 RIGHT (fist side)", (-250, 350, 150), (4, 0, 124), 258),
        ("3/4 LEFT (open hand)", (250, 350, 150), (4, 0, 124), 258),
        ("SIDE", (-430, 0, 132), (4, 0, 124), 258),
        ("BACK", (0, -430, 135), (4, 0, 124), 258),
        ("LOW HERO 3/4", (180, 380, 95), (4, 0, 132), 258),
    ],
    tile=(520, 640), cols=3, samples=48,
)
