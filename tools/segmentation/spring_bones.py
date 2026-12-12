"""Add spring bones + colliders to the segmented run-01 model and export VRM.

ARM-FIX version of spring_bones.py: the input blend must come from
morph_export_v3.py (arm fixed, model faces Blender -Y / glTF +Z). All
hard-coded Blender coordinates are the v1 values rotated -90 deg about Z
(x,y,z) -> (y,-x,z); glTF coords are recovered from rotated Blender coords as
(-y, z, -x). Nothing else changed.
Usage:
  blender -b --python spring_bones_v2.py -- <blend_in> <blend_out> <vrm_out> [skirt_transfer]
  skirt_transfer: fraction of each skirt vert's weight moved to skirt bones (default 0.6)

What it does (all on a COPY; the input blend is never modified):
1. Map glTF tail-mask + skirt-part verts to Blender verts (nearest neighbour, tol 1e-3).
2. Create 2 hair chains (3 bones each, children of Head) along the measured tail
   centroids, and 6 skirt bones (children of Hips) around the skirt.
3. Transfer weights: tail verts -> chain bones only (piecewise-linear along the
   chain); skirt verts -> 60% to the two nearest skirt bones by angle, 40% kept
   on the original bones (fix3 weights preserved proportionally).
4. VRM spring bone extension: 2 hair springs (center Head) + 6 skirt springs
   (center Hips), one collider group "Body" (Hips/Spine/UpLegs/Arms spheres),
   referenced by every spring.
5. Verify rest-pose evaluated positions are unchanged (max diff printed).
6. Save blend, export VRM, print VRMC_springBone JSON summary.
0 Tripo credits.
"""
import bpy, sys, os, json, math
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
blend_in, blend_out, vrm_out = argv[0], argv[1], argv[2]
SKIRT_TRANSFER = float(argv[3]) if len(argv) > 3 else 0.6
# Workdir holds pos.npy / tail_mask.npy / part_skirt_orig_idx.npy (written by split.py).
# 5th arg overrides it; default is the directory of <blend_in>.
SEG = argv[4] if len(argv) > 4 else os.path.dirname(os.path.abspath(blend_in))

bpy.ops.wm.open_mainfile(filepath=blend_in)
arm = mesh = None
for o in bpy.data.objects:
    if o.type == 'ARMATURE':
        arm = o
    if o.type == 'MESH' and (mesh is None or len(o.data.vertices) > len(mesh.data.vertices)):
        mesh = o
assert arm and mesh, "armature or mesh missing"
print("MESH", mesh.name, "verts:", len(mesh.data.vertices))

# ---------- map glTF parts -> Blender verts (nearest neighbour) ----------
pos = np.load(f"{SEG}/pos.npy")           # glTF positions (11708, 3)
tail_mask = np.load(f"{SEG}/tail_mask.npy")
skirt_idx = np.load(f"{SEG}/part_skirt_orig_idx.npy")
verts = mesh.data.vertices
bco = np.array([tuple(v.co) for v in verts], dtype=np.float64)  # Blender (x,y,z)
gco = np.stack([-bco[:, 1], bco[:, 2], -bco[:, 0]], axis=1)      # -> orig glTF (x,y,z); input blend is arm-fixed (rotated -90 deg about Z)

def map_gltf_to_blender(gltf_idx):
    """Return sorted list of Blender vertex indices within 1e-3 of any glTF vert."""
    pp = pos[gltf_idx]
    out = set()
    for s in range(0, len(verts), 1000):
        chunk = np.arange(s, min(s + 1000, len(verts)))
        d2 = ((gco[chunk, None, :] - pp[None, :, :]) ** 2).sum(axis=2)
        hit = d2.min(axis=1) < 1e-6
        out.update(chunk[hit].tolist())
    return sorted(out)

tail_gltf = np.where(tail_mask)[0]
tail_bl = map_gltf_to_blender(tail_gltf)
skirt_bl = map_gltf_to_blender(skirt_idx)
print("TAIL Blender verts:", len(tail_bl), "| SKIRT Blender verts:", len(skirt_bl))

