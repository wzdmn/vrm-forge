#!/usr/bin/env python3
"""Skirt weight fix for assembled head/body characters (fix3 + panel rule).

Run-01 fix3 rule: hip-band verts (Y 0.36..0.62) with arm/hand weight > 0.02
AND core (Hips/legs/Spine) weight >= 0.10 get arm/hand weight stripped to
their own non-arm weights. The core test protects hands/forearms (~0 core).

Assembled character failure (2026-12-11): the skirt side panels are navy
verts with core weight ~0 and arm/hand weight ~1.0 (140 verts, Y 0.47..0.62,
|Z| <= 0.13, X >= -0.01). Fix3 skipped them, so T-pose normalisation dragged
the panels into a long navy sheet (triangle edges up to 0.249 m) while the
skirt recheck still passed (its mask only samples Hips/UpLeg-dominant verts).
Panel rule: navy skirt-coloured verts in the same band/region with arm/hand
weight > 0.5 and core < 0.10 get arm/hand weight moved to Hips + same-side
UpLeg. Colour + region exclude hands (skin, |Z| ~0.155), forearms (skin/
white sleeve) and twin-tails (X < -0.02, |Z| up to 0.219).

Seam cut: the body mesh is fused where forearm/hand touches the skirt, so
panel verts share triangles with hand verts. Keeping those triangles stretches
them into wing sheets in T-pose (edges up to 0.349 m). Triangles joining a
panel-rule vert to an arm/hand-dominant vert are deleted (contact seam; the
hole sits under the arm/skirt contact). Face count drops by the cut count.

Usage: python3 skirt_fix_asm.py <rigged.glb> [out.glb]
Default out: <name>-fixed.<ext>. 0 Tripo credits.
"""
import io
import json
import struct
import sys

import numpy as np
from PIL import Image

COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
        5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
CORE_NAMES = ("mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
              "mixamorig:LeftLeg", "mixamorig:RightLeg",
              "mixamorig:Spine", "mixamorig:Spine1", "mixamorig:Spine2")


def load_glb(path):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    clen, _ = struct.unpack("<II", data[12:20])
    js = json.loads(bytes(data[20:20 + clen]))
    off = 20 + clen
    blen, _ = struct.unpack("<II", data[off:off + 8])
    return js, data, off + 8


def acc(js, buf, idx):
    a = js["accessors"][idx]
    bv = js["bufferViews"][a["bufferView"]]
    comp, size = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    stride = bv.get("byteStride", size * n)
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    out = np.empty((a["count"], n), dtype=np.float64)
    for i in range(a["count"]):
        out[i] = struct.unpack_from("<" + comp * n, buf, start + i * stride)
    return out


