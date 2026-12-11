#!/usr/bin/env python3
"""2-mesh glTF split for the assembled character (adapted from split_gen.py).

The assembled rigged GLB has TWO meshes (body mesh 0, head mesh 1) sharing
one skin. split_gen.py only reads meshes[0], which would miss the face.
This script classifies each mesh with its own material/texture, using the
same rules per mesh (each rule only fires on its mesh: eye/mouth ellipses
are at head height, the skirt band is at hip height):
  head mesh -> eyeA / eyeB / mouth / hair / body(face skin)
  body mesh -> skirt / body (twin-tails fall into body; spring-bone hair
               selection reads the fixed GLB directly, not the split parts)
Output keeps 2 meshes: meshes[0] gets [skirt, body] primitives (body
material), meshes[1] gets [eyeA, eyeB, mouth, hair, body] primitives (head
material). pos.npy is the concatenated [body; head] positions, and
part_{name}_orig_idx.npy indexes into it, so morph_export_gen.py's
nearest-neighbour part matching works unchanged.
Usage: python3 split_asm.py <params.json>
"""
import json, os, struct, sys
import numpy as np
from PIL import Image
import io

P = json.load(open(sys.argv[1]))
SRC = P["src"]; OUT = P["out"]; WDIR = P["workdir"]
os.makedirs(WDIR, exist_ok=True)

data = open(SRC, "rb").read()
jlen = struct.unpack("<I", data[12:16])[0]
gltf = json.loads(data[20:20 + jlen])
off = 20 + jlen
blen = struct.unpack("<I", data[off:off + 4])[0]
binchunk = data[off + 8:off + 8 + blen]

