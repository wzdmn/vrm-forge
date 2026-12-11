#!/usr/bin/env python3
"""Local decimation with Blender (headless), single- or multi-mesh.

Why local: the VM's uplink to openapi.tripo3d.com is ~38 KB/s and the
server drops connections after ~4-9 min, so the 107 MB assembled GLB
(102.7 MB of it geometry) cannot be uploaded for Tripo decimate. Textures
are only 5 MB, so shrinking them would not help.
Local decimate costs 0 credits; Tripo rig afterwards is 25 credits.

Method: Blender Decimate modifier (collapse), per-mesh ratio, with a
vertex-group-protected face region (weight 1 = preserved, 0 = free to
decimate) so the eyes/mouth keep enough vertices for morphs. UVs and
materials are preserved by the collapse decimator.
Target: ~19-20k faces total (checkpoint gate 15k-25k).

Usage: blender -b --python decimate_local.py -- <in.glb> <out.glb> <log.json> [target_faces]
"""
import bpy
import json
import math
import os
import sys
import time
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
IN_GLB, OUT_GLB, LOG_JSON = argv[0], argv[1], argv[2]
TARGET_FACES = int(argv[3]) if len(argv) > 3 else 19500

t0 = time.time()
log = {"input": IN_GLB, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=IN_GLB)

meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
log["meshes_in"] = []
for o in meshes:
    bb = [o.matrix_world @ v for v in [Vector(c) for c in o.bound_box]]
    xs = [v.x for v in bb]; ys = [v.y for v in bb]; zs = [v.z for v in bb]
    log["meshes_in"].append({
        "name": o.name, "verts": len(o.data.vertices),
        "polys": len(o.data.polygons),
        "bbox": {"x": [min(xs), max(xs)], "y": [min(ys), max(ys)], "z": [min(zs), max(zs)]},
    })
print("meshes in:", json.dumps(log["meshes_in"], ensure_ascii=False), flush=True)

# Identify the head mesh for face protection.  Assembled characters have a
# named head mesh; a normal single-mesh generation is its own head mesh.
head = None
for o in meshes:
    if "head" in o.name.lower():
        head = o
        break
if head is None:
    head = meshes[0] if len(meshes) == 1 else min(
        meshes, key=lambda o: len(o.data.vertices))

# Face center: centroid of the front-most cap (max X) in the upper region.
# Blender coords after glTF import: forward = +X, up = +Z.
mw = head.matrix_world
verts = [(mw @ v.co) for v in head.data.vertices]
max_x = max(v.x for v in verts)
z_top = max(v.z for v in verts)
cap = [v for v in verts if v.x > max_x - 0.03 and v.z > z_top - 0.22]
if not cap:
    cap = [v for v in verts if v.x > max_x - 0.03]
fc = Vector((
    sum(v.x for v in cap) / len(cap),
    sum(v.y for v in cap) / len(cap),
    sum(v.z for v in cap) / len(cap),
))
log["face_center_blender"] = [round(c, 4) for c in fc]
log["face_cap_verts"] = len(cap)
print("face center:", log["face_center_blender"], "cap verts:", len(cap), flush=True)

# Protection vertex group on the head mesh: weight 1 within r_in of the
# face center, smooth falloff to 0 at r_out.
# NOTE (measured 2026-12-11): Blender Decimate treats vertex-group weight
# 1 as FULLY decimated and 0 as preserved, so the modifier must run with
# invert_vertex_group=True for weight 1 to mean "protect".
vg = head.vertex_groups.new(name="face_protect")
r_in, r_out = 0.035, 0.07
weights = []
for i, v in enumerate(verts):
    d = (v - fc).length
    if d <= r_in:
        w = 1.0
    elif d >= r_out:
        w = 0.0
    else:
        t = (d - r_in) / (r_out - r_in)
        w = 0.5 + 0.5 * math.cos(math.pi * t)
    weights.append((i, w))
nonzero = [(i, w) for i, w in weights if w > 0]
for i, w in nonzero:
    vg.add([i], w, "REPLACE")
log["face_protect_verts"] = len(nonzero)
print("face protect verts:", len(nonzero), flush=True)

# Decimate ratios.  Assembled head/body keeps the validated allocation
# (head ~56% of the face budget for morph detail); a single mesh simply
# targets TARGET_FACES overall.  Already-small inputs pass through.
total_faces = sum(len(o.data.polygons) for o in meshes)
ratios = {}
if total_faces <= TARGET_FACES:
    ratios = {o.name: 1.0 for o in meshes}
elif len(meshes) > 1 and any("head" in o.name.lower() for o in meshes):
    for o in meshes:
        share = 0.56 if o is head else 0.44 / max(len(meshes) - 1, 1)
        ratios[o.name] = min(1.0, TARGET_FACES * share / max(len(o.data.polygons), 1))
else:
    for o in meshes:
        ratios[o.name] = min(1.0, TARGET_FACES / max(total_faces, 1))
log["target_faces"] = TARGET_FACES
log["faces_in"] = total_faces
log["ratios"] = ratios

log["decimate"] = {}
for o in meshes:
    ratio = ratios[o.name]
    mod = o.modifiers.new(name="decimate", type="DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    if o is head:
        mod.vertex_group = vg.name
        mod.vertex_group_factor = 1.0
        mod.invert_vertex_group = True
    # measure face-region verts before
    before_face = None
    if o is head:
        before_face = sum(1 for v in verts if (v - fc).length <= 0.06)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    o.select_set(False)
    after_polys = len(o.data.polygons)
    after_verts = len(o.data.vertices)
    mw2 = o.matrix_world
    after_face = None
    if o is head:
        after_face = sum(1 for v in [mw2 @ v.co for v in o.data.vertices]
                         if (v - fc).length <= 0.06)
    log["decimate"][o.name] = {
        "ratio": ratio, "polys_after": after_polys, "verts_after": after_verts,
        "face_region_verts_before": before_face, "face_region_verts_after": after_face,
    }
    print(f"decimated {o.name}: polys={after_polys} verts={after_verts} "
          f"face_verts {before_face}->{after_face}", flush=True)

os.makedirs(os.path.dirname(OUT_GLB), exist_ok=True)
bpy.ops.export_scene.gltf(filepath=OUT_GLB, export_format="GLB")
log["output"] = OUT_GLB
log["output_bytes"] = os.path.getsize(OUT_GLB)
log["elapsed_seconds"] = int(time.time() - t0)
json.dump(log, open(LOG_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("wrote:", OUT_GLB, log["output_bytes"], "bytes in", log["elapsed_seconds"], "s", flush=True)
