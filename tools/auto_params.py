#!/usr/bin/env python3
"""Derive split/morph/spring parameters from a fixed rigged GLB.

The validated split_gen.py / morph_export_gen.py / spring_bones_gen.py
scripts take per-character JSON parameters (eye/mouth centres, hair chains,
skirt-bone geometry).  Historically those numbers were measured by hand for
run-01..04 and the assembled character.  This module derives them from the
model itself so the MVP pipeline can run unattended:

* skeleton landmarks (Head/Neck/Hips world positions) set the vertical
  proportions for eyes, mouth, jaw and skirt band;
* front-facing Head-dominant triangle colours separate skin from facial
  features; a density search over non-skin feature triangles refines the
  eye/mouth centres (the proportional estimate is the fallback and the
  search window, so a fringe/hair blob cannot drag an eye centre away);
* hair colour is sampled from Head-dominant non-face vertices;
* after splitting, hair chains and skirt bones are measured from the
  split hair/skirt parts (see derive_spring_params).

This is a heuristic for the validated character family (front-facing,
single-mesh, Mixamo-rigged, skirt + long hair).  It raises ValueError with
a concrete reason when the model does not fit that family, so the pipeline
fails loudly instead of exporting a silently wrong VRM.

0 Tripo credits; pure local glTF/texture analysis.
"""
import io
import json
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from checkpoints import accessor, load_glb, node_worlds  # noqa: E402

CORE_NAMES = {
    "mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
    "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:Spine",
    "mixamorig:Spine1", "mixamorig:Spine2",
}


def _mesh_data(path):
    """Single-mesh rigged GLB -> positions/normals/colours/joints/weights."""
    gltf, buf = load_glb(path)
    if len(gltf.get("meshes", [])) != 1:
        raise ValueError(
            f"auto params need a single-mesh GLB, got "
            f"{len(gltf.get('meshes', []))} meshes (assembled head/body "
            f"characters use the *_asm scripts with measured params)")
    prim = gltf["meshes"][0]["primitives"][0]
    attrs = prim["attributes"]
    pos = accessor(gltf, buf, attrs["POSITION"])
    nrm = accessor(gltf, buf, attrs["NORMAL"])
    uv = accessor(gltf, buf, attrs["TEXCOORD_0"])
    joints = accessor(gltf, buf, attrs["JOINTS_0"]).astype(int)
    weights = accessor(gltf, buf, attrs["WEIGHTS_0"])
    tris = accessor(gltf, buf, prim["indices"]).astype(int).reshape(-1, 3)
    joint_names = [gltf["nodes"][j].get("name", "")
                   for j in gltf["skins"][0]["joints"]]
    mat = gltf["materials"][prim["material"]]
    tex = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    img = gltf["images"][gltf["textures"][tex]["source"]]
    view = gltf["bufferViews"][img["bufferView"]]
    start = view.get("byteOffset", 0)
    image = Image.open(io.BytesIO(
        buf[start:start + view["byteLength"]])).convert("RGB")
    pixels = np.asarray(image).astype(int)
    height, width = pixels.shape[:2]
    cols = pixels[np.clip((uv[:, 1] * height).astype(int), 0, height - 1),
                  np.clip((uv[:, 0] * width).astype(int), 0, width - 1)]
    worlds = node_worlds(gltf)
    joint_pos = {}
    for name in ("Hips", "Spine2", "Neck", "Head"):
        idx = gltf["skins"][0]["joints"][joint_names.index(f"mixamorig:{name}")]
        joint_pos[name] = worlds[idx][:3, 3]
    return {
        "gltf": gltf, "pos": pos, "nrm": nrm, "cols": cols,
        "joints": joints, "weights": weights, "tris": tris,
        "joint_names": joint_names, "joint_pos": joint_pos,
    }


