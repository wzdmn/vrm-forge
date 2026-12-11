#!/usr/bin/env python3
"""Shared minimal GLB loader for head-body assembly work (0 credits).
Single-mesh Tripo GLBs: POSITION / NORMAL / TEXCOORD_0 / indices + baseColor texture.
"""
import io, json, struct
import numpy as np
from PIL import Image

COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
        5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    clen = struct.unpack("<I", data[12:16])[0]
    js = json.loads(data[20:20 + clen])
    off = 20 + clen
    blen = struct.unpack("<I", data[off:off + 4])[0]
    return js, data[off + 8:off + 8 + blen]


def read_acc(js, binchunk, idx):
    a = js["accessors"][idx]
    bv = js["bufferViews"][a["bufferView"]]
    fmt, sz = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride", sz * n)
    arr = np.frombuffer(binchunk, dtype=np.dtype(fmt).newbyteorder("<"),
                        count=a["count"] * n, offset=start)
    if stride != sz * n:
        arr = arr.reshape(a["count"], stride // sz)[:, :n].reshape(-1)
    return arr.reshape(a["count"], n).astype(np.float64)


def tex_color(img, uv):
    h, w, _ = img.shape
    x = np.clip((uv[:, 0] * w).astype(int), 0, w - 1)
    y = np.clip(((1 - uv[:, 1]) * h).astype(int), 0, h - 1)
    return img[y, x]


def classify(rgb):
    """Per-vertex color class from baseColor texture (same rules as analyze.py)."""
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    hair = (r > 130) & (r < 220) & (g > 120) & (g < 205) & (b > 180) & (b < 250) & (b > r + 10)
    skin = (r > 195) & (g > 150) & (g < 215) & (b > 130) & (b < 205) & (r > g) & (g > b)
    out = np.full(len(rgb), "other", dtype=object)
    out[hair] = "hair"
    out[skin] = "skin"
    return out


def load(path):
    """Return (js, binchunk, pos, nrm, uv, idx, cls, tex)."""
    js, binchunk = load_glb(path)
    prim = js["meshes"][0]["primitives"][0]
    pos = read_acc(js, binchunk, prim["attributes"]["POSITION"])
    nrm = read_acc(js, binchunk, prim["attributes"]["NORMAL"]) \
        if "NORMAL" in prim["attributes"] else None
    uv = read_acc(js, binchunk, prim["attributes"]["TEXCOORD_0"])
    idx = read_acc(js, binchunk, prim["indices"]).astype(int).ravel()
    mat = js["materials"][prim["material"]]
    tex_idx = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    img_idx = js["textures"][tex_idx]["source"]
    im = js["images"][img_idx]
    bv = js["bufferViews"][im["bufferView"]]
    raw = binchunk[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    tex = np.array(Image.open(io.BytesIO(raw)).convert("RGB"))
    cls = classify(tex_color(tex, uv))
    return js, binchunk, pos, nrm, uv, idx, cls, tex
