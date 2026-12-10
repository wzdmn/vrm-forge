"""Split run-01 fixed rigged GLB into parts by triangle-centroid rules.
Pure glTF edit: attributes are copied verbatim, nothing is recomputed.
Parts: eyeA, eyeB, mouth, hair, skirt, body (+face is part of body mesh).
Writes: segmented.glb + assignment report JSON.
"""
import json, struct, sys
import numpy as np

import os
if len(sys.argv) < 3:
    print("Usage: python3 split.py <rigged.glb> <outdir>")
    print("  Splits a single-mesh Tripo rigged GLB into eyeA/eyeB/mouth/hair/skirt/body")
    print("  parts by triangle-centroid rules. Writes segmented.glb, split_report.json,")
    print("  pos.npy and part_*_orig_idx.npy / part_*_tris.npy into <outdir>. 0 credits.")
    raise SystemExit(2)
SRC = sys.argv[1]
OUTDIR = sys.argv[2]
os.makedirs(OUTDIR, exist_ok=True)
OUT = os.path.join(OUTDIR, "segmented.glb")
REP = os.path.join(OUTDIR, "split_report.json")

data = open(SRC, "rb").read()
jlen = struct.unpack("<I", data[12:16])[0]
gltf = json.loads(data[20:20+jlen])
off = 20 + jlen
blen = struct.unpack("<I", data[off:off+4])[0]
binchunk = data[off+8:off+8+blen]

