"""Add blink + aa + ih + ou + ee + oh shape keys to the segmented model, bind VRM
expressions, convert to MToon and export VRM. Copy of morph_export_v2.py plus the
ARM FIX: rotate the whole skeleton -90 deg about Blender Z (glTF -90 deg about Y,
model faces glTF +X -> +Z, VRM standard) BEFORE export, so the exporter's T-pose
normalisation (arms -> Blender +/-X) lands sideways instead of forward/backward.
Usage:
blender -b --python morph_export_v3.py -- <segmented.glb> <out.vrm> <out.blend>
0 Tripo credits. Writes only to the work dir; never touches segmented-mtoon.vrm
or mvp/data/models/."""
import bpy, sys, os, json, traceback
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
glb_path, out_vrm, out_blend = argv[0], argv[1], argv[2]
# Workdir holds pos.npy + part_*_orig_idx.npy (written by split.py).
# 4th arg overrides it; default is the directory of <segmented.glb>.
SEG = argv[3] if len(argv) > 3 else os.path.dirname(os.path.abspath(glb_path))
SHADE = float(os.environ.get("MTOON_SHADE", "0.8"))
SHIFT = float(os.environ.get("MTOON_SHIFT", "-0.2"))
OUTLINE = float(os.environ.get("MTOON_OUTLINE", "0.01"))
TOONY = float(os.environ.get("MTOON_TOONY", "0.9"))

# ---- part membership: glTF position (rounded) -> part name ----
pos = np.load(f"{SEG}/pos.npy")
# Part membership by nearest-neighbour against each part's original positions,
# priority eyeA/eyeB/mouth > hair > skirt > body (boundary verts are shared, and
# their morph falloff is ~0 at the boundary, so either label moves them ~0).
# Tolerance 1e-3: positions are quantized to 1/512 (~0.002), importer float drift ~1e-7.
PART_ORDER = ["eyeA", "eyeB", "mouth", "hair", "skirt", "body"]
part_pos = {n: pos[np.load(f"{SEG}/part_{n}_orig_idx.npy")] for n in PART_ORDER}

EYE = {"eyeA": (0.881, 0.041), "eyeB": (0.879, -0.013)}  # (cy, cz) glTF
EYE_R = (0.022, 0.028)  # (ry, rz)
MOUTH_C = (0.842, 0.019)
MOUTH_R = (0.016, 0.022)

bpy.ops.wm.read_factory_settings(use_empty=True)
try:
    bpy.ops.preferences.addon_enable(module="VRM_Addon_for_Blender-release")
except Exception as e:
    print("ADDON_ENABLE_FAIL", e)

bpy.ops.import_scene.gltf(filepath=glb_path)
arm = None; mesh_obj = None
for obj in bpy.data.objects:
    if obj.type == 'ARMATURE':
        arm = obj
    if obj.type == 'MESH' and (mesh_obj is None or len(obj.data.vertices) > len(mesh_obj.data.vertices)):
        mesh_obj = obj
if arm is None or mesh_obj is None:
    raise RuntimeError("armature or mesh missing after import")
print("MESH", mesh_obj.name, "verts:", len(mesh_obj.data.vertices))

# ---- classify Blender verts into parts (Blender co (x,y,z) -> glTF (x,z,-y)) ----
verts = mesh_obj.data.vertices
bco = np.array([tuple(v.co) for v in verts], dtype=np.float64)  # Blender (x,y,z)
gco = np.stack([bco[:, 0], bco[:, 2], -bco[:, 1]], axis=1)  # -> glTF (x,y,z)
part = np.array(["unknown"] * len(verts), dtype=object)
remaining = np.ones(len(verts), dtype=bool)
for name in PART_ORDER:
    if not remaining.any():
        break
    pp = part_pos[name]
    idxs = np.where(remaining)[0]
    for s in range(0, len(idxs), 1000):
        chunk = idxs[s:s + 1000]
        d2 = ((gco[chunk, None, :] - pp[None, :, :]) ** 2).sum(axis=2)
        mind = np.sqrt(d2.min(axis=1))
        hit = mind < 1e-3
        part[chunk[hit]] = name
        remaining[chunk[hit]] = False