def _dominant(data):
    joints, weights = data["joints"], data["weights"]
    dom = joints[np.arange(len(joints)), weights.argmax(axis=1)]
    names = np.array([data["joint_names"][d] for d in dom])
    tri_dom = np.array([
        data["joint_names"][np.bincount(dom[t],
                                        minlength=len(data["joint_names"])).argmax()]
        for t in data["tris"]])
    return dom, names, tri_dom


def _skin_mask(cols):
    lum = cols.mean(axis=1)
    return ((cols[:, 0] > 150) & (cols[:, 1] > 105)
            & (cols[:, 0] >= cols[:, 1] - 12)
            & (cols[:, 1] >= cols[:, 2] - 40) & (lum > 125))


def _density_centre(cpos, mask, y0, y1, z0, z1, fallback):
    """Densest 0.03x0.03 window of feature centroids inside a search box."""
    sel = mask & (cpos[:, 1] >= y0) & (cpos[:, 1] <= y1) \
        & (cpos[:, 2] >= z0) & (cpos[:, 2] <= z1)
    pts = cpos[sel]
    if len(pts) < 3:
        return fallback, int(len(pts)), 0
    best, best_n = None, -1
    for cy in np.arange(y0, y1 + 1e-9, 0.005):
        for cz in np.arange(z0, z1 + 1e-9, 0.005):
            n = int(((np.abs(pts[:, 1] - cy) <= 0.015)
                     & (np.abs(pts[:, 2] - cz) <= 0.015)).sum())
            if n > best_n:
                best, best_n = (float(cy), float(cz)), n
    if best is None or best_n < 3:
        return fallback, int(len(pts)), int(max(best_n, 0))
    # Refine to the centroid of the winning window, but stay near the
    # proportional fallback: feature density includes brows/fringe.
    win = pts[(np.abs(pts[:, 1] - best[0]) <= 0.015)
              & (np.abs(pts[:, 2] - best[1]) <= 0.015)]
    cy = float(np.median(win[:, 1]))
    cz = float(np.median(win[:, 2]))
    cy = 0.35 * cy + 0.65 * fallback[1]
    cz = 0.50 * cz + 0.50 * fallback[2]
    cx = float(np.median(win[:, 0]))
    return [round(cx, 4), round(cy, 4), round(cz, 4)], int(len(pts)), int(best_n)


