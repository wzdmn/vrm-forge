"""Export run-01 (fixed rigged GLB) to VRM with MToon material + LookAt bone.

Based on test-images/run-01/decimated-rig/export_vrm2.py (verified 2026-12-09).
Differences: converts the PBR material to MToon 1.0, sets shade/outline params,
sets VRM lookAt type to bone. Input is the skirt-fixed GLB, so the exported
VRM should keep the fix3 weights. Nothing here overwrites the live default
VRM; output goes to the work dir only.

Usage:
  blender -b --python export_vrm_mtoon.py -- <in.glb> <out.vrm> <out.blend>
"""
import bpy, sys, json, traceback

import os
argv = sys.argv[sys.argv.index("--") + 1:]
glb_path, out_vrm, out_blend = argv[0], argv[1], argv[2]
# Variant knobs (env): MTOON_SHADE (default 0.8), MTOON_SHIFT (default -0.2),
# MTOON_OUTLINE (default 0.01), MTOON_TOONY (default 0.9)
SHADE = float(os.environ.get("MTOON_SHADE", "0.8"))
SHIFT = float(os.environ.get("MTOON_SHIFT", "-0.2"))
OUTLINE = float(os.environ.get("MTOON_OUTLINE", "0.01"))
TOONY = float(os.environ.get("MTOON_TOONY", "0.9"))

bpy.ops.wm.read_factory_settings(use_empty=True)
try:
    bpy.ops.preferences.addon_enable(module="VRM_Addon_for_Blender-release")
except Exception as e:
    print("ADDON_ENABLE_FAIL", e)

bpy.ops.import_scene.gltf(filepath=glb_path)
report = {"objects": [], "materials_before": [], "materials_after": {}}
arm = None
mesh_obj = None
for obj in bpy.data.objects:
    report["objects"].append({"name": obj.name, "type": obj.type})
    if obj.type == 'ARMATURE':
        arm = obj
    if obj.type == 'MESH':
        mesh_obj = obj
if arm is None:
    raise RuntimeError("No armature found after GLB import")

# ---- material report before conversion ----
for mat in bpy.data.materials:
    info = {"name": mat.name, "use_nodes": mat.use_nodes}
    if mat.use_nodes and mat.node_tree:
        for node in mat.node_tree.nodes:
            if node.type == 'BSDF_PRINCIPLED':
                info["principled"] = True
                for inp_name in ("Base Color", "Alpha", "Metallic", "Roughness"):
                    inp = node.inputs.get(inp_name)
                    if inp and inp.links:
                        link_node = inp.links[0].from_node
                        info[inp_name] = {
                            "node": link_node.type,
                            "image": getattr(getattr(link_node, 'image', None), 'name', None),
                        }
            if node.type == 'TEX_IMAGE':
                info.setdefault("images", []).append(node.image.name if node.image else None)
    report["materials_before"].append(info)

# ---- convert to MToon ----
for mat in list(bpy.data.materials):
    if not mat.use_nodes:
        continue
    has_principled = any(
        n.type == 'BSDF_PRINCIPLED' for n in (mat.node_tree.nodes if mat.node_tree else [])
    )
    if not has_principled:
        continue
    # Do NOT call the convert operator: it converts the nodes but does not
    # set mtoon1.enabled, and the exporter only writes VRMC_materials_mtoon
    # when enabled is True. Setting the property runs the same conversion
    # (via its setter) and flips the flag.
    mat.vrm_addon_extension.mtoon1.enabled = True
    print("CONVERT", mat.name,
          "enabled=", mat.vrm_addon_extension.mtoon1.enabled)
    ext = mat.vrm_addon_extension.mtoon1.extensions.vrmc_materials_mtoon
    base_tex = mat.vrm_addon_extension.mtoon1.pbr_metallic_roughness.base_color_texture.index.source
    # Shade = base color texture darkened by shade color factor. Without a
    # shade multiply texture, three-vrm shades toward the flat shade color
    # (white by default), which would wash shadows out to white.
    if base_tex is not None:
        ext.shade_multiply_texture.index.source = base_tex
    ext.shade_color_factor = (SHADE, SHADE, SHADE)
    ext.shading_toony_factor = TOONY
    ext.shading_shift_factor = SHIFT
    ext.outline_width_mode = 'worldCoordinates'
    ext.outline_width_factor = OUTLINE
    ext.outline_color_factor = (0.0, 0.0, 0.0)
    ext.outline_lighting_mix_factor = 1.0
    report["materials_after"][mat.name] = {
        "shade_color_factor": list(ext.shade_color_factor),
        "shading_toony_factor": ext.shading_toony_factor,
        "shading_shift_factor": ext.shading_shift_factor,
        "outline_width_mode": ext.outline_width_mode,
        "outline_width_factor": ext.outline_width_factor,
        "outline_color_factor": list(ext.outline_color_factor),
        "outline_lighting_mix_factor": ext.outline_lighting_mix_factor,
        "shade_multiply_texture": (
            ext.shade_multiply_texture.index.source.name
            if ext.shade_multiply_texture.index.source else None
        ),
        "base_color_texture": base_tex.name if base_tex else None,
        "normal_texture": (
            mat.vrm_addon_extension.mtoon1.normal_texture.index.source.name
            if mat.vrm_addon_extension.mtoon1.normal_texture.index.source else None
        ),
    }

# ---- VRM 1.0 setup (same as export_vrm2.py) ----
arm.data.vrm_addon_extension.spec_version = "1.0"
meta = arm.data.vrm_addon_extension.vrm1.meta
meta.vrm_name = "Tripo Test VTuber 01 (MToon)"
meta.version = "1.0.0"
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
report["human_bones_assigned"] = {}
report["human_bones_missing"] = []
for vrm_name, blender_bone in mapping.items():
    try:
        getattr(hb, vrm_name).node.bone_name = blender_bone
        report["human_bones_assigned"][vrm_name] = blender_bone
    except Exception as e:
        report["human_bones_missing"].append({"vrm": vrm_name, "error": str(e)})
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
    report["thumb_metacarpal_error"] = str(e)

# LookAt: bone type drives the Head bone at runtime (three-vrm VRMLookAt).
# This is a real VRM 1.0 feature, not a previewer hack.
look_at = arm.data.vrm_addon_extension.vrm1.look_at
look_at.type = 'bone'
report["look_at_type"] = look_at.type

for _o in list(bpy.data.objects):
    if _o.name == "Icosphere":
        bpy.data.objects.remove(_o, do_unlink=True)
        report["icosphere_removed"] = True

report["morph_targets"] = []
if mesh_obj and mesh_obj.data.shape_keys:
    report["morph_targets"] = [k.name for k in mesh_obj.data.shape_keys.key_blocks]
report["mesh_name"] = mesh_obj.name if mesh_obj else None

bpy.ops.wm.save_as_mainfile(filepath=out_blend)
print("PRE_EXPORT_JSON:" + json.dumps(report))
try:
    result = bpy.ops.export_scene.vrm(filepath=out_vrm)
    print("EXPORT_RESULT:", result)
    report["export_result"] = str(result)
except Exception as e:
    print("EXPORT_FAIL", e)
    traceback.print_exc()
    report["export_error"] = str(e)
print("VRM_EXPORT_JSON:" + json.dumps(report))