def vertex_colors(js, buf, prim, uv):
    mat = js["materials"][prim["material"]]
    tex = js["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    im = js["images"][tex["source"]]
    bv = js["bufferViews"][im["bufferView"]]
    raw = buf[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    img = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB")).astype(int)
    h, w, _ = img.shape
    px = np.clip((uv[:, 0] * (w - 1)).astype(int), 0, w - 1)
    py = np.clip(((1 - uv[:, 1]) * (h - 1)).astype(int), 0, h - 1)
    return img[py, px]


def fix(path, out=None):
    js, data, bin_off = load_glb(path)
    buf = bytes(data[bin_off:])
    # Body mesh carries the skirt (assembled: meshes[0] named "body").
    mesh = next((m for m in js["meshes"] if m.get("name") == "body"), js["meshes"][0])
    prim = mesh["primitives"][0]
    pos = acc(js, buf, prim["attributes"]["POSITION"])
    uv = acc(js, buf, prim["attributes"]["TEXCOORD_0"])
    joints = acc(js, buf, prim["attributes"]["JOINTS_0"]).astype(int)
    weights = acc(js, buf, prim["attributes"]["WEIGHTS_0"])
    cols = vertex_colors(js, buf, prim, uv)
    jn = [js["nodes"][j].get("name", "") for j in js["skins"][0]["joints"]]
    armhand = {i for i, n in enumerate(jn)
               if any(k in n for k in ("Arm", "Hand", "Shoulder"))}
    core = {i for i, n in enumerate(jn) if n in CORE_NAMES}
    hips_idx = jn.index("mixamorig:Hips")
    upleg_idx = {1: jn.index("mixamorig:RightUpLeg"),
                 -1: jn.index("mixamorig:LeftUpLeg")}
    corew = np.zeros(len(pos))
    ahw = np.zeros(len(pos))
    for k in range(4):
        corew += np.where(np.isin(joints[:, k], list(core)), weights[:, k], 0)
        ahw += np.where(np.isin(joints[:, k], list(armhand)), weights[:, k], 0)
    band = (pos[:, 1] > 0.36) & (pos[:, 1] < 0.62)
    cand_core = band & (ahw > 0.02) & (corew >= 0.10)
    navy = ((cols[:, 2] > cols[:, 0] + 15) & (cols[:, 2] > 50)
            & (cols[:, 0] < 110) & (cols[:, 1] < 130))
    cand_panel = (band & navy & (pos[:, 0] >= -0.01)
                  & (np.abs(pos[:, 2]) <= 0.13) & (ahw > 0.5) & (corew < 0.10))
    print(f"{path.split('/')[-1]}: core-rule candidates={int(cand_core.sum())} "
          f"panel-rule candidates={int(cand_panel.sum())}")
    new_j = joints.copy()
    new_w = weights.copy()
    fixed_core = fixed_panel = 0
    for i in np.where(cand_core | cand_panel)[0]:
        hw = sum(new_w[i, k] for k in range(4) if new_j[i, k] in armhand)
        if hw <= 0:
            continue
        # current non-arm weights as dict joint->weight
        keep = {}
        for k in range(4):
            if new_j[i, k] not in armhand and new_w[i, k] > 0:
                keep[int(new_j[i, k])] = keep.get(int(new_j[i, k]), 0.0) + float(new_w[i, k])
        if cand_panel[i] and not cand_core[i]:
            side = 1 if pos[i, 2] >= 0 else -1
            keep[hips_idx] = keep.get(hips_idx, 0.0) + hw * 0.5
            keep[upleg_idx[side]] = keep.get(upleg_idx[side], 0.0) + hw * 0.5
            fixed_panel += 1
        elif keep:
            tot = sum(keep.values())
            for j in keep:
                keep[j] += hw * keep[j] / tot
            fixed_core += 1
        else:
            keep[hips_idx] = hw
            fixed_core += 1
        items = sorted(keep.items(), key=lambda kv: -kv[1])[:4]
        total = sum(w for _, w in items)
        for k in range(4):
            if k < len(items):
                new_j[i, k] = items[k][0]
                new_w[i, k] = items[k][1] / total
            else:
                new_j[i, k] = hips_idx
                new_w[i, k] = 0.0
    print(f"  fixed core-rule verts: {fixed_core}, panel-rule verts: {fixed_panel}")
    # Seam cut: delete body triangles joining panel verts to arm/hand verts.
    tris = acc(js, buf, prim["indices"]).astype(int).reshape(-1, 3)
    # After the weight fix, panel verts are core-dominant. Cut every band
    # triangle joining an arm/hand-dominant vert to a core-dominant vert:
    # that is the fused arm/skirt contact seam (224 panel-arm + ~11
    # skin-arm/core triangles on the assembled character).
    new_corew = np.zeros(len(pos))
    new_ahw = np.zeros(len(pos))
    for k in range(4):
        new_corew += np.where(np.isin(new_j[:, k], list(core)), new_w[:, k], 0)
        new_ahw += np.where(np.isin(new_j[:, k], list(armhand)), new_w[:, k], 0)
    arm_dom = (new_ahw > 0.5) & band
    core_dom = (new_corew > 0.5) & band
    keep_tri = np.ones(len(tris), dtype=bool)
    for ti, tri in enumerate(tris):
        if arm_dom[tri].any() and core_dom[tri].any():
            keep_tri[ti] = False
    cut_n = int((~keep_tri).sum())
    print(f"  seam-cut triangles: {cut_n} of {len(tris)}")
    tris = tris[keep_tri]
    j_acc = js["accessors"][prim["attributes"]["JOINTS_0"]]
    w_acc = js["accessors"][prim["attributes"]["WEIGHTS_0"]]
    jb = js["bufferViews"][j_acc["bufferView"]]
    wb = js["bufferViews"][w_acc["bufferView"]]
    j_start = bin_off + jb.get("byteOffset", 0) + j_acc.get("byteOffset", 0)
    w_start = bin_off + wb.get("byteOffset", 0) + w_acc.get("byteOffset", 0)
    for i in range(len(new_j)):
        struct.pack_into("<4B", data, j_start + i * 4, *[int(x) for x in new_j[i]])
        struct.pack_into("<4f", data, w_start + i * 16, *[float(x) for x in new_w[i]])
    # Rewrite indices accessor in place (shrinks; trailing bytes unused),
    # then rebuild GLB with updated JSON counts.
    i_acc = js["accessors"][prim["indices"]]
    ib = js["bufferViews"][i_acc["bufferView"]]
    i_start = bin_off + ib.get("byteOffset", 0) + i_acc.get("byteOffset", 0)
    flat = tris.reshape(-1)
    comp_fmt = {5123: "H", 5125: "I"}[i_acc["componentType"]]
    struct.pack_into(f"<{len(flat)}{comp_fmt}", data, i_start, *[int(x) for x in flat])
    i_acc["count"] = int(len(flat))
    ib["byteLength"] = int(len(flat) * struct.calcsize(comp_fmt))
    bin_chunk = bytes(data[bin_off:])
    jbytes = json.dumps(js, separators=(",", ":")).encode("utf-8")
    while len(jbytes) % 4:
        jbytes += b" "
    header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jbytes) + 8 + len(bin_chunk))
    data = (header + struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
            + struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk)
    if out is None:
        out = path.rsplit(".", 1)[0] + "-fixed." + path.rsplit(".", 1)[1]
    with open(out, "wb") as f:
        f.write(data)
    print(f"  wrote {out}")
    return out


if __name__ == "__main__":
    fix(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
