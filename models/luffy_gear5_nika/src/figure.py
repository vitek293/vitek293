"""Assemble the complete Gear 5 Nika sculpt (all color components in world coordinates)."""
import time
from blib import reset_scene, transform_obj
from head import build_head, build_laugh_eye
from hair import build_hair
from body import build_body, HEAD_MAT
from clothes import build_shirt, build_shorts, build_sash, build_hat, clearance_of
from clouds import build_hagoromo, build_base, build_heel_wisp


def build_all(log=print):
    t0 = time.time()
    reset_scene()
    hp = build_head("open")
    wig = build_hair(hp["skin"])
    laugh_eyes = [build_laugh_eye(-1), build_laugh_eye(1)]
    head_open = [hp["skin"], wig, hp["liner"], hp["teeth_u"], hp["teeth_l"], hp["tongue"], *hp["scar"], *hp["brows"], *hp["eyes"]]
    head_laugh = [hp["skin"], wig, hp["liner"], hp["teeth_u"], hp["teeth_l"], hp["tongue"], *hp["scar"], *hp["brows"], *laugh_eyes]
    for o in set(head_open + head_laugh):
        transform_obj(o, HEAD_MAT)
    log(f"[1/5] head + hair: {time.time()-t0:.1f}s")

    t1 = time.time()
    b = build_body()
    log(f"[2/5] body: {time.time()-t1:.1f}s")

    t1 = time.time()
    shirt, buttons = build_shirt(b["torso"], b["arm_R"], b["arm_L"])
    log(f"[3/5] shirt: {time.time()-t1:.1f}s")

    t1 = time.time()
    shorts = build_shorts(b["leg_R"], b["leg_L"], b["torso"])
    sash, knot, tail1, tail2 = build_sash(shorts)
    log(f"[4/5] shorts + sash: {time.time()-t1:.1f}s")

    t1 = time.time()
    hat_straw, hat_band, cord1, cord2, bow = build_hat(b["torso"])
    # ensure hat doesn't intersect shirt back
    hat_straw = __import__("blib").m_bool(hat_straw, clearance_of(shirt, 0.25, "_hat_shirt_clr"), "DIFFERENCE")
    hat_band = __import__("blib").m_bool(hat_band, clearance_of(shirt, 0.25, "_hat_shirt_clr2"), "DIFFERENCE")
    hag = build_hagoromo()
    sr_l = b["sandals"][1]  # +X supporting leg ("L" key in JOINTS)
    base = build_base(sr_l, None)
    wisp = build_heel_wisp(b["leg_R"])
    log(f"[5/5] hat + clouds: {time.time()-t1:.1f}s")

    parts = {
        "head_skin": hp["skin"], "hair": wig, "mouth": hp["liner"],
        "teeth_u": hp["teeth_u"], "teeth_l": hp["teeth_l"], "tongue": hp["tongue"],
        "eye_scar": hp["scar"], "brows": hp["brows"], "eyes_open": hp["eyes"], "eyes_laugh": laugh_eyes,
        "torso": b["torso"], "arm_R": b["arm_R"], "arm_L": b["arm_L"],
        "leg_R": b["leg_R"], "leg_L": b["leg_L"], "chest_scar": b["scars"],
        "sandal_R": b["sandals"][0], "sandal_L": b["sandals"][1], "straps": b["straps"],
        "shirt": shirt,
        "buttons": buttons, "shorts": shorts, "sash": sash, "knot": knot, "tail1": tail1, "tail2": tail2,
        "hat_straw": hat_straw, "hat_band": hat_band, "cords": [cord1, cord2], "bow": bow,
        "hagoromo": hag, "base": base, "wisp": wisp,
    }
    log(f"TOTAL build: {time.time()-t0:.1f}s")
    return parts


def flatten(parts, laugh=False):
    out = []
    for k, v in parts.items():
        if k == "eyes_open" and laugh:
            continue
        if k == "eyes_laugh" and not laugh:
            continue
        out.extend(v if isinstance(v, list) else [v])
    return out


if __name__ == "__main__":
    import bpy
    parts = build_all()
    bpy.data.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath="work/sculpt.blend", compress=True)
    print("Saved work/sculpt.blend")