def acc_data(idx):
    a = gltf["accessors"][idx]
    bv = gltf["bufferViews"][a["bufferView"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    n = a["count"]
    comp = {5126: ("f4",4), 5123: ("u2",2), 5125: ("u4",4), 5121: ("u1",1)}[a["componentType"]]
    ncomp = {"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4,"MAT4":16}[a["type"]]
    arr = np.frombuffer(binchunk, dtype=np.dtype(comp[0]), count=n*ncomp, offset=start)
    return arr.reshape(n, ncomp) if ncomp > 1 else arr

prim = gltf["meshes"][0]["primitives"][0]
pos = acc_data(prim["attributes"]["POSITION"]).astype(np.float64)
nrm = acc_data(prim["attributes"]["NORMAL"]).astype(np.float64)
uv = acc_data(prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
joints = acc_data(prim["attributes"]["JOINTS_0"])
weights = acc_data(prim["attributes"]["WEIGHTS_0"]).astype(np.float64)
tris = acc_data(prim["indices"]).astype(np.int64).reshape(-1, 3)
jnames = [gltf["nodes"][i].get("name","?") for i in gltf["skins"][0]["joints"]]

# per-vertex texture color (correct: row = v*H)
mat = gltf["materials"][0]
img = gltf["images"][gltf["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
bv = gltf["bufferViews"][img["bufferView"]]
from PIL import Image
import io
im = Image.open(io.BytesIO(binchunk[bv.get("byteOffset",0):bv.get("byteOffset",0)+bv["byteLength"]])).convert("RGB")
W, H = im.size
arr = np.asarray(im).astype(int)
cu = np.clip((uv[:,0]*W).astype(int), 0, W-1)
cv = np.clip((uv[:,1]*H).astype(int), 0, H-1)
cols = arr[cv, cu]

dom = joints[np.arange(len(pos)), weights.argmax(axis=1)]
domname = np.array([jnames[d] for d in dom])
core_names = {"mixamorig:Hips","mixamorig:LeftUpLeg","mixamorig:RightUpLeg","mixamorig:LeftLeg","mixamorig:RightLeg","mixamorig:Spine","mixamorig:Spine1","mixamorig:Spine2"}
is_core = np.array([n in core_names for n in jnames])
core_w = np.array([weights[i][is_core[joints[i]]].sum() for i in range(len(pos))])

def tri_mean(a):
    return a[tris].mean(axis=1)
cpos = tri_mean(pos); cnrm = tri_mean(nrm); ccol = tri_mean(cols.astype(np.float64))
ccore = tri_mean(core_w)
# dominant joint per triangle = majority of its 3 verts
cdom = np.array([np.bincount(dom[t], minlength=65).argmax() for t in tris])
cdomname = np.array([jnames[d] for d in cdom])
lum = ccol.mean(axis=1)
lavender = ((ccol[:,2]-ccol[:,0])>8) & ((ccol[:,2]-ccol[:,0])<50) & (ccol[:,0]>150) & (ccol[:,0]<225) & (lum>160)
black = lum < 60

def in_ellipse(cy, cz, ry, rz):
    dy = (cpos[:,1]-cy)/ry; dz = (cpos[:,2]-cz)/rz
    return (dy*dy + dz*dz) <= 1.0
def dist3(c):
    return np.linalg.norm(cpos - np.array(c), axis=1)

EYE_A = (0.090, 0.881, 0.041); EYE_B = (0.099, 0.879, -0.013); MOUTH = (0.095, 0.842, 0.019)
eyeA = in_ellipse(0.881, 0.041, 0.022, 0.028) & (dist3(EYE_A) <= 0.035) & (cpos[:,0] < 0.115) & ~lavender & ~black & (cdomname == "mixamorig:Head")
eyeB = in_ellipse(0.879, -0.013, 0.022, 0.028) & (dist3(EYE_B) <= 0.035) & (cpos[:,0] < 0.115) & ~lavender & ~black & (cdomname == "mixamorig:Head")
mouth = in_ellipse(0.842, 0.019, 0.016, 0.022) & (dist3(MOUTH) <= 0.030) & (cpos[:,0] < 0.115) & ~lavender & ~black & (cdomname == "mixamorig:Head")
# eyeA/eyeB overlap: assign to nearer center
both = eyeA & eyeB
if both.sum():
    da = dist3(EYE_A)[both]; db = dist3(EYE_B)[both]
    idxs = np.where(both)[0]
    for i, a, b in zip(idxs, da, db):
        if a <= b: eyeB[i] = False
        else: eyeA[i] = False
# skirt: band + core + radius (centroid)
rad = np.sqrt((cpos[:,0]-0.045)**2 + cpos[:,2]**2)
skirt = (cpos[:,1] > 0.34) & (cpos[:,1] < 0.64) & (ccore >= 0.10) & (rad > 0.07)
skirt = skirt & ~eyeA & ~eyeB & ~mouth
# hair vs face vs body for the rest
rest = ~(eyeA | eyeB | mouth | skirt)
head_tri = rest & (cdomname == "mixamorig:Head")
# face-like: front-facing, front surface, skin-ish (not lavender, not black)
skin = (ccol[:,0] > 190) & (ccol[:,1] > 160) & (ccol[:,0]-ccol[:,2] < 60) & (lum > 140)
face_like = (cnrm[:,0] > 0.4) & (cpos[:,0] > 0.055) & (cpos[:,0] < 0.13) & skin
hair = head_tri & ~face_like
body = rest & ~head_tri
# face triangles go to body mesh (face stays in body; eye/mouth are the cut-outs)
body = body | (head_tri & face_like)

parts = {"eyeA": eyeA, "eyeB": eyeB, "mouth": mouth, "hair": hair, "skirt": skirt, "body": body}
total = sum(int(m.sum()) for m in parts.values())
print("total tris assigned:", total, "of", len(tris))
for k, m in parts.items():
    print(f"  {k}: {int(m.sum())} tris")
assert total == len(tris), "triangle coverage mismatch!"
# verify no triangle in two parts
acc = np.zeros(len(tris), dtype=int)
for m in parts.values():
    acc += m.astype(int)
assert (acc == 1).all(), "a triangle is in 0 or 2+ parts"

# Build new GLB: keep everything, add new accessors/bufferViews, new mesh primitives.
# GLB has a single BIN chunk, so the new buffer is the ORIGINAL bin chunk bytes
# followed by the split attributes; original bufferViews stay valid, new ones
# point past the original data.
new_gltf = json.loads(json.dumps(gltf))
new_bin = bytearray(binchunk)
def add_accessor(arr, comp_type, type_str, buffer=0):
    # align 4
    while len(new_bin) % 4: new_bin.append(0)
    offset = len(new_bin)
    b = arr.tobytes()
    new_bin.extend(b)
    while len(new_bin) % 4: new_bin.append(0)
    bv_idx = len(new_gltf["bufferViews"])
    new_gltf["bufferViews"].append({"buffer": buffer, "byteOffset": offset, "byteLength": len(b)})
    acc_idx = len(new_gltf["accessors"])
    # min/max must be JSON arrays matching the accessor type; only set them for
    # floating-point vector accessors (SCALAR/int accessors omit them)
    if arr.size and arr.ndim == 2 and arr.dtype == np.float32:
        mn = arr.min(axis=0).tolist(); mx = arr.max(axis=0).tolist()
    else:
        mn = None; mx = None
    acc = {"bufferView": bv_idx, "componentType": comp_type, "count": int(arr.shape[0]), "type": type_str}
    if mn is not None:
        acc["min"] = mn; acc["max"] = mx
    new_gltf["accessors"].append(acc)
    return acc_idx

new_prims = []
for name, mask in parts.items():
    tri_idx = np.where(mask)[0]
    tri_verts = tris[tri_idx]  # (n,3) original vertex indices
    uniq, inverse = np.unique(tri_verts, return_inverse=True)
    new_idx = inverse.reshape(-1, 3).astype(np.uint32)
    p = pos[uniq].astype(np.float32)
    n = nrm[uniq].astype(np.float32)
    t = uv[uniq].astype(np.float32)
    j = joints[uniq]
    w = weights[uniq].astype(np.float32)
    pa = add_accessor(p, 5126, "VEC3")
    na = add_accessor(n, 5126, "VEC3")
    ta = add_accessor(t, 5126, "VEC2")
    ja = add_accessor(j, 5121, "VEC4")
    wa = add_accessor(w, 5126, "VEC4")
    ia = add_accessor(new_idx.reshape(-1), 5125, "SCALAR")
    new_prims.append({
        "attributes": {"POSITION": pa, "NORMAL": na, "TEXCOORD_0": ta, "JOINTS_0": ja, "WEIGHTS_0": wa},
        "indices": ia,
        "material": prim["material"],
        "mode": 4,
    })
    np.save(os.path.join(OUTDIR, f"part_{name}_orig_idx.npy"), uniq)
    np.save(os.path.join(OUTDIR, f"part_{name}_tris.npy"), tri_idx)
    print(f"part {name}: {len(uniq)} verts, {len(tri_idx)} tris")

new_gltf["meshes"][0]["primitives"] = new_prims
new_gltf["buffers"] = [{"byteLength": len(new_bin)}]
# write GLB
jbytes = json.dumps(new_gltf, separators=(",", ":")).encode("utf-8")
while len(jbytes) % 4: jbytes += b" "
header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jbytes) + 8 + len(new_bin))
jchunk = struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
bchunk = struct.pack("<II", len(new_bin), 0x004E4942) + bytes(new_bin)
open(OUT, "wb").write(header + jchunk + bchunk)
print("wrote", OUT, len(header + jchunk + bchunk), "bytes")
np.save(os.path.join(OUTDIR, "pos.npy"), pos)
print("wrote pos.npy")
# report
report = {
    "parts": {k: {"tris": int(m.sum())} for k, m in parts.items()},
    "total_tris": len(tris),
    "eyeA_center": EYE_A, "eyeB_center": EYE_B, "mouth_center": MOUTH,
}
json.dump(report, open(REP, "w"), indent=1)
print("report:", REP)

# ---- checkpoint: split gate on the written segmented.glb ----
# Import is guarded (missing checkpoints.py only warns); the validation
# itself is NOT swallowed -- a crashing gate must fail loudly, and a
# failing gate stops the pipeline via SystemExit from emit_or_exit.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from checkpoints import validate_file, emit_or_exit
    _HAVE_CKPT = True
except Exception as _ckpt_err:
    _HAVE_CKPT = False
    print("CHECKPOINT split skipped (checkpoints.py unavailable):", _ckpt_err)
if _HAVE_CKPT:
    _ok, _m, _c = validate_file("split", OUT, ref=SRC, workdir=OUTDIR)
    emit_or_exit("split", OUTDIR, _m, _c, source=OUT)