print("part matched, remaining unknown:", int(remaining.sum()))
import collections
print("part counts in Blender:", dict(collections.Counter(part.tolist())))
assert (part != "unknown").all(), f"{(part=='unknown').sum()} verts unclassified!"

def falloff(gltf_y, gltf_z, cy, cz, ry, rz):
    dy = (gltf_y - cy) / ry; dz = (gltf_z - cz) / rz
    r2 = dy * dy + dz * dz
    return max(0.0, 1.0 - r2)

# ---- shape keys ----
# blink + aa identical to morph_export.py; ih/ou/ee/oh added the same way.
# Mouth patch (glTF coords: Y = vertical, Z = across the face, +X = out of face).
# Every mouth morph also gets a jaw component (lower-face body verts drop),
# because aa v1 proved a lip-only morph reads too weak (30 px -> 249 px).
import math as _math
basis = mesh_obj.shape_key_add(name="Basis")
blink_key = mesh_obj.shape_key_add(name="blink")
aa_key = mesh_obj.shape_key_add(name="aa")
ih_key = mesh_obj.shape_key_add(name="ih")
ou_key = mesh_obj.shape_key_add(name="ou")
ee_key = mesh_obj.shape_key_add(name="ee")
oh_key = mesh_obj.shape_key_add(name="oh")
blink_data = blink_key.data; aa_data = aa_key.data
ih_data = ih_key.data; ou_data = ou_key.data
ee_data = ee_key.data; oh_data = oh_key.data
# mouth morph params: (open_y, stretch_z, bulge_x, narrow_z, narrow_y, jaw_drop)
#   open_y: lips part vertically (+/- by side of centre line)
#   stretch_z: corners pulled sideways (sign of z-cz)
#   bulge_x: lips pushed out of the face (+X)
#   narrow_z/narrow_y: lips pulled toward centre (rounding, 0..1 fraction)
#   jaw_drop: max drop of the lower-face jaw patch (same ellipse as aa)
MOUTH_MORPHS = {
    "aa": (0.008, 0.0, 0.002, 0.0, 0.0, 0.010),
    "ih": (0.005, 0.008, 0.001, 0.0, 0.0, 0.005),   # corners pulled wide, slightly open
    "ou": (0.0, 0.0, 0.012, 0.7, 0.5, 0.003),      # lips pushed forward, rounded/narrowed
                                             # v3: narrowed harder (0.35->0.5->0.7) — the painted
                                             # mouth line is shorter than the patch, so its
                                             # endpoints sit where falloff is small; v1 25 px,
                                             # v2 28 px, both too weak to read
    "ee": (0.004, 0.009, 0.001, 0.0, 0.0, 0.005),   # wide grin stretch, slight open
    "oh": (0.007, 0.0, 0.002, 0.25, 0.0, 0.008),    # round open O
}
mouth_data = {"aa": aa_data, "ih": ih_data, "ou": ou_data, "ee": ee_data, "oh": oh_data}
n_moved = {k: 0 for k in ["blink"] + list(MOUTH_MORPHS)}
max_d = {k: 0.0 for k in ["blink"] + list(MOUTH_MORPHS)}

def jaw_weight(gy, gz, v, gx):
    """Plateau falloff of the lower-face jaw patch (same ellipse as aa v1)."""
    cy, cz = 0.828, 0.019
    ry, rz = 0.025, 0.035
    dy_n = (gy - cy) / ry; dz_n = (gz - cz) / rz
    r2 = dy_n * dy_n + dz_n * dz_n
    if r2 >= 1.0 or gy >= 0.842 or v.normal.x <= 0.4 or gx <= 0.06:
        return 0.0
    r = _math.sqrt(r2)
    return 1.0 if r < 0.5 else 0.5 * (1.0 + _math.cos(_math.pi * (r - 0.5) / 0.5))