def acc_data(idx):
    a = gltf["accessors"][idx]
    bv = gltf["bufferViews"][a["bufferView"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    n = a["count"]
    comp = {5126: ("f4", 4), 5123: ("u2", 2), 5125: ("u4", 4), 5121: ("u1", 1)}[a["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
    arr = np.frombuffer(binchunk, dtype=np.dtype(comp[0]), count=n * ncomp, offset=start)
    return arr.reshape(n, ncomp) if ncomp > 1 else arr

jnames = [gltf["nodes"][i].get("name", "?") for i in gltf["skins"][0]["joints"]]
core_names = {"mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
              "mixamorig:LeftLeg", "mixamorig:RightLeg",
              "mixamorig:Spine", "mixamorig:Spine1", "mixamorig:Spine2"}
is_core = np.array([n in core_names for n in jnames])

EYE_A = tuple(P["eyeA"]); EYE_B = tuple(P["eyeB"]); MOUTH = tuple(P["mouth"])
ER = tuple(P["eye_radii"]); MR = tuple(P["mouth_radii"])
hb = P.get("hair_color_box")
fr = P["face"]
sk = P.get("skirt")

def tri_mean(a, tris):
    return a[tris].mean(axis=1)

# per-mesh data
meshes = []
all_pos = []
for mi, m in enumerate(gltf["meshes"]):
    prim = m["primitives"][0]
    pos = acc_data(prim["attributes"]["POSITION"]).astype(np.float64)
    nrm = acc_data(prim["attributes"]["NORMAL"]).astype(np.float64)
    uv = acc_data(prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
    joints = acc_data(prim["attributes"]["JOINTS_0"])
    weights = acc_data(prim["attributes"]["WEIGHTS_0"]).astype(np.float64)
    tris = acc_data(prim["indices"]).astype(np.int64).reshape(-1, 3)
    mat = gltf["materials"][prim["material"]]
    img = gltf["images"][gltf["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
    bv = gltf["bufferViews"][img["bufferView"]]
    im = Image.open(io.BytesIO(binchunk[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])).convert("RGB")
    W, H = im.size
    arr = np.asarray(im).astype(int)
    cu = np.clip((uv[:, 0] * W).astype(int), 0, W - 1)
    cv = np.clip((uv[:, 1] * H).astype(int), 0, H - 1)
    cols = arr[cv, cu]
    meshes.append({"name": m.get("name"), "prim": prim, "pos": pos, "nrm": nrm,
                   "uv": uv, "joints": joints, "weights": weights, "tris": tris,
                   "cols": cols, "material": prim["material"]})
    all_pos.append(pos)
    print(f"mesh {mi} ({m.get('name')}): {len(pos)} verts, {len(tris)} tris, material {prim['material']}")

all_pos = np.concatenate(all_pos, axis=0)
np.save(f"{WDIR}/pos.npy", all_pos)

# classify per mesh; part -> list of (mesh_idx, tri_idx)
part_tris = {"eyeA": [], "eyeB": [], "mouth": [], "hair": [], "skirt": [], "body": []}
for mi, md in enumerate(meshes):
    pos, nrm, tris = md["pos"], md["nrm"], md["tris"]
    joints, weights, cols = md["joints"], md["weights"], md["cols"]
    dom = joints[np.arange(len(pos)), weights.argmax(axis=1)]
    domname = np.array([jnames[d] for d in dom])
    core_w = np.array([weights[i][is_core[joints[i]]].sum() for i in range(len(pos))])
    cpos = tri_mean(pos, tris); cnrm = tri_mean(nrm, tris)
    ccol = tri_mean(cols.astype(np.float64), tris)
    ccore = tri_mean(core_w, tris)
    cdom = np.array([np.bincount(dom[t], minlength=len(jnames)).argmax() for t in tris])
    cdomname = np.array([jnames[d] for d in cdom])
    lum = ccol.mean(axis=1)
    if hb:
        haircol = ((ccol[:, 0] >= hb[0]) & (ccol[:, 0] <= hb[1]) & (ccol[:, 1] >= hb[2]) &
                   (ccol[:, 1] <= hb[3]) & (ccol[:, 2] >= hb[4]) & (ccol[:, 2] <= hb[5]))
    else:
        haircol = np.zeros(len(tris), dtype=bool)
    black = lum < 60

    def in_ellipse(cy, cz, ry, rz):
        dy = (cpos[:, 1] - cy) / ry; dz = (cpos[:, 2] - cz) / rz
        return (dy * dy + dz * dz) <= 1.0
    def dist3(c):
        return np.linalg.norm(cpos - np.array(c), axis=1)

    # Mouth/chin skinning differs on this character: the separately generated
    # head got its chin skinned to Spine2/Neck, not Head (mouth dark verts
    # are 47/50 Spine2). So the mouth allows MOUTH_DOM_BONES (Head/Neck/
    # Spine2); the tight lip ellipse keeps the selection on the lips.
    mouth_dom = P.get("mouth_dom_bones", ["mixamorig:Head"])
    mouth_dom_ok = np.isin(cdomname, mouth_dom)
    # Eyes/mouth only on the head mesh: the body mesh's neck front sits
    # inside the mouth ellipse (33 neck tris) and must not become lips.
    # The left eye is ~7x sparser than the right, so eyeB gets a wider
    # ellipse/dist (EYE_B_RADII / EYE_B_DIST) to catch its big triangles.
    is_head_mesh = "head" in (md["name"] or "")
    er_b = tuple(P.get("eye_b_radii", ER))
    ed_b = float(P.get("eye_b_dist", P["eye_dist"]))
    eyeA = is_head_mesh & in_ellipse(EYE_A[1], EYE_A[2], ER[0], ER[1]) & (dist3(EYE_A) <= P["eye_dist"]) & (cpos[:, 0] < P["face_x_max"]) & ~haircol & ~black & (cdomname == "mixamorig:Head")
    eyeB = is_head_mesh & in_ellipse(EYE_B[1], EYE_B[2], er_b[0], er_b[1]) & (dist3(EYE_B) <= ed_b) & (cpos[:, 0] < P["face_x_max"]) & ~haircol & ~black & (cdomname == "mixamorig:Head")
    mouth = is_head_mesh & in_ellipse(MOUTH[1], MOUTH[2], MR[0], MR[1]) & (dist3(MOUTH) <= P["mouth_dist"]) & (cpos[:, 0] < P["face_x_max"]) & ~haircol & ~black & mouth_dom_ok
    both = eyeA & eyeB
    if both.sum():
        da = dist3(EYE_A)[both]; db = dist3(EYE_B)[both]
        idxs = np.where(both)[0]
        for i, a, b in zip(idxs, da, db):
            if a <= b:
                eyeB[i] = False
            else:
                eyeA[i] = False
    if sk:
        ax = sk.get("axis_x", 0.0)
        rad = np.sqrt((cpos[:, 0] - ax) ** 2 + cpos[:, 2] ** 2)
        skirt = (cpos[:, 1] > sk["y0"]) & (cpos[:, 1] < sk["y1"]) & (ccore >= sk["core"]) & (rad > sk["radius"])
        xb = sk.get("exclude_color_box")
        if xb:
            excl = ((ccol[:, 0] >= xb[0]) & (ccol[:, 0] <= xb[1]) & (ccol[:, 1] >= xb[2]) &
                    (ccol[:, 1] <= xb[3]) & (ccol[:, 2] >= xb[4]) & (ccol[:, 2] <= xb[5]))
            print(f"  mesh {mi}: skirt color-excluded tris: {int((skirt & excl).sum())}")
            skirt = skirt & ~excl
    else:
        skirt = np.zeros(len(tris), dtype=bool)
    skirt = skirt & ~eyeA & ~eyeB & ~mouth
    rest = ~(eyeA | eyeB | mouth | skirt)
    head_tri = rest & (cdomname == "mixamorig:Head")
    skin = (ccol[:, 0] > fr["r_min"]) & (ccol[:, 1] > fr["g_min"]) & (np.abs(ccol[:, 0] - ccol[:, 2]) < fr["rb_max"]) & (lum > fr["lum_min"])
    face_like = (cnrm[:, 0] > 0.4) & (cpos[:, 0] > fr["x_min"]) & (cpos[:, 0] < fr["x_max"]) & skin
    hair = head_tri & ~face_like
    body = rest & ~head_tri
    body = body | (head_tri & face_like)
    for name, mask in [("eyeA", eyeA), ("eyeB", eyeB), ("mouth", mouth),
                       ("hair", hair), ("skirt", skirt), ("body", body)]:
        idxs = np.where(mask)[0]
        print(f"  mesh {mi} ({md['name']}) part {name}: {len(idxs)} tris")
        for t in idxs:
            part_tris[name].append((mi, int(t)))
    total = sum(int(m.sum()) for m in [eyeA, eyeB, mouth, hair, skirt, body])
    assert total == len(tris), f"mesh {mi}: triangle coverage mismatch {total} != {len(tris)}"
    accm = np.zeros(len(tris), dtype=int)
    for m in [eyeA, eyeB, mouth, hair, skirt, body]:
        accm += m.astype(int)
    assert (accm == 1).all(), f"mesh {mi}: a triangle is in 0 or 2+ parts"

# ---- build output glTF: same 2 meshes, parts as primitives ----
new_gltf = json.loads(json.dumps(gltf))
new_bin = bytearray(binchunk)

def add_accessor(arr, comp_type, type_str, buffer=0):
    while len(new_bin) % 4:
        new_bin.append(0)
    offset = len(new_bin)
    b = arr.tobytes()
    new_bin.extend(b)
    while len(new_bin) % 4:
        new_bin.append(0)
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

# vertex offset of each mesh in the concatenated pos array
v_off = []
o = 0
for md in meshes:
    v_off.append(o)
    o += len(md["pos"])

for mi, md in enumerate(meshes):
    prims = []
    for name in ["eyeA", "eyeB", "mouth", "hair", "skirt", "body"]:
        tris_m = [t for (m2, t) in part_tris[name] if m2 == mi]
        if not tris_m:
            continue
        tri_idx = np.array(tris_m, dtype=int)
        tri_verts = md["tris"][tri_idx]
        uniq, inverse = np.unique(tri_verts, return_inverse=True)
        new_idx = inverse.reshape(-1, 3).astype(np.uint32)
        p = md["pos"][uniq].astype(np.float32)
        n = md["nrm"][uniq].astype(np.float32)
        t = md["uv"][uniq].astype(np.float32)
        j = md["joints"][uniq]
        w = md["weights"][uniq].astype(np.float32)
        pa = add_accessor(p, 5126, "VEC3"); na = add_accessor(n, 5126, "VEC3")
        ta = add_accessor(t, 5126, "VEC2")
        ja = add_accessor(j, 5121, "VEC4"); wa = add_accessor(w, 5126, "VEC4")
        ia = add_accessor(new_idx.reshape(-1), 5125, "SCALAR")
        prims.append({"attributes": {"POSITION": pa, "NORMAL": na, "TEXCOORD_0": ta,
                                     "JOINTS_0": ja, "WEIGHTS_0": wa},
                      "indices": ia, "material": md["material"], "mode": 4,
                      "extras": {"part": name, "source_mesh": md["name"]}})
        # orig indices into the CONCATENATED pos array
        np.save(f"{WDIR}/part_{name}_orig_idx_{mi}.npy", uniq + v_off[mi])
        print(f"mesh {mi} part {name}: {len(uniq)} verts, {len(tri_idx)} tris")
    new_gltf["meshes"][mi]["primitives"] = prims

# merge per-part orig idx files across meshes (morph_export expects one file per part)
for name in ["eyeA", "eyeB", "mouth", "hair", "skirt", "body"]:
    parts = []
    for mi in range(len(meshes)):
        f = f"{WDIR}/part_{name}_orig_idx_{mi}.npy"
        if os.path.exists(f):
            parts.append(np.load(f))
            os.remove(f)
    merged = np.concatenate(parts) if parts else np.array([], dtype=int)
    np.save(f"{WDIR}/part_{name}_orig_idx.npy", merged)
    # also save tri lists per part (for the report)
    print(f"part {name}: total {len(merged)} orig verts")

new_gltf["buffers"] = [{"byteLength": len(new_bin)}]
jbytes = json.dumps(new_gltf, separators=(",", ":")).encode("utf-8")
while len(jbytes) % 4:
    jbytes += b" "
header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jbytes) + 8 + len(new_bin))
jchunk = struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
bchunk = struct.pack("<II", len(new_bin), 0x004E4942) + bytes(new_bin)
open(OUT, "wb").write(header + jchunk + bchunk)
print("wrote", OUT, len(header + jchunk + bchunk), "bytes")
total_tris = sum(len(v) for v in part_tris.values())
mesh_ranges = {md["name"]: [int(v_off[i]), int(v_off[i] + len(md["pos"]))] for i, md in enumerate(meshes)}
json.dump(mesh_ranges, open(f"{WDIR}/mesh_ranges.json", "w"), indent=1)
json.dump({"parts": {k: {"tris": len(v)} for k, v in part_tris.items()}, "total_tris": total_tris, "mesh_ranges": mesh_ranges,
           "eyeA": EYE_A, "eyeB": EYE_B, "mouth": MOUTH},
          open(f"{WDIR}/split_report.json", "w"), indent=1)
print("report:", f"{WDIR}/split_report.json")
