"""Multi-mesh (assembled head/body) spring bones + colliders.

Adapted from spring_bones_gen.py: weight transfer and rest-pose checks run
per Blender mesh object (hair tails + skirt live on the body object, morphs
on head+body), glTF->Blender vert mapping respects mesh_ranges.json source
ranges, and hair_selector may use {"part_hair": true, "source_mesh": "body"}
to select split hair-part verts directly instead of color/dom heuristics.
Input blend must come from morph_export_gen.py (arm-fixed, model faces glTF +Z).
Chains and skirt/coat bones are specified in ORIGINAL glTF coords in the params
JSON and converted to arm-fixed Blender coords as (bx,by,bz)=(-gz,-gx,gy).
Usage: blender -b --python spring_bones_gen.py -- <params.json>
0 Tripo credits. Works on a copy; input blend is never modified."""
import bpy, sys, os, json, math
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
P = json.load(open(argv[0]))
blend_in, blend_out, vrm_out = P["blend_in"], P["blend_out"], P["out_vrm"]
WORKDIR = P["workdir"]
SKIRT_TRANSFER = float(P.get("skirt_transfer", 0.6))

def gltf_to_blender(p):
    gx, gy, gz = p
    return (-gz, -gx, gy)

bpy.ops.wm.open_mainfile(filepath=blend_in)
arm = None
for o in bpy.data.objects:
    if o.type == 'ARMATURE':
        arm = o
assert arm, "armature missing"
_range_path = f"{WORKDIR}/mesh_ranges.json"
MESH_RANGES = json.load(open(_range_path)) if os.path.exists(_range_path) else {}
mesh_objs = [o for o in bpy.data.objects
             if o.type == 'MESH' and (o.parent == arm or o.name in MESH_RANGES)]
assert mesh_objs, "no skinned mesh objects"
for o in mesh_objs:
    print("MESH", o.name, "verts:", len(o.data.vertices), "range:", MESH_RANGES.get(o.name))
mesh_by_name = {o.name: o for o in mesh_objs}
# Back-compat name for evaluated_positions default; reweighting is per-object.
mesh = max(mesh_objs, key=lambda o: len(o.data.vertices))

pos = np.load(f"{WORKDIR}/pos.npy")  # glTF positions of the fixed GLB (concatenated meshes)
obj_bco = {}
obj_gco = {}
for o in mesh_objs:
    bco_o = np.array([tuple(v.co) for v in o.data.vertices], dtype=np.float64)
    obj_bco[o.name] = bco_o
    # arm-fixed Blender (x,y,z) -> orig glTF (x,y,z): inverse of (-gz,-gx,gy)
    obj_gco[o.name] = np.stack([-bco_o[:, 1], bco_o[:, 2], -bco_o[:, 0]], axis=1)
bco = obj_bco[mesh.name]
gco = obj_gco[mesh.name]
verts = mesh.data.vertices

def _source_mesh_name(gltf_idx):
    for name, (lo, hi) in MESH_RANGES.items():
        if lo <= gltf_idx < hi:
            return name
    return mesh.name

def map_gltf_to_blender(gltf_idx):
    """Map concatenated glTF vert indices to [(object, blender_idx), ...].

    Each index only matches verts of its source mesh object, so overlapping
    head/body seam positions cannot cross-map.
    """
    gltf_idx = np.asarray(gltf_idx, dtype=int)
    out = []
    if len(gltf_idx) == 0:
        return out
    for name, obj in mesh_by_name.items():
        lo, hi = MESH_RANGES.get(name, [0, len(pos)])
        sel = gltf_idx[(gltf_idx >= lo) & (gltf_idx < hi)]
        if len(sel) == 0:
            continue
        pp = pos[sel]
        gco_o = obj_gco[name]
        hits = set()
        for st in range(0, len(gco_o), 1000):
            chunk = np.arange(st, min(st + 1000, len(gco_o)))
            d2 = ((gco_o[chunk, None, :] - pp[None, :, :]) ** 2).sum(axis=2)
            hit = d2.min(axis=1) < 1e-6
            hits.update(chunk[hit].tolist())
        out.extend((obj, int(i)) for i in sorted(hits))
    return out

