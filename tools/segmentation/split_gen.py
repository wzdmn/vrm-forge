"""Generalized glTF split for run-02/03/04 (adapted from run-01 split.py).
Params come from a JSON file: eye/mouth centers+radii (glTF), face rule,
hair-color exclusion box, skirt rule (or disabled).
Usage: python3 split_gen.py <params.json>"""
import json, struct, sys
import numpy as np
from PIL import Image
import io

P = json.load(open(sys.argv[1]))
SRC = P["src"]; OUT = P["out"]; WDIR = P["workdir"]
import os; os.makedirs(WDIR, exist_ok=True)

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

mat = gltf["materials"][0]
img = gltf["images"][gltf["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
bv = gltf["bufferViews"][img["bufferView"]]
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

def tri_mean(a): return a[tris].mean(axis=1)
cpos = tri_mean(pos); cnrm = tri_mean(nrm); ccol = tri_mean(cols.astype(np.float64))
ccore = tri_mean(core_w)
cdom = np.array([np.bincount(dom[t], minlength=len(jnames)).argmax() for t in tris])
cdomname = np.array([jnames[d] for d in cdom])
lum = ccol.mean(axis=1)
# hair-color exclusion: per-char box [r0,r1,g0,g1,b0,b1] (median +/- tol)
hb = P.get("hair_color_box")
if hb:
    haircol = ((ccol[:,0]>=hb[0])&(ccol[:,0]<=hb[1])&(ccol[:,1]>=hb[2])&(ccol[:,1]<=hb[3])&(ccol[:,2]>=hb[4])&(ccol[:,2]<=hb[5]))
else:
    haircol = np.zeros(len(tris), dtype=bool)
black = lum < 60

def in_ellipse(cy, cz, ry, rz):
    dy = (cpos[:,1]-cy)/ry; dz = (cpos[:,2]-cz)/rz
    return (dy*dy + dz*dz) <= 1.0
def dist3(c):
    return np.linalg.norm(cpos - np.array(c), axis=1)

EYE_A = tuple(P["eyeA"]); EYE_B = tuple(P["eyeB"]); MOUTH = tuple(P["mouth"])
ER = tuple(P["eye_radii"]); MR = tuple(P["mouth_radii"])
eyeA = in_ellipse(EYE_A[1], EYE_A[2], ER[0], ER[1]) & (dist3(EYE_A) <= P["eye_dist"]) & (cpos[:,0] < P["face_x_max"]) & ~haircol & ~black & (cdomname == "mixamorig:Head")
eyeB = in_ellipse(EYE_B[1], EYE_B[2], ER[0], ER[1]) & (dist3(EYE_B) <= P["eye_dist"]) & (cpos[:,0] < P["face_x_max"]) & ~haircol & ~black & (cdomname == "mixamorig:Head")
mouth = in_ellipse(MOUTH[1], MOUTH[2], MR[0], MR[1]) & (dist3(MOUTH) <= P["mouth_dist"]) & (cpos[:,0] < P["face_x_max"]) & ~haircol & ~black & (cdomname == "mixamorig:Head")
both = eyeA & eyeB
if both.sum():
    da = dist3(EYE_A)[both]; db = dist3(EYE_B)[both]
    idxs = np.where(both)[0]
    for i, a, b in zip(idxs, da, db):
        if a <= b: eyeB[i] = False
        else: eyeA[i] = False
# skirt/coat (optional)
sk = P.get("skirt")
if sk:
    ax = sk.get("axis_x", 0.0)
    rad = np.sqrt((cpos[:,0]-ax)**2 + cpos[:,2]**2)
    skirt = (cpos[:,1] > sk["y0"]) & (cpos[:,1] < sk["y1"]) & (ccore >= sk["core"]) & (rad > sk["radius"])
    xb = sk.get("exclude_color_box")
    if xb:
        excl = ((ccol[:,0]>=xb[0])&(ccol[:,0]<=xb[1])&(ccol[:,1]>=xb[2])&(ccol[:,1]<=xb[3])&(ccol[:,2]>=xb[4])&(ccol[:,2]<=xb[5]))
        print(f"  skirt color-excluded tris: {int((skirt&excl).sum())}")
        skirt = skirt & ~excl
else:
    skirt = np.zeros(len(tris), dtype=bool)
# coat panels (optional, run-03): navy coat triangles that follow the HANDS
# (core<0.10 so the weight rule misses them) are pulled into the skirt part
# by COLOR + position instead of weights, so the post-split arm-weight strip
# can release them. Sleeves stay in body: they hug the arm (dist<=arm_dist).
sc = P.get("skirt_coat")
if sc:
    # A-pose arm segments from node world matrices
    def quat_to_mat(q):
        x, y, z, w = q
        return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                         [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                         [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
    def node_local(n):
        if "matrix" in n:
            return np.array(n["matrix"], dtype=float).reshape(4, 4).T
        M = np.eye(4)
        M[:3,:3] = quat_to_mat(n.get("rotation", [0,0,0,1]))
        M[:3,3] = n.get("translation", [0,0,0])
        return M @ np.diag([*n.get("scale", [1,1,1]), 1.0])
    nodes = gltf["nodes"]; parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []): parent[c] = i
    world = {}
    def wmat(i):
        if i in world: return world[i]
        M = node_local(nodes[i])
        if i in parent: M = wmat(parent[i]) @ M
        world[i] = M; return M
    for i in range(len(nodes)): wmat(i)
    jn = [nodes[j].get("name","") for j in gltf["skins"][0]["joints"]]
    def jp(name):
        return world[gltf["skins"][0]["joints"][jn.index(name)]][:3,3]
    segs = []
    for side in ["Left","Right"]:
        sh = jp(f"mixamorig:{side}Shoulder"); ar = jp(f"mixamorig:{side}Arm")
        fa = jp(f"mixamorig:{side}ForeArm"); ha = jp(f"mixamorig:{side}Hand")
        segs += [(sh,ar),(ar,fa),(fa,ha)]
    dmin = np.full(len(tris), 9.0)
    for a, b in segs:
        ab = b - a
        t = np.clip(((cpos - a) @ ab) / (ab @ ab), 0, 1)
        d = np.linalg.norm(cpos - (a + t[:,None]*ab), axis=1)
        dmin = np.minimum(dmin, d)
    cb = sc["color_box"]
    coatcol = ((ccol[:,0]>=cb[0])&(ccol[:,0]<=cb[1])&(ccol[:,1]>=cb[2])&(ccol[:,1]<=cb[3])&(ccol[:,2]>=cb[4])&(ccol[:,2]<=cb[5]))
    ax = sc.get("axis_x", 0.0)
    rad = np.sqrt((cpos[:,0]-ax)**2 + cpos[:,2]**2)
    coat = (cpos[:,1] > sc["y0"]) & (cpos[:,1] < sc["y1"]) & (rad > sc["radius"]) & (dmin > sc["arm_dist"]) & coatcol
    xb = sc.get("exclude_color_box")
    if xb:
        excl = ((ccol[:,0]>=xb[0])&(ccol[:,0]<=xb[1])&(ccol[:,1]>=xb[2])&(ccol[:,1]<=xb[3])&(ccol[:,2]>=xb[4])&(ccol[:,2]<=xb[5]))
        coat = coat & ~excl
    print(f"  coat-panel tris pulled into skirt: {int(coat.sum())}")
    skirt = skirt | coat
skirt = skirt & ~eyeA & ~eyeB & ~mouth
rest = ~(eyeA | eyeB | mouth | skirt)
head_tri = rest & (cdomname == "mixamorig:Head")
fr = P["face"]
skin = (ccol[:,0] > fr["r_min"]) & (ccol[:,1] > fr["g_min"]) & (np.abs(ccol[:,0]-ccol[:,2]) < fr["rb_max"]) & (lum > fr["lum_min"])
face_like = (cnrm[:,0] > 0.4) & (cpos[:,0] > fr["x_min"]) & (cpos[:,0] < fr["x_max"]) & skin
hair = head_tri & ~face_like
body = rest & ~head_tri
body = body | (head_tri & face_like)

parts = {"eyeA": eyeA, "eyeB": eyeB, "mouth": mouth, "hair": hair, "skirt": skirt, "body": body}
total = sum(int(m.sum()) for m in parts.values())
print("total tris assigned:", total, "of", len(tris))
for k, m in parts.items():
    print(f"  {k}: {int(m.sum())} tris")
assert total == len(tris), "triangle coverage mismatch!"
acc = np.zeros(len(tris), dtype=int)
for m in parts.values(): acc += m.astype(int)
assert (acc == 1).all(), "a triangle is in 0 or 2+ parts"

new_gltf = json.loads(json.dumps(gltf))
new_bin = bytearray(binchunk)
def add_accessor(arr, comp_type, type_str, buffer=0):
    while len(new_bin) % 4: new_bin.append(0)
    offset = len(new_bin)
    b = arr.tobytes()
    new_bin.extend(b)
    while len(new_bin) % 4: new_bin.append(0)
    bv_idx = len(new_gltf["bufferViews"])
    new_gltf["bufferViews"].append({"buffer": buffer, "byteOffset": offset, "byteLength": len(b)})
    acc_idx = len(new_gltf["accessors"])
    if arr.size and arr.ndim == 2 and arr.dtype == np.float32:
        mn = arr.min(axis=0).tolist(); mx = arr.max(axis=0).tolist()
    else:
        mn = None; mx = None
    accd = {"bufferView": bv_idx, "componentType": comp_type, "count": int(arr.shape[0]), "type": type_str}
    if mn is not None:
        accd["min"] = mn; accd["max"] = mx
    new_gltf["accessors"].append(accd)
    return acc_idx

new_prims = []
for name, mask in parts.items():
    tri_idx = np.where(mask)[0]
    tri_verts = tris[tri_idx]
    uniq, inverse = np.unique(tri_verts, return_inverse=True)
    new_idx = inverse.reshape(-1, 3).astype(np.uint32)
    p = pos[uniq].astype(np.float32); n = nrm[uniq].astype(np.float32); t = uv[uniq].astype(np.float32)
    j = joints[uniq]; w = weights[uniq].astype(np.float32)
    pa = add_accessor(p, 5126, "VEC3"); na = add_accessor(n, 5126, "VEC3"); ta = add_accessor(t, 5126, "VEC2")
    ja = add_accessor(j, 5121, "VEC4"); wa = add_accessor(w, 5126, "VEC4"); ia = add_accessor(new_idx.reshape(-1), 5125, "SCALAR")
    new_prims.append({"attributes": {"POSITION": pa, "NORMAL": na, "TEXCOORD_0": ta, "JOINTS_0": ja, "WEIGHTS_0": wa}, "indices": ia, "material": prim["material"], "mode": 4})
    np.save(f"{WDIR}/part_{name}_orig_idx.npy", uniq)
    np.save(f"{WDIR}/part_{name}_tris.npy", tri_idx)
    print(f"part {name}: {len(uniq)} verts, {len(tri_idx)} tris")

new_gltf["meshes"][0]["primitives"] = new_prims
new_gltf["buffers"] = [{"byteLength": len(new_bin)}]
jbytes = json.dumps(new_gltf, separators=(",", ":")).encode("utf-8")
while len(jbytes) % 4: jbytes += b" "
header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jbytes) + 8 + len(new_bin))
jchunk = struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
bchunk = struct.pack("<II", len(new_bin), 0x004E4942) + bytes(new_bin)
open(OUT, "wb").write(header + jchunk + bchunk)
print("wrote", OUT, len(header + jchunk + bchunk), "bytes")
np.save(f"{WDIR}/pos.npy", pos)
json.dump({"parts": {k: {"tris": int(m.sum())} for k, m in parts.items()}, "total_tris": len(tris),
           "eyeA": EYE_A, "eyeB": EYE_B, "mouth": MOUTH}, open(f"{WDIR}/split_report.json","w"), indent=1)
print("report:", f"{WDIR}/split_report.json")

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
    _ok, _m, _c = validate_file("split", OUT, ref=SRC, workdir=WDIR)
    emit_or_exit("split", WDIR, _m, _c, source=OUT)
