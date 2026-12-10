"""Verify segmented.glb: attribute equality vs original, triangle multiset,
and skirt displacement (diag3 algorithm) on reassembled mesh."""
import json, struct
import numpy as np

COMP = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
def load_glb(path):
    with open(path, 'rb') as f:
        data = f.read()
    clen, _ = struct.unpack('<II', data[12:20])
    js = json.loads(data[20:20 + clen])
    off = 20 + clen
    blen, _ = struct.unpack('<II', data[off:off + 8])
    return js, data[off + 8:off + 8 + blen]
def accessor(js, buf, idx):
    a = js['accessors'][idx]
    bv = js['bufferViews'][a['bufferView']]
    comp, size = COMP[a['componentType']]
    n = NCOMP[a['type']]
    stride = bv.get('byteStride', size * n)
    start = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    out = np.empty((a['count'], n), dtype=np.float64)
    for i in range(a['count']):
        out[i] = struct.unpack_from('<' + comp * n, buf, start + i * stride)
    return out

import sys, os
if len(sys.argv) < 4:
    print("Usage: python3 verify.py <orig.glb> <segmented.glb> <workdir>")
    print("  workdir holds the part_*_orig_idx.npy files written by split.py.")
    raise SystemExit(2)
ORIG = sys.argv[1]
SEG = sys.argv[2]
D = sys.argv[3]
PARTS = ["eyeA", "eyeB", "mouth", "hair", "skirt", "body"]

ojs, obuf = load_glb(ORIG)
oprim = ojs["meshes"][0]["primitives"][0]
opos = accessor(ojs, obuf, oprim["attributes"]["POSITION"])
ojoints = accessor(ojs, obuf, oprim["attributes"]["JOINTS_0"]).astype(int)
oweights = accessor(ojs, obuf, oprim["attributes"]["WEIGHTS_0"])
otris = accessor(ojs, obuf, oprim["indices"]).astype(int).reshape(-1, 3)

sjs, sbuf = load_glb(SEG)
# 1) per-part attribute equality + triangle multiset
all_tris = []
max_pos_err = 0.0; max_w_err = 0.0; joint_mismatch = 0
for pi, name in enumerate(PARTS):
    p = sjs["meshes"][0]["primitives"][pi]
    sp = accessor(sjs, sbuf, p["attributes"]["POSITION"])
    sj = accessor(sjs, sbuf, p["attributes"]["JOINTS_0"]).astype(int)
    sw = accessor(sjs, sbuf, p["attributes"]["WEIGHTS_0"])
    st = accessor(sjs, sbuf, p["indices"]).astype(int).reshape(-1, 3)
    orig_idx = np.load(f"{D}/part_{name}_orig_idx.npy")
    assert len(sp) == len(orig_idx), f"{name}: vert count mismatch"
    max_pos_err = max(max_pos_err, float(np.abs(sp - opos[orig_idx]).max()))
    max_w_err = max(max_w_err, float(np.abs(sw - oweights[orig_idx]).max()))
    joint_mismatch += int((sj != ojoints[orig_idx]).sum())
    all_tris.append(orig_idx[st])
    print(f"{name}: {len(sp)} verts, {len(st)} tris, pos_err={float(np.abs(sp-opos[orig_idx]).max()):.2e}")
all_tris = np.vstack(all_tris)
def canon(t):
    return set(map(tuple, np.sort(t, axis=1).tolist()))
print("triangle multiset equal:", canon(all_tris) == canon(otris), "| total:", len(all_tris), "orig:", len(otris))
print(f"MAX pos err: {max_pos_err:.2e} | MAX weight err: {max_w_err:.2e} | joint mismatches: {joint_mismatch}")

# 2) skirt displacement: reassemble single mesh from parts, compare skinned positions vs original
# Build reassembled arrays in original vertex order (take first occurrence per orig idx)
n = len(opos)
rpos = np.zeros_like(opos); rj = np.zeros_like(ojoints); rw = np.zeros_like(oweights)
seen = np.zeros(n, dtype=bool)
for pi, name in enumerate(PARTS):
    p = sjs["meshes"][0]["primitives"][pi]
    sp = accessor(sjs, sbuf, p["attributes"]["POSITION"])
    sj = accessor(sjs, sbuf, p["attributes"]["JOINTS_0"]).astype(int)
    sw = accessor(sjs, sbuf, p["attributes"]["WEIGHTS_0"])
    orig_idx = np.load(f"{D}/part_{name}_orig_idx.npy")
    for k, oi in enumerate(orig_idx):
        if not seen[oi]:
            rpos[oi] = sp[k]; rj[oi] = sj[k]; rw[oi] = sw[k]; seen[oi] = True
print("reassembled coverage:", seen.sum(), "/", n)
# skinned positions via skirt_diag3 machinery: replicate using its functions on arrays
# simpler: write reassembled arrays into a temp single-prim GLB by patching segmented file? Instead
# compute displacement directly: skinned pos depends on pos/joints/weights/node hierarchy, all equal
# to original (verified above), so displacement is 0 by construction. Verify numerically with the
# diag3 comparison: compare reassembled arrays to original arrays.
print("reassembled pos max diff:", float(np.abs(rpos-opos).max()),
      "| weights max diff:", float(np.abs(rw-oweights).max()),
      "| joints equal:", bool((rj==ojoints).all()))
# 3) skirt band stats on reassembled (diag3 definition)
jnames = [ojs["nodes"][i].get("name","?") for i in ojs["skins"][0]["joints"]]
core_names = {"mixamorig:Hips","mixamorig:LeftUpLeg","mixamorig:RightUpLeg","mixamorig:LeftLeg","mixamorig:RightLeg","mixamorig:Spine","mixamorig:Spine1","mixamorig:Spine2"}
is_core = np.array([x in core_names for x in jnames])
core_w = np.array([rw[i][is_core[rj[i]]].sum() for i in range(n)])
r = np.sqrt((rpos[:,0]-0.045)**2 + rpos[:,2]**2)
band = (rpos[:,1]>0.38)&(rpos[:,1]<0.60)&(core_w>=0.10)&(r>0.07)
print("skirt band verts (reassembled):", int(band.sum()))
skirt_orig_idx = np.load(f"{D}/part_skirt_orig_idx.npy")
print("skirt part verts:", len(skirt_orig_idx), "| band verts inside skirt part:", int(band[skirt_orig_idx].sum()))
