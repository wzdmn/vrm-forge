"""Generalized spring bones + colliders (adapted from armfix/spring_bones_v2.py).
Input blend must come from morph_export_gen.py (arm-fixed, model faces glTF +Z).
Chains and skirt/coat bones are specified in ORIGINAL glTF coords in the params
JSON and converted to arm-fixed Blender coords as (bx,by,bz)=(-gz,-gx,gy).

P0 layout (2026-12-13):
* skirt chains in 8 directions (angles come from tail_r_by_angle keys;
  legacy 6-direction params still work),
* root-hard / tip-soft parameter gradients (skirt stiffness 2.2->1.2,
  drag 0.65->0.55, gravity 0.06; hair stiffness 1.4->0.7, drag
  0.50->0.35, gravity 0.15),
* no spring center (a center cancels inertia; the physics gate in
  checkpoints.py fails any spring that sets one),
* collision: hair springs collide with a Body group of spheres
  (Hips/Spine/arms); each skirt chain collides only with the two thigh
  capsules (10%-88% of the thigh segment, r=0.055) plus its own ball
  wall -- a sphere of R=0.45 whose centre sits inward of the hem so
  the wall surface rests hit_radius+0.012 inside the hem ring and
  blocks inward swing before the skirt reaches the legs.  Skirt chains
  do not collide with each other.

Collider offsets are Blender bone-local coordinates
(bone.matrix_local.inverted() @ desired point); verified 2026-12-13
that the VRM add-on exports them so the JSON world position lands
exactly on the desired point.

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
arm = mesh = None
for o in bpy.data.objects:
    if o.type == 'ARMATURE':
        arm = o
    if o.type == 'MESH' and (mesh is None or len(o.data.vertices) > len(mesh.data.vertices)):
        mesh = o
assert arm and mesh, "armature or mesh missing"
print("MESH", mesh.name, "verts:", len(mesh.data.vertices))

pos = np.load(f"{WORKDIR}/pos.npy")  # glTF positions of the fixed GLB
verts = mesh.data.vertices
bco = np.array([tuple(v.co) for v in verts], dtype=np.float64)  # Blender (x,y,z)
gco = np.stack([-bco[:, 1], bco[:, 2], -bco[:, 0]], axis=1)      # -> orig glTF (x,y,z)

def map_gltf_to_blender(gltf_idx):
    pp = pos[gltf_idx]
    out = set()
    for s in range(0, len(verts), 1000):
        chunk = np.arange(s, min(s + 1000, len(verts)))
        d2 = ((gco[chunk, None, :] - pp[None, :, :]) ** 2).sum(axis=2)
        hit = d2.min(axis=1) < 1e-6
        out.update(chunk[hit].tolist())
    return sorted(out)

# ---------- hair tail verts: selected from the fixed GLB by color/dom/region ----------
CHAINS = {}
for name, pts in P.get("hair_chains", {}).items():
    CHAINS[name] = [(gltf_to_blender(pts[i]), gltf_to_blender(pts[i + 1])) for i in range(len(pts) - 1)]
tail_bl = {}  # chain -> [blender vert idx]
if CHAINS:
    import struct as _st
    hs = P["hair_selector"]
    if hs.get("part_hair"):
        # Auto pipeline: split hair-part verts are the reliable selector
        # (colour boxes also match skin/clothes).  Keep only long side hair.
        hair_idx = np.load(f"{WORKDIR}/part_hair_orig_idx.npy")
        fpos = pos
        hp = pos[hair_idx] if len(hair_idx) else np.zeros((0, 3))
        keep = ((hp[:, 1] < hs.get("y_max", 9.0))
                & (hp[:, 1] > hs.get("y_min", 0.0))
                & (np.abs(hp[:, 2]) > hs.get("z_abs_min", 0.0)))
        sel = hair_idx[keep] if len(hair_idx) else hair_idx
        print(f"HAIR candidates from part_hair: {len(sel)}")
    else:
        data = open(hs["fixed_glb"], "rb").read()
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
        # Decode the embedded texture with Blender's own image loader
        # (no PIL dependency: portable Blender does not ship it).
        # Blender pixels are float RGBA, row 0 at the bottom; glTF UV
        # v=0 is the top row, hence the flipped row index.
        _tmp_img = os.path.join(WORKDIR, "_hair_selector_tex.bin")
        with open(_tmp_img, "wb") as _f:
            _f.write(binchunk[bv.get("byteOffset", 0):
                              bv.get("byteOffset", 0) + bv["byteLength"]])
        _bimg = bpy.data.images.load(_tmp_img)
        # Non-Color keeps raw sRGB byte values (the colour box was
        # derived from sRGB sampling in auto_params.py); the default
        # sRGB->linear conversion would darken every sample.
        _bimg.colorspace_settings.name = 'Non-Color'
        W, H = _bimg.size
        _px = np.empty(W * H * 4, dtype=np.float32)
        _bimg.pixels.foreach_get(_px)
        carr = (_px.reshape(H, W, 4)[:, :, :3] * 255.0).astype(int)
        bpy.data.images.remove(_bimg)
        os.remove(_tmp_img)
        cu = np.clip((fuv[:, 0] * W).astype(int), 0, W - 1)
        cv = np.clip(((1.0 - fuv[:, 1]) * H).astype(int), 0, H - 1)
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
SKIRT_NAMES = {0: "SkirtFront", 45: "SkirtFrontR", 60: "SkirtFrontR",
               90: "SkirtRight", 120: "SkirtBackR", 135: "SkirtBackR",
               180: "SkirtBack", 225: "SkirtBackL", 240: "SkirtBackL",
               270: "SkirtLeft", 300: "SkirtFrontL", 315: "SkirtFrontL"}
skirt_bl = []
SKIRT_BONES = []
sk = P.get("skirt_bones")
if sk:
    sk_idx = np.load(f"{WORKDIR}/part_skirt_orig_idx.npy")
    skirt_bl = map_gltf_to_blender(sk_idx)
    ax, az = sk["axis"]
    for deg in sorted(int(d) for d in sk["tail_r_by_angle"]):
        name = SKIRT_NAMES[deg]
        th = math.radians(deg)
        r_head = sk["head_r"]; r_tail = sk["tail_r_by_angle"][str(deg)]
        head_g = (ax + r_head * math.cos(th), sk["head_y"], az + r_head * math.sin(th))
        tail_g = (ax + r_tail * math.cos(th), sk["tail_y"], az + r_tail * math.sin(th))
        SKIRT_BONES.append((name, gltf_to_blender(head_g), gltf_to_blender(tail_g), deg))
    print("SKIRT Blender verts:", len(skirt_bl),
          "chains:", [(n, d) for n, _, _, d in SKIRT_BONES])

# ---------- rest-pose evaluated positions BEFORE ----------
def evaluated_positions():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = mesh.evaluated_get(dg)
    return np.array([tuple(v.co) for v in ev.data.vertices], dtype=np.float64)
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
def current_weights(vi):
    return {mesh.vertex_groups[g.group].name: g.weight for g in verts[vi].groups}

def set_weights(vi, new):
    for g in list(verts[vi].groups):
        mesh.vertex_groups[g.group].remove([vi])
    for name, w in new.items():
        if w <= 0:
            continue
        vg = mesh.vertex_groups.get(name) or mesh.vertex_groups.new(name=name)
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
    for vi in bl_list:
        # Position-based mapping can pull in arm/hand-dominant skin verts
        # fused against the hair (mint twin-tail sheet, 2026-12-12);
        # re-weighting those to a hair chain stretches them across the arm.
        orig = current_weights(vi)
        arm_w = sum(w for n, w in orig.items()
                    if any(t in n for t in ("Arm", "Hand", "Shoulder")))
        if arm_w > 0.5:
            n_hair_skipped += 1
            continue
        co = tuple(bco[vi])
        s = polyline_param(hair_points[chain], co)
        ws = chain_weights(s)
        set_weights(vi, {f"{chain}{i + 1}": ws[i] for i in range(3)})
        n_hair[chain] += 1
print("HAIR re-weighted:", n_hair, "skipped arm-dominant:", n_hair_skipped)

skirt_centers = [deg for _, _, _, deg in SKIRT_BONES]
skirt_names = [n for n, _, _, _ in SKIRT_BONES]
n_skirt = 0
n_skirt_skipped = 0
if SKIRT_BONES:
    ax, az = sk["axis"]
    for vi in skirt_bl:
        gx, gy, gz = gco[vi]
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
        orig = current_weights(vi)
        # Skirt-part triangles can include arm/hand-dominant skin verts at
        # the fused arm/skirt contact. Transferring those to skirt bones
        # leaves them halfway between hand and skirt (blade sheet), so
        # arm-dominant verts keep their original weights (same guard as
        # spring_bones_asm.py; mint twin-tail 2026-12-12).
        arm_w = sum(w for n, w in orig.items()
                    if any(t in n for t in ("Arm", "Hand", "Shoulder")))
        if arm_w > 0.5:
            n_skirt_skipped += 1
            continue
        total = sum(orig.values())
        new = {k: v * (1.0 - SKIRT_TRANSFER) for k, v in orig.items()}
        new[skirt_names[lo_i]] = new.get(skirt_names[lo_i], 0.0) + total * SKIRT_TRANSFER * (1.0 - f)
        new[skirt_names[hi_i]] = new.get(skirt_names[hi_i], 0.0) + total * SKIRT_TRANSFER * f
        set_weights(vi, new)
        n_skirt += 1
print("SKIRT re-weighted:", n_skirt, "skipped arm-dominant:", n_skirt_skipped, "transfer frac:", SKIRT_TRANSFER)

# ---------- rest-pose check ----------
after = evaluated_positions()
diff = np.abs(after - before).max(axis=1)
print(f"REST_POSE max diff: {diff.max():.6f} | verts moved >1e-4: {(diff > 1e-4).sum()} | >1e-3: {(diff > 1e-3).sum()}")

# ---------- spring bone extension (P0 layout) ----------
from mathutils import Vector as _Vector
sb = arm.data.vrm_addon_extension.spring_bone1

def bone_local_point(bone_name, blender_point):
    """Desired armature-space point -> collider offset (bone-local)."""
    bone = arm.data.bones[bone_name]
    return tuple(bone.matrix_local.inverted() @ _Vector(blender_point))

def add_sphere_collider(bone_name, radius, blender_point=None):
    c = sb.add_collider(bpy.context, arm)
    c.node.bone_name = bone_name
    c.reset_bpy_object(bpy.context, arm)
    c.shape.sphere.offset = (bone_local_point(bone_name, blender_point)
                             if blender_point is not None else (0.0, 0.0, 0.0))
    c.shape.sphere.radius = radius
    print("COLLIDER sphere", bone_name, "r=", radius,
          "offset=", tuple(round(v, 4) for v in c.shape.sphere.offset))
    return c.uuid

def add_capsule_collider(bone_name, radius, blender_a, blender_b):
    c = sb.add_collider(bpy.context, arm)
    c.node.bone_name = bone_name
    c.reset_bpy_object(bpy.context, arm)
    c.shape_type = 'Capsule'
    c.shape.capsule.offset = bone_local_point(bone_name, blender_a)
    c.shape.capsule.tail = bone_local_point(bone_name, blender_b)
    c.shape.capsule.radius = radius
    print("COLLIDER capsule", bone_name, "r=", radius,
          "offset=", tuple(round(v, 4) for v in c.shape.capsule.offset),
          "tail=", tuple(round(v, 4) for v in c.shape.capsule.tail))
    return c.uuid

def add_group(name, collider_uuids):
    cg = sb.add_collider_group()
    cg.vrm_name = name
    for u in collider_uuids:
        ref = cg.add_collider()
        ref.collider_uuid = u
    print("COLLIDER_GROUP", name, "members:", len(collider_uuids))
    return cg.uuid

# Body spheres for the hair springs.
body_uuids = [add_sphere_collider(b, r) for b, r in
              [("mixamorig:Hips", 0.07), ("mixamorig:Spine", 0.07),
               ("mixamorig:LeftArm", 0.045), ("mixamorig:RightArm", 0.045)]]
body_group_uuid = add_group("Body", body_uuids)

# Skirt collision: thigh capsules + one ball wall per chain.
SKIRT_HIT_RADIUS = 0.02
WALL_RADIUS = 0.45
WALL_GAP = SKIRT_HIT_RADIUS + 0.012  # rest clearance beyond hit radius
skirt_group_uuid = {}
if SKIRT_BONES:
    thigh_uuids = []
    for leg in ("mixamorig:LeftUpLeg", "mixamorig:RightUpLeg"):
        bone = arm.data.bones[leg]
        a = bone.head_local.lerp(bone.tail_local, 0.10)
        b = bone.head_local.lerp(bone.tail_local, 0.88)
        thigh_uuids.append(add_capsule_collider(leg, 0.055, tuple(a), tuple(b)))
    ax_b, ay_b = -sk["axis"][1], -sk["axis"][0]  # skirt axis, Blender XY
    for name, head, tail, deg in SKIRT_BONES:
        ux, uy = tail[0] - ax_b, tail[1] - ay_b
        norm = math.hypot(ux, uy)
        ux, uy = ux / norm, uy / norm
        wall_center = (tail[0] - ux * (WALL_RADIUS + WALL_GAP),
                       tail[1] - uy * (WALL_RADIUS + WALL_GAP),
                       tail[2])
        wall_uuid = add_sphere_collider("mixamorig:Hips", WALL_RADIUS,
                                        wall_center)
        skirt_group_uuid[name] = add_group(name, thigh_uuids + [wall_uuid])
        print(f"WALL {name} deg={deg} hem={tuple(round(v, 4) for v in tail)} "
              f"centre={tuple(round(v, 4) for v in wall_center)}")

def _gradient(n, root, tip):
    if n == 1:
        return [root]
    return [root + (tip - root) * i / (n - 1) for i in range(n)]

def add_spring(name, bone_names, stiffness, gravity, drag, hit_radius,
               group_uuid):
    """stiffness/drag are (root, tip) gradient endpoints; no center."""
    spr = sb.add_spring()
    spr.vrm_name = name
    spr.center.bone_name = ""  # a center cancels inertia; gate enforces
    n = len(bone_names)
    stiffs = _gradient(n, *stiffness)
    drags = _gradient(n, *drag)
    for i, bn in enumerate(bone_names):
        j = spr.add_joint()
        j.node.bone_name = bn
        j.stiffness = stiffs[i]
        j.gravity_power = gravity
        j.gravity_dir = (0.0, 0.0, -1.0)
        j.drag_force = drags[i]
        j.hit_radius = hit_radius
    sref = spr.add_collider_group()
    sref.collider_group_uuid = group_uuid
    print("SPRING", name, "joints=", bone_names,
          "stiffness=", [round(s, 3) for s in stiffs],
          "drag=", [round(d, 3) for d in drags], "gravity=", gravity)
    return spr

for chain in CHAINS:
    nseg = len(CHAINS[chain])
    add_spring(chain, [f"{chain}{i+1}" for i in range(nseg + 1)],
               stiffness=(1.4, 0.7), gravity=0.15, drag=(0.50, 0.35),
               hit_radius=0.015, group_uuid=body_group_uuid)
for name, _head, _tail, _deg in SKIRT_BONES:
    add_spring(name, [name, name + "Tip"],
               stiffness=(2.2, 1.2), gravity=0.06, drag=(0.65, 0.55),
               hit_radius=SKIRT_HIT_RADIUS,
               group_uuid=skirt_group_uuid[name])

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
