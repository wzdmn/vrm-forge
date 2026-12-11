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

Single-mesh mode is TWO-STAGE (fixed 2026-12-12 after the first live
pipeline test starved the body): face protection was designed for the
assembled character's separate head mesh, where the body mesh has its
own face budget. Applied to a single full-body mesh at ratio ~0.013 it
kept 88% of the surviving vertices near the face and collapsed the
body into fragments (mouth ended with 0 tris at split). So a single
mesh is first decimated uniformly to ~4.5x the target (face verts then
hold only their natural ~4% share), and only then decimated with face
protection to the target. The protected stage's ratio is bounded
below (~0.22), so protection can favour the face but cannot starve
the body. The protection centre is also shifted down 0.035*height:
the front-cap centroid sits on the forehead, and unshifted the mouth
falls outside the protection radius.
Multi-mesh (assembled head/body) mode is unchanged: head gets ~56% of
the face budget with protection, body the rest.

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


def world_verts(o):
    mw = o.matrix_world
    return [mw @ v.co for v in o.data.vertices]


def face_center(verts):
    """Centroid of the front-most cap (max X) in the upper region.

    Blender coords after glTF import: forward = +X, up = +Z.
    Returns (center, cap_vert_count)."""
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
    return fc, len(cap)


def add_face_protection(o, verts, fc, r_in, r_out):
    """Vertex group: weight 1 within r_in of fc, cosine falloff to 0 at r_out.

    NOTE (measured 2026-12-11): Blender Decimate treats vertex-group weight
    1 as FULLY decimated and 0 as preserved, so the modifier must run with
    invert_vertex_group=True for weight 1 to mean "protect"."""
    vg = o.vertex_groups.new(name="face_protect")
    nonzero = 0
    for i, v in enumerate(verts):
        d = (v - fc).length
        if d <= r_in:
            w = 1.0
        elif d >= r_out:
            w = 0.0
        else:
            t = (d - r_in) / (r_out - r_in)
            w = 0.5 + 0.5 * math.cos(math.pi * t)
        if w > 0:
            vg.add([i], w, "REPLACE")
            nonzero += 1
    return vg, nonzero