for i, v in enumerate(verts):
    gx, gy, gz = v.co.x, v.co.z, -v.co.y  # glTF coords
    p = part[i]
    if p in ("eyeA", "eyeB"):
        cy, cz = EYE[p]
        ry, rz = EYE_R
        w = falloff(gy, gz, cy, cz, ry, rz)
        if w > 0:
            dy = -(gy - cy) * 0.85 * w  # squash toward eye center line (glTF Y -> Blender Z)
            blink_data[i].co.z = v.co.z + dy
            n_moved["blink"] += 1
            max_d["blink"] = max(max_d["blink"], abs(dy))
    elif p == "mouth":
        cy, cz = MOUTH_C
        ry, rz = MOUTH_R
        w = falloff(gy, gz, cy, cz, ry, rz)
        if w > 0:
            sgn_y = 1.0 if gy > cy else -1.0
            sgn_z = 1.0 if gz > cz else -1.0
            for name, (open_y, stretch_z, bulge_x, narrow_z, narrow_y, _jaw) in MOUTH_MORPHS.items():
                d = mouth_data[name]
                dy = sgn_y * open_y * w - (gy - cy) * narrow_y * w
                dz = sgn_z * stretch_z * w - (gz - cz) * narrow_z * w
                dx = bulge_x * w
                # glTF (dx, dy, dz) -> Blender (x, -z, y)
                d[i].co.x = v.co.x + dx
                d[i].co.y = v.co.y - dz
                d[i].co.z = v.co.z + dy
                n_moved[name] += 1
                max_d[name] = max(max_d[name], abs(dy), abs(dz), abs(dx))
    elif p == "body":
        # jaw/chin component: lower-face verts below the mouth drop with the
        # jaw so the open mouth reads as a jaw drop, not just stretched lips.
        wj = jaw_weight(gy, gz, v, gx)
        if wj > 0:
            for name, (_o, _s, _b, _nz, _ny, jaw) in MOUTH_MORPHS.items():
                if jaw <= 0:
                    continue
                d = mouth_data[name]
                dy = -jaw * wj
                d[i].co.z = v.co.z + dy
                n_moved[name] += 1
                max_d[name] = max(max_d[name], abs(dy))
for _k in ["blink", "aa", "ih", "ou", "ee", "oh"]:
    print(f"{_k} verts moved: {n_moved[_k]}, max |d|={max_d[_k]:.4f}")

# ---- MToon conversion (same as export_vrm_mtoon.py) ----
for mat in list(bpy.data.materials):
    if not mat.use_nodes:
        continue
    if not any(n.type == 'BSDF_PRINCIPLED' for n in (mat.node_tree.nodes if mat.node_tree else [])):
        continue
    mat.vrm_addon_extension.mtoon1.enabled = True
    ext = mat.vrm_addon_extension.mtoon1.extensions.vrmc_materials_mtoon
    base_tex = mat.vrm_addon_extension.mtoon1.pbr_metallic_roughness.base_color_texture.index.source
    if base_tex is not None:
        ext.shade_multiply_texture.index.source = base_tex
    ext.shade_color_factor = (SHADE, SHADE, SHADE)
    ext.shading_toony_factor = TOONY
    ext.shading_shift_factor = SHIFT
    ext.outline_width_mode = 'worldCoordinates'
    ext.outline_width_factor = OUTLINE
    ext.outline_color_factor = (0.0, 0.0, 0.0)
    ext.outline_lighting_mix_factor = 1.0
    print("MTOON", mat.name)

# ---- VRM 1.0 setup (same as export_vrm_mtoon.py) ----
arm.data.vrm_addon_extension.spec_version = "1.0"
meta = arm.data.vrm_addon_extension.vrm1.meta
meta.vrm_name = "Tripo Test VTuber 01 (Segmented MToon, arm-fix)"
meta.version = "1.0.1"
meta.authors.add().value = "Muse test"
meta.copyright_information = "Original test character generated by Muse, Tripo pipeline test only"
meta.avatar_permission = "onlyAuthor"
meta.allow_excessively_violent_usage = False
meta.allow_excessively_sexual_usage = False
meta.commercial_usage = "personalNonProfit"
meta.allow_political_or_religious_usage = False
meta.allow_antisocial_or_hate_usage = False
meta.credit_notation = "required"
meta.allow_redistribution = False
meta.modification = "prohibited"