# ---------- hair tail verts: selected from the fixed GLB by color/dom/region ----------
CHAINS = {}
for name, pts in P.get("hair_chains", {}).items():
    CHAINS[name] = [(gltf_to_blender(pts[i]), gltf_to_blender(pts[i + 1])) for i in range(len(pts) - 1)]
tail_bl = {}  # chain -> [blender vert idx]
if CHAINS:
    import struct as _st
    from PIL import Image as _Image
    import io as _io
    hs = P["hair_selector"]
    if hs.get("part_hair"):
        # Split hair-part verts from the named source mesh (assembled tails
        # are body-mesh hair; color box also matches skin/shirt, so the part
        # label is the reliable selector here).
        hair_idx = np.load(f"{WORKDIR}/part_hair_orig_idx.npy")
        lo, hi = MESH_RANGES[hs.get("source_mesh", "body")]
        sel = hair_idx[(hair_idx >= lo) & (hair_idx < hi)]
        fpos = pos
        print(f"HAIR candidates from part_hair[{hs.get('source_mesh','body')}]: {len(sel)}")
        chain_pts_g = {n: p for n, p in P["hair_chains"].items()}
        def _dist_to_polyline(pts, p):
            best = 1e9
            for a, b in zip(pts[:-1], pts[1:]):
                a = np.array(a); b = np.array(b); ab = b - a
                t = float(np.clip(np.dot(np.array(p) - a, ab) / (ab @ ab), 0, 1))
                best = min(best, float(np.linalg.norm(np.array(p) - (a + t * ab))))
            return best
        per_chain_gltf = {n: [] for n in chain_pts_g}
        for i in sel:
            ds = {n: _dist_to_polyline(pts, fpos[i]) for n, pts in chain_pts_g.items()}
            n0 = min(ds, key=ds.get)
            if ds[n0] < hs.get("assign_tol", 0.08):
                per_chain_gltf[n0].append(int(i))
        for n, idxs in per_chain_gltf.items():
            tail_bl[n] = map_gltf_to_blender(np.array(idxs, dtype=int)) if idxs else []
            print(f"  chain {n}: {len(idxs)} glTF verts -> {len(tail_bl[n])} Blender verts")
        CHAINS_DONE = True
    else:
        CHAINS_DONE = False
    data = open(hs["fixed_glb"], "rb").read() if not CHAINS_DONE else None
    if not CHAINS_DONE:
        clen = _st.unpack("<I", data[12:16])[0]
        js = json.loads(data[20:20 + clen])
        off = 20 + clen
        blen = _st.unpack("<I", data[off:off + 4])[0]
        binchunk = data[off + 8:off + 8 + blen]
        def _acc(idx):
            a = js["accessors"][idx]; bv = js["bufferViews"][a["bufferView"]]
            start = bv.get("byteOffset", 0) + a.get("byteOffset", 0); n = a["count"]
            comp = {5126: ("f4", 4), 5123: ("u2", 2), 5125: ("u4", 4), 5121: ("u1", 1)}[a["componentType"]]
            ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
            arr = np.frombuffer(binchunk, dtype=np.dtype(comp[0]), count=n * ncomp, offset=start)
            return arr.reshape(n, ncomp) if ncomp > 1 else arr
        prim = js["meshes"][0]["primitives"][0]
        fpos = _acc(prim["attributes"]["POSITION"]).astype(np.float64)
        fuv = _acc(prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
        fj = _acc(prim["attributes"]["JOINTS_0"]).astype(int)
        fw = _acc(prim["attributes"]["WEIGHTS_0"]).astype(np.float64)
        jnames = [js["nodes"][i].get("name", "?") for i in js["skins"][0]["joints"]]
        mat = js["materials"][0]
        img = js["images"][js["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
        bv = js["bufferViews"][img["bufferView"]]
        im = _Image.open(_io.BytesIO(binchunk[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])).convert("RGB")
        W, H = im.size
        carr = np.asarray(im).astype(int)
        cu = np.clip((fuv[:, 0] * W).astype(int), 0, W - 1); cv = np.clip((fuv[:, 1] * H).astype(int), 0, H - 1)
        fcols = carr[cv, cu]
        cb = hs["color_box"]
        col_ok = ((fcols[:, 0] >= cb[0]) & (fcols[:, 0] <= cb[1]) & (fcols[:, 1] >= cb[2]) & (fcols[:, 1] <= cb[3]) &
                  (fcols[:, 2] >= cb[4]) & (fcols[:, 2] <= cb[5]))
        fdom = fj[np.arange(len(fpos)), fw.argmax(1)]
        fdomname = np.array([jnames[d] for d in fdom])
        dom_ok = np.isin(fdomname, hs["dom_bones"])
        reg = ((fpos[:, 0] > hs["gx_min"]) & (np.abs(fpos[:, 2]) > hs["z_abs_min"]) &
               (fpos[:, 1] < hs["y_max"]) & (fpos[:, 1] > hs.get("y_min", 0.0)))
        sel = np.where(col_ok & dom_ok & reg)[0]
        print(f"HAIR candidates in fixed GLB: {len(sel)}")
        # assign each candidate to nearest chain polyline (glTF), within tol
        chain_pts = {name: [pts[0]] + [s[1] for s in segs] for name, segs in
                     ((n, [(gltf_to_blender(p[i]), gltf_to_blender(p[i+1])) for i in range(len(p)-1)]) for n, p in P["hair_chains"].items())}
        # simpler: use glTF points directly
        chain_pts_g = {n: p for n, p in P["hair_chains"].items()}
        def _dist_to_polyline(pts, p):
            best = 1e9
            for a, b in zip(pts[:-1], pts[1:]):
                a = np.array(a); b = np.array(b); ab = b - a
                t = float(np.clip(np.dot(np.array(p) - a, ab) / (ab @ ab), 0, 1))
                d = float(np.linalg.norm(np.array(p) - (a + t * ab)))
                best = min(best, d)
            return best
        per_chain_gltf = {n: [] for n in chain_pts_g}
        for i in sel:
            ds = {n: _dist_to_polyline(pts, fpos[i]) for n, pts in chain_pts_g.items()}
            n0 = min(ds, key=ds.get)
            if ds[n0] < hs.get("assign_tol", 0.03):
                per_chain_gltf[n0].append(int(i))
        for n, idxs in per_chain_gltf.items():
            tail_bl[n] = map_gltf_to_blender(np.array(idxs, dtype=int)) if idxs else []
            print(f"  chain {n}: {len(idxs)} glTF verts -> {len(tail_bl[n])} Blender verts")

# ---------- skirt/coat verts ----------
skirt_bl = []
SKIRT_BONES = []
sk = P.get("skirt_bones")
if sk:
    sk_idx = np.load(f"{WORKDIR}/part_skirt_orig_idx.npy")
    skirt_bl = map_gltf_to_blender(sk_idx)
    ax, az = sk["axis"]
    for name, deg in [("SkirtFront", 0), ("SkirtFrontR", 60), ("SkirtBackR", 120),
                      ("SkirtBack", 180), ("SkirtBackL", 240), ("SkirtFrontL", 300)]:
        th = math.radians(deg)
        r_head = sk["head_r"]; r_tail = sk["tail_r_by_angle"][str(deg)]
        head_g = (ax + r_head * math.cos(th), sk["head_y"], az + r_head * math.sin(th))
        tail_g = (ax + r_tail * math.cos(th), sk["tail_y"], az + r_tail * math.sin(th))
        SKIRT_BONES.append((name, gltf_to_blender(head_g), gltf_to_blender(tail_g), deg))
    print("SKIRT Blender verts:", len(skirt_bl))

# ---------- rest-pose evaluated positions BEFORE ----------
def evaluated_positions():
    dg = bpy.context.evaluated_depsgraph_get()
    parts = []
    for o in mesh_objs:
        ev = o.evaluated_get(dg)
        parts.append(np.array([tuple(v.co) for v in ev.data.vertices], dtype=np.float64))
    return np.concatenate(parts, axis=0)
before = evaluated_positions()

# ---------- create bones ----------
bpy.ops.object.mode_set(mode='EDIT')
ebones = arm.data.edit_bones
for chain, segs in CHAINS.items():
    parent = ebones["mixamorig:Head"]
    for i, (head, tail) in enumerate(segs):
        eb = ebones.new(f"{chain}{i + 1}")
        eb.head, eb.tail = head, tail
        eb.parent = parent
        eb.use_connect = False
        eb.roll = 0.0
        parent = eb
for name, head, tail, _deg in SKIRT_BONES:
    eb = ebones.new(name)
    eb.head, eb.tail = head, tail
    eb.parent = ebones["mixamorig:Hips"]
    eb.use_connect = False
    eb.roll = 0.0

def _unit(a, b):
    d = tuple(b[i] - a[i] for i in range(3))
    L = math.sqrt(sum(x * x for x in d))
    return tuple(x / L for x in d)
TIP_LEN = 0.04
tip_bones = {}
for chain, segs in CHAINS.items():
    last_head, last_tail = segs[-1]
    u = _unit(last_head, last_tail)
    tip_head = last_tail
    tip_tail = tuple(tip_head[i] + u[i] * TIP_LEN for i in range(3))
    eb = ebones.new(f"{chain}{len(segs) + 1}")
    eb.head, eb.tail = tip_head, tip_tail
    eb.parent = ebones[f"{chain}{len(segs)}"]
    eb.use_connect = False
    eb.roll = 0.0
    tip_bones[chain] = f"{chain}{len(segs) + 1}"
for name, head, tail, _deg in SKIRT_BONES:
    tip_head = tail
    tip_tail = (tail[0], tail[1], tail[2] - 0.05)
    eb = ebones.new(f"{name}Tip")
    eb.head, eb.tail = tip_head, tip_tail
    eb.parent = ebones[name]
    eb.use_connect = False
    eb.roll = 0.0
    tip_bones[name] = f"{name}Tip"
bpy.ops.object.mode_set(mode='OBJECT')
print("BONES created:", [f"{c}{i+1}" for c in CHAINS for i in range(len(CHAINS[c]))] + [n for n, _, _, _ in SKIRT_BONES],
      "TIPS:", sorted(tip_bones.values()))

# ---------- weight transfer ----------
def current_weights(obj, vi):
    return {obj.vertex_groups[g.group].name: g.weight for g in obj.data.vertices[vi].groups}

def set_weights(obj, vi, new):
    for g in list(obj.data.vertices[vi].groups):
        obj.vertex_groups[g.group].remove([vi])
    for name, w in new.items():
        if w <= 0:
            continue
        vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
        vg.add([vi], float(w), 'REPLACE')

def polyline_param(points, p):
    best_d2, best_s, total = None, 0.0, 0.0
    segs = []
    for a, b in zip(points[:-1], points[1:]):
        L = math.dist(a, b)
        segs.append((a, b, L))
        total += L
    acc = 0.0
    for a, b, L in segs:
        ab = np.array(b) - np.array(a)
        t = float(np.clip(np.dot(np.array(p) - np.array(a), ab) / (L * L), 0.0, 1.0))
        proj = np.array(a) + t * ab
        d2 = float(((np.array(p) - proj) ** 2).sum())
        if best_d2 is None or d2 < best_d2:
            best_d2, best_s = d2, (acc + t * L) / total
        acc += L
    return best_s

KNOTS = [(0.0, (1.0, 0.0, 0.0)), (0.34, (0.5, 0.5, 0.0)),
         (0.71, (0.0, 0.5, 0.5)), (1.0, (0.0, 0.0, 1.0))]
def chain_weights(s):
    for (s0, w0), (s1, w1) in zip(KNOTS[:-1], KNOTS[1:]):
        if s <= s1:
            f = (s - s0) / (s1 - s0) if s1 > s0 else 0.0
            return tuple(w0[i] + f * (w1[i] - w0[i]) for i in range(3))
    return KNOTS[-1][1]

hair_points = {}
for chain, segs in CHAINS.items():
    pts = [segs[0][0]] + [s[1] for s in segs]
    hair_points[chain] = pts
n_hair = {}
n_hair_skipped = 0
for chain, bl_list in tail_bl.items():
    n_hair[chain] = 0
    for obj, vi in bl_list:
        orig = current_weights(obj, vi)
        arm_w = sum(w for n, w in orig.items()
                    if any(t in n for t in ("Arm", "Hand", "Shoulder")))
        if arm_w > 0.5:
            n_hair_skipped += 1
            continue
        co = tuple(obj_bco[obj.name][vi])
        s = polyline_param(hair_points[chain], co)
        ws = chain_weights(s)
        set_weights(obj, vi, {f"{chain}{i + 1}": ws[i] for i in range(3)})
        n_hair[chain] += 1
print("HAIR re-weighted:", n_hair, "skipped arm-dominant:", n_hair_skipped)

skirt_centers = [deg for _, _, _, deg in SKIRT_BONES]
skirt_names = [n for n, _, _, _ in SKIRT_BONES]
n_skirt = 0
n_skirt_skipped = 0
if SKIRT_BONES:
    ax, az = sk["axis"]
    for obj, vi in skirt_bl:
        gx, gy, gz = obj_gco[obj.name][vi]
        ang = math.degrees(math.atan2(gz - az, gx - ax)) % 360.0
        cents = sorted(skirt_centers)
        lo_i = None
        for i, c in enumerate(cents):
            if ang >= c:
                lo_i = i
        if lo_i is None:
            lo_i = len(cents) - 1
        hi_i = (lo_i + 1) % len(cents)
        c_lo, c_hi = cents[lo_i], cents[hi_i]
        span = (c_hi - c_lo) % 360.0
        f = ((ang - c_lo) % 360.0) / span if span > 0 else 0.0
        orig = current_weights(obj, vi)
        # Skirt-part triangles can include arm/hand-dominant skin verts at
        # the fused arm/skirt contact. Transferring those to skirt bones
        # leaves them halfway between hand and skirt (blade sheet), so
        # arm-dominant verts keep their original weights.
        arm_w = sum(w for n, w in orig.items()
                    if any(t in n for t in ("Arm", "Hand", "Shoulder")))
        if arm_w > 0.5:
            n_skirt_skipped += 1
            continue
        total = sum(orig.values())
        new = {k: v * (1.0 - SKIRT_TRANSFER) for k, v in orig.items()}
        new[skirt_names[lo_i]] = new.get(skirt_names[lo_i], 0.0) + total * SKIRT_TRANSFER * (1.0 - f)
        new[skirt_names[hi_i]] = new.get(skirt_names[hi_i], 0.0) + total * SKIRT_TRANSFER * f
        set_weights(obj, vi, new)
        n_skirt += 1
print("SKIRT re-weighted:", n_skirt, "skipped arm-dominant:", n_skirt_skipped, "transfer frac:", SKIRT_TRANSFER)

# ---------- rest-pose check ----------
after = evaluated_positions()
diff = np.abs(after - before).max(axis=1)
print(f"REST_POSE max diff: {diff.max():.6f} | verts moved >1e-4: {(diff > 1e-4).sum()} | >1e-3: {(diff > 1e-3).sum()}")

# ---------- spring bone extension ----------
sb = arm.data.vrm_addon_extension.spring_bone1
COLLIDERS = P.get("colliders", [["mixamorig:Hips", 0.07], ["mixamorig:Spine", 0.07],
             ["mixamorig:LeftUpLeg", 0.055], ["mixamorig:RightUpLeg", 0.055],
             ["mixamorig:LeftArm", 0.045], ["mixamorig:RightArm", 0.045]])
for bone_name, radius in COLLIDERS:
    c = sb.add_collider(bpy.context, arm)
    c.node.bone_name = bone_name
    c.reset_bpy_object(bpy.context, arm)
    c.shape.sphere.offset = (0.0, 0.0, 0.0)
    c.shape.sphere.radius = radius
    print("COLLIDER", bone_name, "r=", radius, "uuid=", c.uuid[:8])
collider_uuids = [sb.colliders[i].uuid for i in range(len(sb.colliders))]
print("COLLIDER_UUIDS fresh:", [u[:8] for u in collider_uuids])
cg = sb.add_collider_group()
cg.vrm_name = "Body"
group_uuid = cg.uuid
for u in collider_uuids:
    ref = cg.add_collider()
    ref.collider_uuid = u
print("COLLIDER_GROUP Body uuid:", group_uuid[:8], "members:",
      [(cg.colliders[j].collider_uuid[:8] if cg.colliders[j].collider_uuid else "EMPTY")
       for j in range(len(cg.colliders))])

def add_spring(name, center, bone_names, stiffness, gravity, drag, hit_radius):
    spr = sb.add_spring()
    spr.vrm_name = name
    spr.center.bone_name = center
    for bn in bone_names:
        j = spr.add_joint()
        j.node.bone_name = bn
        j.stiffness = stiffness
        j.gravity_power = gravity
        j.gravity_dir = (0.0, 0.0, -1.0)
        j.drag_force = drag
        j.hit_radius = hit_radius
    sref = spr.add_collider_group()
    sref.collider_group_uuid = group_uuid
    print("SPRING", name, "center=", center, "joints=", bone_names)
    return spr

for chain in CHAINS:
    nseg = len(CHAINS[chain])
    add_spring(chain, "mixamorig:Head", [f"{chain}{i+1}" for i in range(nseg + 1)],
               stiffness=1.0, gravity=0.2, drag=0.5, hit_radius=0.015)
for sname, deg in [("SkirtFront", 0), ("SkirtFrontR", 60), ("SkirtBackR", 120),
                   ("SkirtBack", 180), ("SkirtBackL", 240), ("SkirtFrontL", 300)]:
    if sname in skirt_names:
        add_spring(sname, "mixamorig:Hips", [sname, sname + "Tip"],
                   stiffness=2.0, gravity=0.3, drag=0.5, hit_radius=0.02)

bpy.ops.wm.save_as_mainfile(filepath=blend_out)
print("SAVED", blend_out)
try:
    result = bpy.ops.export_scene.vrm(filepath=vrm_out)
    print("EXPORT_RESULT:", result)
except Exception as e:
    import traceback
    print("EXPORT_FAIL", e)
    traceback.print_exc()

import struct
with open(vrm_out, 'rb') as f:
    data = f.read()
clen, _ = struct.unpack('<II', data[12:20])
js = json.loads(data[20:20 + clen])
exts = js.get("extensions", {})
sbj = exts.get("VRMC_springBone", {})
print("VRM extensions:", sorted(exts.keys()))
print("SPRINGS:", [(s.get("name"), len(s.get("joints", [])),
                     s.get("center")) for s in sbj.get("springs", [])])
print("COLLIDERS:", len(sbj.get("colliders", [])),
      "GROUPS:", [(g.get("name"), len(g.get("colliders", []))) for g in sbj.get("colliderGroups", [])])
print("humanoid bones:", len(js["extensions"]["VRMC_humanoid"]["humanBones"]) if "VRMC_humanoid" in exts else "?")
print("morph targets:", js["meshes"][0]["primitives"][0].get("extras", {}).get("targetNames"))
print("DONE")

# ---- checkpoint: spring gate on the exported VRM ----
# Skirt recheck is skipped here (no fixed-GLB ref in this script); run the
# full gate with:
#   python3 tools/checkpoints.py validate spring <out.vrm> --ref <fixed.glb>
# Import is guarded (missing checkpoints.py only warns); the validation
# itself is NOT swallowed -- a crashing gate must fail loudly, and a
# failing gate stops the pipeline via SystemExit from emit_or_exit.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from checkpoints import validate_file, emit_or_exit
    _HAVE_CKPT = True
except Exception as _ckpt_err:
    _HAVE_CKPT = False
    print("CHECKPOINT spring skipped (checkpoints.py unavailable):", _ckpt_err)
if _HAVE_CKPT:
    _ok, _m, _c = validate_file("spring", vrm_out, rest_pose_max_diff=float(diff.max()))
    emit_or_exit("spring", WORKDIR, _m, _c, source=vrm_out)