# ---------- rest-pose evaluated positions BEFORE ----------
def evaluated_positions():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = mesh.evaluated_get(dg)
    return np.array([tuple(v.co) for v in ev.data.vertices], dtype=np.float64)
before = evaluated_positions()

# ---------- create bones ----------
# Blender coords (x, y, z), z = up. Chains from measured tail centroids.
CHAINS = {
    "HairR": [((-0.102, -0.007, 0.846), (-0.131, 0.031, 0.743)),
              ((-0.131, 0.031, 0.743), (-0.188, 0.073, 0.641)),
              ((-0.188, 0.073, 0.641), (-0.151, 0.109, 0.575))],
    "HairL": [((0.107, 0.005, 0.842), (0.127, 0.027, 0.750)),
              ((0.127, 0.027, 0.750), (0.188, 0.073, 0.640)),
              ((0.188, 0.073, 0.640), (0.152, 0.110, 0.576))],
}
# skirt bones: glTF angle -> Blender offset (r*cos, -r*sin); head r=0.085 z=0.60, tail r=0.105 z=0.40
SKIRT_BONES = []
for name, deg in [("SkirtFront", 0), ("SkirtFrontR", 60), ("SkirtBackR", 120),
                  ("SkirtBack", 180), ("SkirtBackL", 240), ("SkirtFrontL", 300)]:
    th = math.radians(deg)
    hx, hy = 0.002 - 0.085 * math.sin(th), -(0.045 + 0.085 * math.cos(th))
    tx, ty = 0.002 - 0.105 * math.sin(th), -(0.045 + 0.105 * math.cos(th))
    SKIRT_BONES.append((name, (hx, hy, 0.60), (tx, ty, 0.40), deg))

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
# ---------- tip bones (chain ends) ----------
# three-vrm builds one simulated joint per CONSECUTIVE PAIR of a spring's
# joint list (joint N's tail = joint N+1's head). The last joint of a chain
# is never simulated, and a single-joint spring (our 6 skirt springs)
# simulates NOTHING. So every chain needs an extra tip bone as its last
# joint: HairR4/HairL4 + Skirt*Tip. Tip bones carry no vertex weights;
# they only give the parent joint a tail reference.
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
    eb = ebones.new(f"{chain}4")
    eb.head, eb.tail = tip_head, tip_tail
    eb.parent = ebones[f"{chain}3"]
    eb.use_connect = False
    eb.roll = 0.0
    tip_bones[chain] = f"{chain}4"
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
print("BONES created:", [f"{c}{i+1}" for c in CHAINS for i in range(3)] + [n for n, _, _, _ in SKIRT_BONES],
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
    """Fraction along polyline (list of 3D points) of the projection of p."""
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

# hair: replace all weights with chain weights
hair_points = {}
for chain, segs in CHAINS.items():
    pts = [segs[0][0]] + [s[1] for s in segs]
    hair_points[chain] = pts
n_hair = {"HairR": 0, "HairL": 0}
n_hair_skipped = 0
for vi in tail_bl:
    orig = current_weights(vi)
    arm_w = sum(w for n, w in orig.items()
                if any(t in n for t in ("Arm", "Hand", "Shoulder")))
    if arm_w > 0.5:
        n_hair_skipped += 1
        continue
    co = tuple(bco[vi])
    chain = "HairR" if co[0] < 0 else "HairL"  # arm-fixed frame: HairR at x<0
    s = polyline_param(hair_points[chain], co)
    ws = chain_weights(s)
    set_weights(vi, {f"{chain}{i + 1}": ws[i] for i in range(3)})
    n_hair[chain] += 1
print("HAIR re-weighted:", n_hair, "skipped arm-dominant:", n_hair_skipped)

# skirt: keep (1-frac) on original bones, move frac to the two nearest skirt bones by angle
skirt_centers = [deg for _, _, _, deg in SKIRT_BONES]
skirt_names = [n for n, _, _, _ in SKIRT_BONES]
n_skirt = 0
n_skirt_skipped = 0
for vi in skirt_bl:
    gx, gy, gz = gco[vi]  # glTF coords
    ang = math.degrees(math.atan2(gz + 0.002, gx - 0.033)) % 360.0
    # find adjacent centers
    import bisect
    cents = sorted(skirt_centers)
    # locate bracketing pair on the circle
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

# ---------- spring bone extension ----------
sb = arm.data.vrm_addon_extension.spring_bone1
COLLIDERS = [("mixamorig:Hips", 0.07), ("mixamorig:Spine", 0.07),
             ("mixamorig:LeftUpLeg", 0.055), ("mixamorig:RightUpLeg", 0.055),
             ("mixamorig:LeftArm", 0.045), ("mixamorig:RightArm", 0.045)]
collider_uuids = []
for bone_name, radius in COLLIDERS:
    c = sb.add_collider(bpy.context, arm)
    c.node.bone_name = bone_name
    c.reset_bpy_object(bpy.context, arm)
    c.shape.sphere.offset = (0.0, 0.0, 0.0)
    c.shape.sphere.radius = radius
    # NOTE: do NOT keep the wrapper `c` -- each collection add() can reallocate
    # the RNA collection and invalidate earlier wrappers (reads return garbage
    # or segfault). Read the uuid immediately (valid here) or re-fetch by index.
    print("COLLIDER", bone_name, "r=", radius, "uuid=", c.uuid[:8])
# Re-fetch uuids fresh by index (immediate reads, no stored wrappers).
collider_uuids = [sb.colliders[i].uuid for i in range(len(sb.colliders))]
print("COLLIDER_UUIDS fresh:", [u[:8] for u in collider_uuids])
cg = sb.add_collider_group()
cg.vrm_name = "Body"
group_uuid = cg.uuid  # plain string, safe to keep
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
        j.gravity_dir = (0.0, 0.0, -1.0)  # Blender Z-down -> exports as VRM (0,-1,0)
        j.drag_force = drag
        j.hit_radius = hit_radius
    sref = spr.add_collider_group()
    sref.collider_group_uuid = group_uuid  # stored string, not a stale wrapper
    print("SPRING", name, "center=", center, "joints=", bone_names)
    return spr

add_spring("HairR", "mixamorig:Head", ["HairR1", "HairR2", "HairR3", "HairR4"],
           stiffness=1.0, gravity=0.2, drag=0.5, hit_radius=0.015)
add_spring("HairL", "mixamorig:Head", ["HairL1", "HairL2", "HairL3", "HairL4"],
           stiffness=1.0, gravity=0.2, drag=0.5, hit_radius=0.015)
for sname, deg in [("SkirtFront", 0), ("SkirtFrontR", 60), ("SkirtBackR", 120),
                   ("SkirtBack", 180), ("SkirtBackL", 240), ("SkirtFrontL", 300)]:
    add_spring(sname, "mixamorig:Hips", [sname, sname + "Tip"],
               stiffness=2.0, gravity=0.3, drag=0.5, hit_radius=0.02)

# ---------- save + export ----------
bpy.ops.wm.save_as_mainfile(filepath=blend_out)
print("SAVED", blend_out)
try:
    result = bpy.ops.export_scene.vrm(filepath=vrm_out)
    print("EXPORT_RESULT:", result)
except Exception as e:
    import traceback
    print("EXPORT_FAIL", e)
    traceback.print_exc()

# ---------- verify exported VRM JSON ----------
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
print("humanoid bones:", len(exts.get("VRMC_vrm", {}).get("humanoid", {}).get("humanBones", [])))
print("morph targets:", len(js["meshes"][0]["primitives"][0].get("targets", [])))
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
    emit_or_exit("spring", SEG, _m, _c, source=vrm_out)