M = "mixamorig:"
mapping = {
    "hips": M+"Hips", "spine": M+"Spine", "chest": M+"Spine1",
    "upper_chest": M+"Spine2", "neck": M+"Neck", "head": M+"Head",
    "left_shoulder": M+"LeftShoulder", "left_upper_arm": M+"LeftArm",
    "left_lower_arm": M+"LeftForeArm", "left_hand": M+"LeftHand",
    "right_shoulder": M+"RightShoulder", "right_upper_arm": M+"RightArm",
    "right_lower_arm": M+"RightForeArm", "right_hand": M+"RightHand",
    "left_upper_leg": M+"LeftUpLeg", "left_lower_leg": M+"LeftLeg",
    "left_foot": M+"LeftFoot", "left_toes": M+"LeftToeBase",
    "right_upper_leg": M+"RightUpLeg", "right_lower_leg": M+"RightLeg",
    "right_foot": M+"RightFoot", "right_toes": M+"RightToeBase",
}
hb = arm.data.vrm_addon_extension.vrm1.humanoid.human_bones
for vrm_name, blender_bone in mapping.items():
    try:
        getattr(hb, vrm_name).node.bone_name = blender_bone
    except Exception as e:
        print("HBONE_FAIL", vrm_name, e)
finger_map = {
    "left_thumb_proximal": M+"LeftHandThumb2", "left_thumb_intermediate": M+"LeftHandThumb3",
    "left_thumb_distal": M+"LeftHandThumb4",
    "left_index_proximal": M+"LeftHandIndex1", "left_index_intermediate": M+"LeftHandIndex2",
    "left_index_distal": M+"LeftHandIndex3",
    "left_middle_proximal": M+"LeftHandMiddle1", "left_middle_intermediate": M+"LeftHandMiddle2",
    "left_middle_distal": M+"LeftHandMiddle3",
    "left_ring_proximal": M+"LeftHandRing1", "left_ring_intermediate": M+"LeftHandRing2",
    "left_ring_distal": M+"LeftHandRing3",
    "left_little_proximal": M+"LeftHandPinky1", "left_little_intermediate": M+"LeftHandPinky2",
    "left_little_distal": M+"LeftHandPinky3",
    "right_thumb_proximal": M+"RightHandThumb2", "right_thumb_intermediate": M+"RightHandThumb3",
    "right_thumb_distal": M+"RightHandThumb4",
    "right_index_proximal": M+"RightHandIndex1", "right_index_intermediate": M+"RightHandIndex2",
    "right_index_distal": M+"RightHandIndex3",
    "right_middle_proximal": M+"RightHandMiddle1", "right_middle_intermediate": M+"RightHandMiddle2",
    "right_middle_distal": M+"RightHandMiddle3",
    "right_ring_proximal": M+"RightHandRing1", "right_ring_intermediate": M+"RightHandRing2",
    "right_ring_distal": M+"RightHandRing3",
    "right_little_proximal": M+"RightHandPinky1", "right_little_intermediate": M+"RightHandPinky2",
    "right_little_distal": M+"RightHandPinky3",
}
for vrm_name, blender_bone in finger_map.items():
    try:
        getattr(hb, vrm_name).node.bone_name = blender_bone
    except Exception:
        pass
try:
    hb.left_thumb_metacarpal.node.bone_name = M+"LeftHandThumb1"
    hb.right_thumb_metacarpal.node.bone_name = M+"RightHandThumb1"
except Exception as e:
    print("THUMB_META_FAIL", e)

look_at = arm.data.vrm_addon_extension.vrm1.look_at
look_at.type = 'bone'

for _o in list(bpy.data.objects):
    if _o.name == "Icosphere":
        bpy.data.objects.remove(_o, do_unlink=True)

# ---- bind VRM expressions to the shape keys ----
ext1 = arm.data.vrm_addon_extension.vrm1
mesh_obj_name = mesh_obj.name
def bind_expression(preset_name, key_name):
    expr = getattr(ext1.expressions.preset, preset_name)
    b = expr.morph_target_binds.add()
    b.node.mesh_object_name = mesh_obj_name
    b.index = key_name
    b.weight = 1.0
    print("BIND", preset_name, "->", key_name, "on", mesh_obj_name)
bind_expression("blink", "blink")
bind_expression("aa", "aa")
bind_expression("ih", "ih")
bind_expression("ou", "ou")
bind_expression("ee", "ee")
bind_expression("oh", "oh")