def derive_face_params(fixed_glb):
    """Return (split_params, morph_params, diagnostics) without paths.

    The caller fills in src/out/workdir/segmented_glb/out_vrm/out_blend.
    """
    data = _mesh_data(fixed_glb)
    pos, nrm, cols, tris = data["pos"], data["nrm"], data["cols"], data["tris"]
    _dom, dom_names, tri_dom = _dominant(data)
    jp = data["joint_pos"]
    head_y, neck_y, hips_y = (float(jp["Head"][1]), float(jp["Neck"][1]),
                              float(jp["Hips"][1]))
    top_y = float(pos[:, 1].max())
    head_span = max(top_y - neck_y, 0.05)
    chibi = head_span > 0.30  # run-02: head is ~half the body

    cpos = pos[tris].mean(axis=1)
    cnrm = nrm[tris].mean(axis=1)
    ccol = cols[tris].mean(axis=1)
    head_tri = tri_dom == "mixamorig:Head"
    if head_tri.sum() < 100:
        raise ValueError("too few Head-dominant triangles to locate the face")
    front_x = float(np.percentile(cpos[head_tri, 0], 70))
    skin_tri = _skin_mask(ccol)
    front = head_tri & (cnrm[:, 0] > 0.30) & (cpos[:, 0] > front_x)
    skin_front = front & skin_tri
    if skin_front.sum() < 30:
        raise ValueError("could not find a skin-coloured face region; "
                         "auto face parameters are not reliable for this model")
    skin_med = np.median(ccol[skin_front], axis=0)
    face_x_max = float(np.percentile(cpos[skin_front, 0], 98)) + 0.02
    face_x_min = float(np.percentile(cpos[skin_front, 0], 5)) - 0.01
    face_half_z = float(np.percentile(np.abs(cpos[skin_front, 2]), 92))
    face_half_z = min(max(face_half_z, 0.035), 0.11)

    sat = ccol.max(axis=1) - ccol.min(axis=1)
    lum = ccol.mean(axis=1)
    feature = front & ~skin_tri & ((sat > 28) | (lum < 158))

    # Proportional fallbacks calibrated on run-01..04 (neck->top span).
    eye_frac = 0.30 if chibi else 0.365
    eye_y = neck_y + eye_frac * head_span
    mouth_y = neck_y + 0.165 * head_span
    eye_z = 0.52 * face_half_z if not chibi else 0.36 * face_half_z
    face_cx = float(np.median(cpos[skin_front, 0]))
    fallback_a = [face_cx, eye_y, eye_z]
    fallback_b = [face_cx, eye_y, -eye_z]
    fallback_m = [face_cx, mouth_y, 0.0]
    y_win = 0.16 * head_span
    eye_a, n_a, d_a = _density_centre(
        cpos, feature, eye_y - y_win, eye_y + y_win,
        0.15 * face_half_z, 1.15 * face_half_z, fallback_a)
    eye_b, n_b, d_b = _density_centre(
        cpos, feature, eye_y - y_win, eye_y + y_win,
        -1.15 * face_half_z, -0.15 * face_half_z, fallback_b)
    mouth, n_m, d_m = _density_centre(
        cpos, feature, mouth_y - 0.55 * y_win, mouth_y + 0.55 * y_win,
        -0.35 * face_half_z, 0.35 * face_half_z, fallback_m)
    # Keep the pair symmetric in height; a one-sided fringe blob must not
    # tilt the blink line.
    pair_y = 0.5 * (eye_a[1] + eye_b[1])
    eye_a[1] = eye_b[1] = round(pair_y, 4)
    # The density window's x median can land on the nose/chin; the split
    # distance test only needs a centre on the face surface.
    mouth[0] = round(face_cx, 4)

    scale = min(max(head_span / 0.19, 0.70), 1.15)
    eye_radii = [round(0.016 * scale, 4), round(0.024 * scale, 4)]
    mouth_radii = [round(0.013 * scale, 4), round(0.019 * scale, 4)]

    # Hair colour: back/side Head vertices.  (All non-skin Head verts are
    # dominated by black outlines/eyes and give a near-black median.)
    head_verts = dom_names == "mixamorig:Head"
    hair_verts = head_verts & (nrm[:, 0] < 0.2) & (pos[:, 1] > neck_y)
    if hair_verts.sum() < 50:
        raise ValueError("could not sample a hair colour from Head vertices")
    hair_med = np.median(cols[hair_verts], axis=0)
    tol = np.array([65, 60, 65])
    hair_box = []
    for c in range(3):
        hair_box += [int(max(0, hair_med[c] - tol[c])),
                     int(min(255, hair_med[c] + tol[c]))]

    split = {
        "eyeA": eye_a, "eyeB": eye_b, "mouth": mouth,
        "eye_radii": eye_radii, "mouth_radii": mouth_radii,
        "eye_dist": round(0.045 * scale, 4),
        "mouth_dist": round(0.040 * scale, 4),
        "face_x_max": round(face_x_max, 4),
        "hair_color_box": hair_box,
        "face": {
            "x_min": round(face_x_min, 4), "x_max": round(face_x_max, 4),
            "r_min": int(max(0, skin_med[0] - 55)),
            "g_min": int(max(0, skin_med[1] - 55)),
            "rb_max": int(min(130, abs(skin_med[0] - skin_med[2]) + 65)),
            "lum_min": int(max(80, skin_med.mean() - 65)),
        },
        "skirt": {
            "y0": round(max(0.22, hips_y - 0.24), 4),
            "y1": round(hips_y + 0.08, 4),
            "core": 0.10, "radius": 0.07,
            "axis_x": round(float(jp["Hips"][0]), 4),
            "exclude_color_box": [
                int(max(0, skin_med[0] - 45)), int(min(255, skin_med[0] + 45)),
                int(max(0, skin_med[1] - 45)), int(min(255, skin_med[1] + 45)),
                int(max(0, skin_med[2] - 45)), int(min(255, skin_med[2] + 45))],
        },
    }
    morph = {
        "eyeA": eye_a, "eyeB": eye_b, "mouth": mouth,
        "eye_radii": eye_radii, "mouth_radii": mouth_radii,
        "jaw": {"cy": round(mouth[1] - 0.014 * scale, 4),
                "cz": round(mouth[2], 4),
                "ry": round(0.024 * scale, 4), "rz": round(0.034 * scale, 4),
                "x_min": round(face_x_min, 4), "mouth_y": mouth[1]},
        "mouth_scale": 1.0,
    }
    diagnostics = {
        "head_y": round(head_y, 4), "neck_y": round(neck_y, 4),
        "hips_y": round(hips_y, 4), "top_y": round(top_y, 4),
        "head_span": round(head_span, 4), "chibi": bool(chibi),
        "skin_median": [int(v) for v in skin_med],
        "hair_median": [int(v) for v in hair_med],
        "face_half_z": round(face_half_z, 4),
        "feature_candidates": {"eyeA": n_a, "eyeB": n_b, "mouth": n_m},
        "feature_density": {"eyeA": d_a, "eyeB": d_b, "mouth": d_m},
    }
    return split, morph, diagnostics