def apply_decimate(o, ratio, vg_name=None):
    mod = o.modifiers.new(name="decimate", type="DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    if vg_name:
        mod.vertex_group = vg_name
        mod.vertex_group_factor = 1.0
        mod.invert_vertex_group = True
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    o.select_set(False)


def face_region_count(verts, fc, radius=0.06):
    return sum(1 for v in verts if (v - fc).length <= radius)


total_faces = sum(len(o.data.polygons) for o in meshes)
log["target_faces"] = TARGET_FACES
log["faces_in"] = total_faces
log["decimate"] = {}

named_head = None
for o in meshes:
    if "head" in o.name.lower():
        named_head = o
        break

# Mode by dominant-mesh share, not mesh count: generated models can carry
# a tiny accessory mesh (run-01's raw GLB has a 2-face Icosphere) which
# must not flip the character into assembled mode. Assembled head/body
# shares are ~28%/72%, far from the 90% single-mesh threshold.
dominant = max(meshes, key=lambda o: len(o.data.polygons))
dominant_share = len(dominant.data.polygons) / max(total_faces, 1)

if dominant_share >= 0.90 and total_faces > TARGET_FACES:
    # ---- single-mesh two-stage (see module docstring) ----
    o = dominant
    log["mode"] = "single-two-stage"
    verts = world_verts(o)
    fc, cap_n = face_center(verts)
    log["face_center_blender"] = [round(c, 4) for c in fc]
    log["face_cap_verts"] = cap_n
    before_face = face_region_count(verts, fc)
    stages = []

    intermediate = int(TARGET_FACES * 4.5)
    if total_faces > intermediate:
        ratio_a = intermediate / total_faces
        apply_decimate(o, ratio_a)
        verts = world_verts(o)
        fc_a, _ = face_center(verts)
        stages.append({
            "stage": "A-uniform", "ratio": ratio_a,
            "polys_after": len(o.data.polygons),
            "verts_after": len(o.data.vertices),
            "face_region_verts_after": face_region_count(verts, fc_a),
        })
        print(f"stage A uniform ratio={ratio_a:.4f} -> polys={len(o.data.polygons)} "
              f"verts={len(o.data.vertices)} face_verts={stages[-1]['face_region_verts_after']}",
              flush=True)

    # Stage B: face protection at a bounded ratio. Centre shifted down
    # from the forehead cap centroid so eyes AND mouth are protected.
    verts = world_verts(o)
    fc, cap_n = face_center(verts)
    height = max(v.z for v in verts) - min(v.z for v in verts)
    fc = fc.copy()
    fc.z -= 0.035 * height
    r_in, r_out = 0.035 * height, 0.07 * height
    vg, protect_n = add_face_protection(o, verts, fc, r_in, r_out)
    log["face_protect_verts"] = protect_n
    log["protection"] = {
        "center_blender": [round(c, 4) for c in fc],
        "r_in": round(r_in, 4), "r_out": round(r_out, 4), "factor": 1.0,
        "protect_verts": protect_n,
    }
    ratio_b = min(1.0, TARGET_FACES / max(len(o.data.polygons), 1))
    apply_decimate(o, ratio_b, vg.name)
    verts = world_verts(o)
    after_face = face_region_count(verts, fc)
    stages.append({
        "stage": "B-face-protected", "ratio": ratio_b,
        "polys_after": len(o.data.polygons),
        "verts_after": len(o.data.vertices),
        "face_region_verts_after": after_face,
    })
    print(f"stage B protected ratio={ratio_b:.4f} -> polys={len(o.data.polygons)} "
          f"verts={len(o.data.vertices)} face_verts={after_face}", flush=True)
    log["stages"] = stages
    log["ratios"] = {o.name: TARGET_FACES / total_faces}
    log["decimate"][o.name] = {
        "ratio": TARGET_FACES / total_faces,
        "polys_after": len(o.data.polygons),
        "verts_after": len(o.data.vertices),
        "face_region_verts_before": before_face,
        "face_region_verts_after": after_face,
        "face_region_share_after": round(after_face / max(len(verts), 1), 4),
    }
    # Minor accessory meshes (<10% of faces): uniform ratio, no protection.
    for minor in meshes:
        if minor is o:
            continue
        ratio_m = min(1.0, TARGET_FACES / max(total_faces, 1))
        apply_decimate(minor, ratio_m)
        log["decimate"][minor.name] = {
            "ratio": ratio_m, "polys_after": len(minor.data.polygons),
            "verts_after": len(minor.data.vertices),
            "face_region_verts_before": None,
            "face_region_verts_after": None,
        }
        print(f"decimated minor {minor.name}: polys={len(minor.data.polygons)} "
              f"verts={len(minor.data.vertices)}", flush=True)
else:
    # ---- multi-mesh assembled (validated) / already-small pass-through ----
    log["mode"] = "multi-mesh" if len(meshes) > 1 else "pass-through"
    head = named_head
    if head is None:
        head = meshes[0] if len(meshes) == 1 else min(
            meshes, key=lambda o: len(o.data.vertices))
    verts = world_verts(head)
    fc, cap_n = face_center(verts)
    log["face_center_blender"] = [round(c, 4) for c in fc]
    log["face_cap_verts"] = cap_n
    print("face center:", log["face_center_blender"], "cap verts:", cap_n, flush=True)
    vg, protect_n = add_face_protection(head, verts, fc, 0.035, 0.07)
    log["face_protect_verts"] = protect_n
    print("face protect verts:", protect_n, flush=True)

    ratios = {}
    if total_faces <= TARGET_FACES:
        ratios = {o.name: 1.0 for o in meshes}
    elif len(meshes) > 1 and named_head is not None:
        for o in meshes:
            share = 0.56 if o is head else 0.44 / max(len(meshes) - 1, 1)
            ratios[o.name] = min(1.0, TARGET_FACES * share / max(len(o.data.polygons), 1))
    else:
        for o in meshes:
            ratios[o.name] = min(1.0, TARGET_FACES / max(total_faces, 1))
    log["ratios"] = ratios

    for o in meshes:
        ratio = ratios[o.name]
        before_face = face_region_count(verts, fc) if o is head else None
        apply_decimate(o, ratio, vg.name if o is head else None)
        after_polys = len(o.data.polygons)
        after_verts = len(o.data.vertices)
        after_face = None
        if o is head:
            after_face = face_region_count(world_verts(o), fc)
        log["decimate"][o.name] = {
            "ratio": ratio, "polys_after": after_polys, "verts_after": after_verts,
            "face_region_verts_before": before_face,
            "face_region_verts_after": after_face,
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