print("SHAPE_KEYS:", [k.name for k in mesh_obj.data.shape_keys.key_blocks])

# ---- ARM FIX: rotate whole skeleton -90 deg about Blender Z (== glTF -90 deg
# about Y) so the model faces glTF +Z (VRM standard) before the exporter does
# its T-pose normalisation. Uses raw-data transforms (Armature/Mesh.transform);
# verified by probe that they rotate bones, mesh verts and shape keys exactly.
# Record pre-rotation samples to verify the rotation landed.
import math as _math2
from mathutils import Matrix as _Matrix
_R = _Matrix.Rotation(_math2.radians(-90.0), 4, 'Z')
_Rnp = np.array(_R)[:3, :3]
_pre_head = np.array(arm.data.bones["mixamorig:LeftArm"].head_local, dtype=np.float64)
_pre_basis = np.array([tuple(v.co) for v in mesh_obj.data.shape_keys.key_blocks["Basis"].data], dtype=np.float64)
_pre_blink = np.array([tuple(v.co) for v in mesh_obj.data.shape_keys.key_blocks["blink"].data], dtype=np.float64)
arm.data.transform(_R)
# NOTE: Mesh.transform() rotates mesh.data.vertices but NOT shape-key blocks
# (verified by probe). Rotate vertices AND every key block manually with numpy.
for _o in list(bpy.data.objects):
    if _o.type != 'MESH':
        continue
    _m = _o.data
    for _v in _m.vertices:
        _v.co = _R @ _v.co
    if _m.shape_keys:
        for _kb in _m.shape_keys.key_blocks:
            for _kv in _kb.data:
                _kv.co = _R @ _kv.co
bpy.context.view_layer.update()
_post_head = np.array(arm.data.bones["mixamorig:LeftArm"].head_local, dtype=np.float64)
_post_basis = np.array([tuple(v.co) for v in mesh_obj.data.shape_keys.key_blocks["Basis"].data], dtype=np.float64)
_post_blink = np.array([tuple(v.co) for v in mesh_obj.data.shape_keys.key_blocks["blink"].data], dtype=np.float64)
print(f"ARMFIX LeftArm head: {np.round(_pre_head, 4)} -> {np.round(_post_head, 4)} "
      f"(exp {np.round(_Rnp @ _pre_head, 4)})")
print(f"ARMFIX Basis max |after - R@before|: {np.abs(_post_basis - (_Rnp @ _pre_basis.T).T).max():.6f}")
print(f"ARMFIX blink max |after - R@before|: {np.abs(_post_blink - (_Rnp @ _pre_blink.T).T).max():.6f}")
assert np.abs(_post_head - (_Rnp @ _pre_head)).max() < 1e-5, "arm rotation failed"
assert np.abs(_post_basis - (_Rnp @ _pre_basis.T).T).max() < 1e-5, "mesh rotation failed"
assert np.abs(_post_blink - (_Rnp @ _pre_blink.T).T).max() < 1e-5, "shape-key rotation failed"
print("ARMFIX rotation verified")

bpy.ops.wm.save_as_mainfile(filepath=out_blend)
try:
    result = bpy.ops.export_scene.vrm(filepath=out_vrm)
    print("EXPORT_RESULT:", result)
except Exception as e:
    print("EXPORT_FAIL", e)
    traceback.print_exc()

# ---- checkpoint: morph gate on the exported VRM ----
# Skirt recheck is skipped here (no fixed-GLB ref in this script); run the
# full gate with:
#   python3 tools/checkpoints.py validate morph <out.vrm> --ref <fixed.glb>
# Import is guarded (missing checkpoints.py only warns); the validation
# itself is NOT swallowed -- a crashing gate must fail loudly, and a
# failing gate stops the pipeline via SystemExit from emit_or_exit.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from checkpoints import validate_file, emit_or_exit
    _HAVE_CKPT = True
except Exception as _ckpt_err:
    _HAVE_CKPT = False
    print("CHECKPOINT morph skipped (checkpoints.py unavailable):", _ckpt_err)
if _HAVE_CKPT:
    _ok, _m, _c = validate_file("morph", out_vrm)
    emit_or_exit("morph", SEG, _m, _c, source=out_vrm)