def derive_spring_params(fixed_glb, workdir):
    """Measure hair chains + skirt bones from split part index files.

    Requires split_gen.py output in workdir (pos.npy, part_hair_orig_idx.npy,
    part_skirt_orig_idx.npy).  Returns spring params without paths; raises
    ValueError when there is no long side hair or no skirt part, because the
    export gate expects 2 hair springs + 6 skirt springs.
    """
    data = _mesh_data(fixed_glb)
    pos = np.load(os.path.join(workdir, "pos.npy"))
    hair_idx = np.load(os.path.join(workdir, "part_hair_orig_idx.npy"))
    skirt_idx = np.load(os.path.join(workdir, "part_skirt_orig_idx.npy"))
    jp = data["joint_pos"]
    head_y, hips = float(jp["Head"][1]), jp["Hips"]

    # Long side hair is selected from the whole fixed GLB by hair colour +
    # position, NOT from the split hair part: twin-tails are mostly
    # arm/shoulder-weighted, so split_gen puts them in the body part
    # (same weight pollution as the skirt).  Colour is sampled from
    # back/side Head vertices, as in derive_face_params.
    _dom, dom_names, _tri_dom = _dominant(data)
    cols, nrm = data["cols"], data["nrm"]
    neck_y = float(jp["Neck"][1])
    hair_sample = (dom_names == "mixamorig:Head") & (nrm[:, 0] < 0.2) \
        & (pos[:, 1] > neck_y)
    if hair_sample.sum() < 50:
        raise ValueError("could not sample a hair colour for spring bones")
    hair_med = np.median(cols[hair_sample], axis=0)
    colour_dist = np.linalg.norm(cols - hair_med, axis=1)
    y_min = float(hips[1]) - 0.04
    y_max = head_y + 0.05
    side_mask = (colour_dist < 85) & (np.abs(pos[:, 2]) > 0.045) \
        & (pos[:, 1] < y_max) & (pos[:, 1] > y_min)
    side = pos[side_mask]
    chains = {}
    for name, sign in (("HairL", 1), ("HairR", -1)):
        pts = side[side[:, 2] * sign > 0] if len(side) else side
        if len(pts) < 80:
            raise ValueError(
                f"only {len(pts)} long side-hair verts on {name}; "
                "auto spring bones need twin-tail/long side hair")
        if float(np.percentile(pts[:, 1], 5)) > head_y - 0.08:
            raise ValueError(f"{name} hair does not hang below the head; "
                             "auto spring bones are not reliable here")
        chain = []
        for q in (92, 68, 42, 14):
            y = float(np.percentile(pts[:, 1], q))
            band = pts[np.abs(pts[:, 1] - y) <= 0.035]
            if len(band) < 5:
                band = pts[np.argsort(np.abs(pts[:, 1] - y))[:20]]
            chain.append([round(float(v), 4) for v in np.median(band, axis=0)])
        # Chain points must descend monotonically for a sane polyline.
        for i in range(1, len(chain)):
            if chain[i][1] >= chain[i - 1][1] - 0.015:
                chain[i][1] = round(chain[i - 1][1] - 0.03, 4)
        chains[name] = chain

    skirt = pos[skirt_idx] if len(skirt_idx) else np.zeros((0, 3))
    if len(skirt) < 80:
        raise ValueError(f"only {len(skirt)} skirt verts; auto spring bones "
                         "need a skirt/coat part")
    axis_x, axis_z = float(hips[0]), float(hips[2])
    rel_x, rel_z = skirt[:, 0] - axis_x, skirt[:, 2] - axis_z
    radius = np.sqrt(rel_x ** 2 + rel_z ** 2)
    angle = (np.degrees(np.arctan2(rel_z, rel_x)) + 360) % 360
    tail_r = {}
    for deg in (0, 45, 90, 135, 180, 225, 270, 315):
        diff = np.minimum(np.abs(angle - deg), 360 - np.abs(angle - deg))
        band = radius[diff <= 22.5]
        tail_r[str(deg)] = round(
            float(np.percentile(band, 88)) if len(band) >= 10
            else float(np.percentile(radius, 88)), 4)
    head_r = float(np.clip(0.72 * np.median(list(tail_r.values())), 0.05, 0.09))
    return {
        "skirt_transfer": 0.6,
        "hair_chains": chains,
        "hair_selector": {
            "fixed_glb": os.path.abspath(fixed_glb),
            "color_box": [int(max(0, hair_med[0] - 70)),
                          int(min(255, hair_med[0] + 70)),
                          int(max(0, hair_med[1] - 65)),
                          int(min(255, hair_med[1] + 65)),
                          int(max(0, hair_med[2] - 70)),
                          int(min(255, hair_med[2] + 70))],
            "dom_bones": ["mixamorig:Head", "mixamorig:Neck",
                          "mixamorig:Spine", "mixamorig:Spine1",
                          "mixamorig:Spine2", "mixamorig:LeftShoulder",
                          "mixamorig:RightShoulder", "mixamorig:LeftArm",
                          "mixamorig:RightArm", "mixamorig:LeftForeArm",
                          "mixamorig:RightForeArm"],
            "gx_min": -0.25, "z_abs_min": 0.045,
            "y_max": round(y_max, 4), "y_min": round(y_min, 4),
            "assign_tol": 0.06,
        },
        "skirt_bones": {
            "axis": [round(axis_x, 4), round(axis_z, 4)],
            "head_y": round(float(hips[1]) + 0.04, 4),
            "head_r": round(head_r, 4),
            "tail_y": round(float(np.percentile(skirt[:, 1], 8)), 4),
            "tail_r_by_angle": tail_r,
        },
        "_diagnostics": {
            "hair_side_verts": int(len(side)),
            "skirt_verts": int(len(skirt)),
        },
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: auto_params.py <fixed-rigged.glb>")
        raise SystemExit(2)
    split, morph, diag = derive_face_params(sys.argv[1])
    print(json.dumps({"split": split, "morph": morph, "diagnostics": diag},
                     ensure_ascii=False, indent=2))
