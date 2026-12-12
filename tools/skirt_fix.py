#!/usr/bin/env python3
"""Fix skirt/hair vertices contaminated by arm/hand skin weights (fix3).

Tripo's auto-skinner can assign arm/hand weights to skirt and long-hair
vertices that hang near the A-pose arms.  When a VRM exporter normalises
the character to a T-pose, those vertices are dragged sideways and the
skirt/hair flares into wing sheets.

Core rule (validated on run-01; see docs/VRM-SKIRT-FIX.md):
  candidate = hip band (0.36 < Y < 0.62)
              AND arm/hand weight > 0.02
              AND core weight (Hips/legs/Spine) >= 0.10
  action    = move the arm/hand weight onto the vertex's remaining non-arm
              weights in proportion; if none remain, assign it to Hips.

Panel rule (generalised 2026-12-12 from skirt_fix_asm.py after the mint
twin-tail live test): some characters have whole skirt/hair panels with
arm/hand weight > 0.5 and core weight < 0.10, which the core rule skips
by design (mint twin-tail: 1,862 such verts; T-pose wing sheets while
every checkpoint passed).  Panel candidates are hip-band, arm-dominant,
core-poor verts whose dominant joint is ForeArm/Hand/finger.  A seed is
a candidate that looks like hair (auto_params-style hair colour box
sampled from Head-dominant verts), looks like skirt (colour prototypes
sampled from core-rule / Hips-dominant band verts), sits far from the
arm bones (> 0.04 m), or is dark / non-skin-white and off the arm
(> 0.025 m).  Seeds propagate along triangle adjacency through other
panel candidates.  Genuine hand/sleeve verts are protected: skin or
white colour and ForeArm/Hand-dominant -- they are never panel-fixed,
skin/white verts never seed the panel rule, and when the panel
rule is active they are also exempt from the core rule (their blended
core weight is the skinner's, and stripping their arm weight bends the
forearm).  The panel rule only activates when > 50 seeds are found, so
healthy characters (run-01: 33 seeds) keep the exact legacy behaviour.

Once active, the panel rule also extends to hair-coloured arm-dominant
verts outside the hip band (Y 0.18-0.90): long twin-tail sections below
and above the band can be wholly Hand-weighted (mint twin-tail: 852
verts, the detached mint fragment in T-pose) while the band-only rule
leaves them to be dragged with the hand.  Healthy characters never
activate, so their hair weights are untouched.

Panel action: hair-panel arm weight moves to Head (so split/spring
hair selection still finds it); skirt-panel arm weight moves to
Hips + same-side UpLeg.  Seam cut: the mesh is fused where arm/hand
touches skirt/hair, so triangles joining a fixed vert to a vert still
carrying > 0.10 arm weight are deleted (mint twin-tail: 449,
assembled: 79);
keeping them stretches them into the wing sheet itself.

Positions, normals and UVs are untouched; only JOINTS_0/WEIGHTS_0 of
fixed verts and (when the panel rule fires) the index list change.

Usage:
    python3 tools/skirt_fix.py <rigged.glb> <fixed.glb> [--workdir DIR]
                               [--band-min Y] [--band-max Y]
                               [--core-min W] [--arm-min W]
                               [--no-checkpoint]

0 Tripo credits.  The input file is never modified.  By default the fix3
checkpoint gate is run against the input and written to
<workdir>/check-fix3.json (workdir defaults to the output directory); a
failing gate exits non-zero so callers stop the pipeline.
"""
import argparse
import collections
import io
import json
import os
import struct
import sys

import numpy as np
from PIL import Image

CORE_NAMES = {
    "mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
    "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:Spine",
    "mixamorig:Spine1", "mixamorig:Spine2",
}
ARM_TOKENS = ("Arm", "ForeArm", "Hand", "Thumb", "Index", "Middle",
              "Pinky", "Ring", "Shoulder")
PANEL_SEED_MIN = 50
_COMPONENTS = {
    5120: (np.int8, 1, True), 5121: (np.uint8, 1, True),
    5122: (np.int16, 2, True), 5123: (np.uint16, 2, True),
    5125: (np.uint32, 4, False), 5126: (np.float32, 4, False),
}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError(f"not a GLB file: {path}")
    json_len, json_type = struct.unpack_from("<II", data, 12)
    if json_type != 0x4E4F534A:  # JSON
        raise ValueError(f"first GLB chunk is not JSON: {path}")
    gltf = json.loads(bytes(data[20:20 + json_len]))
    bin_off = 20 + json_len
    if bin_off + 8 > len(data):
        raise ValueError(f"GLB has no binary chunk: {path}")
    bin_len, bin_type = struct.unpack_from("<II", data, bin_off)
    if bin_type != 0x004E4942:  # BIN\0
        raise ValueError(f"second GLB chunk is not BIN: {path}")
    return gltf, data, bin_off + 8, bin_len


def _accessor_layout(gltf, accessor_idx):
    acc = gltf["accessors"][accessor_idx]
    view = gltf["bufferViews"][acc["bufferView"]]
    dtype, size, normalizable = _COMPONENTS[acc["componentType"]]
    ncomp = _NCOMP[acc["type"]]
    stride = view.get("byteStride", size * ncomp)
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return acc, dtype, size, normalizable, ncomp, stride, start


def read_accessor(gltf, binary, accessor_idx):
    acc, dtype, size, normalizable, ncomp, stride, start = _accessor_layout(
        gltf, accessor_idx)
    count = acc["count"]
    if stride == size * ncomp:
        raw = np.frombuffer(binary, dtype=dtype, count=count * ncomp,
                            offset=start).reshape(count, ncomp)
    else:
        raw = np.lib.stride_tricks.as_strided(
            np.frombuffer(binary, dtype=np.uint8, offset=start),
            shape=(count, ncomp), strides=(stride, size)).view(dtype)
    values = raw.astype(np.float64)
    if acc.get("normalized") and normalizable:
        info = np.iinfo(dtype)
        if np.issubdtype(dtype, np.signedinteger):
            values = np.maximum(values / info.max, -1.0)
        else:
            values = values / info.max
    return values


def write_accessor(gltf, data, bin_off, accessor_idx, values):
    acc, dtype, size, normalizable, ncomp, stride, start = _accessor_layout(
        gltf, accessor_idx)
    if values.shape != (acc["count"], ncomp):
        raise ValueError("accessor shape mismatch while writing skirt fix")
    out = values.astype(np.float64)
    if acc.get("normalized") and normalizable:
        info = np.iinfo(dtype)
        if np.issubdtype(dtype, np.signedinteger):
            out = np.rint(np.clip(out, -1.0, 1.0) * info.max)
        else:
            out = np.rint(np.clip(out, 0.0, 1.0) * info.max)
    packed = out.astype(dtype)
    if stride == size * ncomp:
        blob = packed.tobytes()
        data[bin_off + start:bin_off + start + len(blob)] = blob
    else:
        view = np.lib.stride_tricks.as_strided(
            np.frombuffer(data, dtype=np.uint8,
                          offset=bin_off + start,
                          count=(acc["count"] - 1) * stride + size * ncomp),
            shape=(acc["count"], ncomp), strides=(stride, size)).view(dtype)
        view[...] = packed


def _quat_to_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _joint_world_positions(gltf, joint_names):
    nodes = gltf.get("nodes", [])
    parent = {}
    for i, node in enumerate(nodes):
        for child in node.get("children", []):
            parent[child] = i
    world = {}

    def wmat(i):
        if i in world:
            return world[i]
        node = nodes[i]
        if "matrix" in node:
            mat = np.array(node["matrix"], dtype=float).reshape(4, 4).T
        else:
            mat = np.eye(4)
            mat[:3, :3] = _quat_to_mat(node.get("rotation", [0, 0, 0, 1]))
            mat[:3, 3] = node.get("translation", [0, 0, 0])
            mat[:3, :3] = mat[:3, :3] @ np.diag(node.get("scale", [1, 1, 1]))
        if i in parent:
            mat = wmat(parent[i]) @ mat
        world[i] = mat
        return mat

    joints = gltf["skins"][0]["joints"]
    return {name: wmat(joints[i])[:3, 3]
            for i, name in enumerate(joint_names)}


def _vertex_colors(gltf, binary, prim, uv):
    """Base-colour sample per vertex (glTF UV origin is top-left), or None."""
    try:
        mat = gltf["materials"][prim["material"]]
        tex_idx = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        img = gltf["images"][gltf["textures"][tex_idx]["source"]]
        view = gltf["bufferViews"][img["bufferView"]]
        start = view.get("byteOffset", 0)
        raw = binary[start:start + view["byteLength"]]
        pixels = np.asarray(
            Image.open(io.BytesIO(raw)).convert("RGB")).astype(int)
    except (KeyError, IndexError, TypeError):
        return None
    height, width = pixels.shape[:2]
    return pixels[np.clip((uv[:, 1] * height).astype(int), 0, height - 1),
                  np.clip((uv[:, 0] * width).astype(int), 0, width - 1)]


def _skin_mask(cols):
    # Same rule as auto_params._skin_mask.
    lum = cols.mean(axis=1)
    return ((cols[:, 0] > 150) & (cols[:, 1] > 105)
            & (cols[:, 0] >= cols[:, 1] - 12)
            & (cols[:, 1] >= cols[:, 2] - 40) & (lum > 125))


def _segment_distance(points, a, b):
    ab = b - a
    t = np.clip(((points - a) @ ab) / (ab @ ab), 0, 1)
    return np.linalg.norm(points - (a + t[:, None] * ab), axis=1)


def _joint_sets(gltf):
    if not gltf.get("skins"):
        raise ValueError("input GLB has no skin; skirt fix needs a rigged GLB")
    names = [node.get("name", "") for node in gltf.get("nodes", [])]
    joint_names = [names[j] for j in gltf["skins"][0]["joints"]]
    arm = {i for i, name in enumerate(joint_names)
           if any(token in name for token in ARM_TOKENS)}
    core = {i for i, name in enumerate(joint_names) if name in CORE_NAMES}
    if "mixamorig:Hips" not in joint_names:
        raise ValueError("input GLB has no mixamorig:Hips joint")
    if not arm or not core:
        raise ValueError("input GLB joint names do not look like a Mixamo rig")
    return joint_names, arm, core


def fix_skirt(input_path, output_path, band_min=0.36, band_max=0.62,
              core_min=0.10, arm_min=0.02):
    """Apply fix3 core + panel rules; return a JSON-serialisable report."""
    if os.path.abspath(input_path) == os.path.abspath(output_path):
        raise ValueError("output must differ from input; originals are kept")
    gltf, data, bin_off, bin_len = load_glb(input_path)
    binary = bytes(data[bin_off:bin_off + bin_len])
    joint_names, arm_joints, core_joints = _joint_sets(gltf)
    hips_idx = joint_names.index("mixamorig:Hips")
    head_idx = (joint_names.index("mixamorig:Head")
                if "mixamorig:Head" in joint_names else hips_idx)
    upleg_idx = [joint_names.index("mixamorig:LeftUpLeg"),
                 joint_names.index("mixamorig:RightUpLeg")]
    joint_pos = _joint_world_positions(gltf, joint_names)

    prims = []
    offset = 0
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if not {"POSITION", "JOINTS_0", "WEIGHTS_0"} <= set(attrs):
                continue
            pos = read_accessor(gltf, binary, attrs["POSITION"])
            nrm = (read_accessor(gltf, binary, attrs["NORMAL"])
                   if "NORMAL" in attrs else np.zeros_like(pos))
            joints = read_accessor(gltf, binary, attrs["JOINTS_0"]).astype(int)
            weights = read_accessor(gltf, binary, attrs["WEIGHTS_0"])
            if not (len(pos) == len(joints) == len(weights)):
                raise ValueError(
                    "POSITION/JOINTS_0/WEIGHTS_0 vertex counts differ")
            cols = None
            if "TEXCOORD_0" in attrs:
                uv = read_accessor(gltf, binary, attrs["TEXCOORD_0"])
                cols = _vertex_colors(gltf, binary, prim, uv)
            if cols is None:
                cols = np.full((len(pos), 3), 128, dtype=int)
            tris = (read_accessor(gltf, binary, prim["indices"]).astype(int)
                    .reshape(-1, 3) if "indices" in prim
                    else np.zeros((0, 3), dtype=int))
            prims.append({
                "attrs": attrs, "indices_idx": prim.get("indices"),
                "pos": pos, "nrm": nrm, "cols": cols, "joints": joints,
                "weights": weights, "tris": tris, "offset": offset,
            })
            offset += len(pos)
    if not prims:
        raise ValueError(
            "input GLB has no skinned POSITION/JOINTS_0/WEIGHTS_0 primitive")

    pos = np.vstack([p["pos"] for p in prims])
    nrm = np.vstack([p["nrm"] for p in prims])
    cols = np.vstack([p["cols"] for p in prims])
    joints = np.vstack([p["joints"] for p in prims])
    weights = np.vstack([p["weights"] for p in prims])
    tris = np.vstack([p["tris"] + p["offset"] for p in prims]) \
        if any(len(p["tris"]) for p in prims) else np.zeros((0, 3), dtype=int)

    is_arm = np.isin(joints, list(arm_joints))
    is_core = np.isin(joints, list(core_joints))
    arm_w = np.where(is_arm, weights, 0.0).sum(axis=1)
    core_w = np.where(is_core, weights, 0.0).sum(axis=1)
    band = (pos[:, 1] > band_min) & (pos[:, 1] < band_max)
    core_cand = band & (arm_w > arm_min) & (core_w >= core_min)
    panel_cand = band & (arm_w > 0.5) & (core_w < core_min)
    dom = joints[np.arange(len(pos)), weights.argmax(axis=1)]
    dom_names = np.array([joint_names[d] for d in dom])
    forehand = np.array([("ForeArm" in n or "Hand" in n) for n in dom_names])

    # Distance to the same-side arm bone chain (upper arm, forearm, fingers).
    side_dist = {}
    for side in ("Left", "Right"):
        chain = [joint_pos[f"mixamorig:{side}Arm"],
                 joint_pos[f"mixamorig:{side}ForeArm"],
                 joint_pos[f"mixamorig:{side}Hand"]]
        tips = [joint_pos[n] for n in joint_names
                if n.startswith(f"mixamorig:{side}Hand") and n[-1:] == "3"]
        segments = [(chain[0], chain[1]), (chain[1], chain[2])] + \
            [(chain[2], tip) for tip in tips]
        side_dist[side] = np.min(
            [_segment_distance(pos, a, b) for a, b in segments], axis=0)
    left_sign = np.sign(joint_pos["mixamorig:LeftHand"][2]
                        - joint_pos["mixamorig:RightHand"][2]) or 1.0
    arm_dist = np.where(pos[:, 2] * left_sign > 0,
                        side_dist["Left"], side_dist["Right"])

    # Hair colour box from Head-dominant, non-face verts (auto_params rule).
    neck_y = joint_pos.get("mixamorig:Neck", np.array([0, 0.8, 0]))[1]
    hair_sample = (dom_names == "mixamorig:Head") & (nrm[:, 0] < 0.2) \
        & (pos[:, 1] > neck_y)
    hair = np.zeros(len(pos), dtype=bool)
    hair_median = None
    if hair_sample.sum() >= 20:
        hair_median = np.median(cols[hair_sample], axis=0)
        tol = np.array([65, 60, 65])
        hair = np.ones(len(pos), dtype=bool)
        for c in range(3):
            hair &= (cols[:, c] >= hair_median[c] - tol[c]) \
                & (cols[:, c] <= hair_median[c] + tol[c])

    skin = _skin_mask(cols)
    white = (cols[:, 0] > 190) & (cols[:, 1] > 190) & (cols[:, 2] > 180)
    # Skirt colour prototypes from verts already known to be skirt.
    radius = np.sqrt(pos[:, 0] ** 2 + pos[:, 2] ** 2)
    skirt_sample = (core_cand | (band & (radius > 0.04) & (radius < 0.14)
                    & np.isin(dom_names, ["mixamorig:Hips",
                                          "mixamorig:LeftUpLeg",
                                          "mixamorig:RightUpLeg"]))) \
        & ~hair & ~skin
    prototypes = []
    if skirt_sample.sum() >= 20:
        quantized = (cols // 24).astype(int)
        top = collections.Counter(
            map(tuple, quantized[skirt_sample])).most_common(12)
        covered = 0
        for key, count in top:
            if prototypes and covered >= 0.85 * skirt_sample.sum():
                break
            prototypes.append(np.array(key) * 24 + 12)
            covered += count
    skirt_col = np.zeros(len(pos), dtype=bool)
    if prototypes:
        skirt_col = np.min([np.linalg.norm(cols - p, axis=1)
                            for p in prototypes], axis=0) < 62
        skirt_col &= ~hair

    genuine = (skin | white) & forehand
    dark = cols.max(axis=1) < 85
    seed = panel_cand & forehand & ~genuine & ~(skin | white) & (
        hair | skirt_col | (arm_dist > 0.04)
        | ((dark | ~(skin | white)) & (arm_dist > 0.025)))
    # Propagate seeds along triangle adjacency through panel candidates.
    panel = seed.copy()
    hair_panel = seed & hair
    adjacency = [[] for _ in range(len(pos))]
    for a, b, c in tris:
        adjacency[a].extend((b, c))
        adjacency[b].extend((a, c))
        adjacency[c].extend((a, b))
    queue = collections.deque(np.where(seed)[0].tolist())
    seen = set(queue)
    while queue:
        i = queue.popleft()
        for nb in adjacency[i]:
            if nb not in seen and panel_cand[nb] and forehand[nb] \
                    and not genuine[nb]:
                seen.add(nb)
                panel[nb] = True
                if hair_panel[i] or hair[nb]:
                    hair_panel[nb] = True
                queue.append(nb)

    panel_active = int(seed.sum()) > PANEL_SEED_MIN
    hair_extension = np.zeros(len(pos), dtype=bool)
    if panel_active:
        # Skin/white ForeArm/Hand verts above elbow height are hair
        # surface with skin-coloured texture, not a hand (mint sheet
        # 2026-12-12: 121 such verts at y>0.65, all LeftHand-dominant);
        # genuine forearm/hand surface sits at/below the elbow (~0.62).
        hair_extension = (arm_w > 0.5) & (core_w < core_min) & forehand \
            & ~panel & ((hair & (pos[:, 1] > 0.18) & (pos[:, 1] < 0.90)
                         & ~genuine)
                        | ((skin | white) & (pos[:, 1] >= 0.65)
                           & (pos[:, 1] < 0.90)))
        panel = panel | hair_extension
        hair_panel = hair_panel | hair_extension
    panel_fixed = panel if panel_active else np.zeros(len(pos), dtype=bool)
    # Core-rule protection is narrower than panel protection: skin/white
    # verts close to the arm chain (any dominant joint -- forearm surface
    # can be UpLeg-dominant in a heavily contaminated rig) keep their arm
    # weight; wider protection leaves skirt verts arm-weighted.
    protected_core = core_cand & (skin | white) & (arm_dist <= 0.032) \
        if panel_active else np.zeros(len(pos), dtype=bool)
    core_fixed = core_cand & ~protected_core
    fixed = core_fixed | panel_fixed

    new_joints = joints.copy()
    new_weights = weights.copy()
    moved = 0.0
    fixed_count = 0
    for i in np.where(fixed)[0]:
        hand_weight = float(new_weights[i][is_arm[i]].sum())
        if hand_weight <= 0:
            continue
        keep = {}
        for k in range(new_weights.shape[1]):
            if not is_arm[i, k] and new_weights[i, k] > 0:
                j = int(new_joints[i, k])
                keep[j] = keep.get(j, 0.0) + float(new_weights[i, k])
        if panel_fixed[i] and not core_fixed[i]:
            if hair_panel[i]:
                keep[head_idx] = keep.get(head_idx, 0.0) + hand_weight
            else:
                upleg = upleg_idx[int(np.argmin(
                    [abs(pos[i, 2] - joint_pos[joint_names[u]][2])
                     for u in upleg_idx]))]
                keep[hips_idx] = keep.get(hips_idx, 0.0) + hand_weight * 0.5
                keep[upleg] = keep.get(upleg, 0.0) + hand_weight * 0.5
        elif keep:
            total = sum(keep.values())
            for j in list(keep):
                keep[j] += hand_weight * keep[j] / total
        else:
            keep[hips_idx] = hand_weight
        items = sorted(keep.items(), key=lambda kv: -kv[1])[:4]
        total = sum(w for _, w in items)
        if total <= 0:
            raise ValueError(f"vertex {i} lost all skin weights during fix")
        for k in range(new_weights.shape[1]):
            if k < len(items):
                new_joints[i, k] = items[k][0]
                new_weights[i, k] = items[k][1] / total
            else:
                new_joints[i, k] = hips_idx
                new_weights[i, k] = 0.0
        fixed_count += 1
        moved += hand_weight

    # Seam cut: triangles joining a fixed vert to a still arm-dominant vert.
    seam_cut = np.zeros(len(tris), dtype=bool)
    if panel_active and len(tris):
        arm_after = np.where(np.isin(new_joints, list(arm_joints)),
                             new_weights, 0.0).sum(axis=1)
        seam_cut = fixed[tris].any(axis=1) & (arm_after[tris] > 0.10).any(axis=1)

    for p in prims:
        sl = slice(p["offset"], p["offset"] + len(p["pos"]))
        write_accessor(gltf, data, bin_off, p["attrs"]["JOINTS_0"],
                       new_joints[sl])
        write_accessor(gltf, data, bin_off, p["attrs"]["WEIGHTS_0"],
                       new_weights[sl])

    if seam_cut.any():
        # Rewrite each primitive's index list without the cut triangles,
        # then rebuild the GLB with updated accessor counts.
        tri_offset = 0
        done_indices = {}
        for p in prims:
            n_tri = len(p["tris"])
            keep = ~seam_cut[tri_offset:tri_offset + n_tri]
            tri_offset += n_tri
            if p["indices_idx"] is None or keep.all():
                continue
            kept = p["tris"][keep].reshape(-1)
            if p["indices_idx"] in done_indices:
                if not np.array_equal(done_indices[p["indices_idx"]], kept):
                    raise ValueError(
                        "shared indices accessor needs conflicting seam cuts")
                continue
            done_indices[p["indices_idx"]] = kept
            acc, dtype, size, _norm, _ncomp, stride, start = \
                _accessor_layout(gltf, p["indices_idx"])
            if stride != size:
                raise ValueError("seam cut needs packed indices accessor")
            blob = kept.astype(dtype).tobytes()
            data[bin_off + start:bin_off + start + len(blob)] = blob
            acc["count"] = int(len(kept))
        bin_chunk = bytes(data[bin_off:bin_off + bin_len])
        json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
        while len(json_bytes) % 4:
            json_bytes += b" "
        total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
        data = bytearray(
            struct.pack("<III", 0x46546C67, 2, total_len)
            + struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
            + struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk)

    report = {
        "input": os.path.abspath(input_path),
        "output": os.path.abspath(output_path),
        "rule": {"band_min": band_min, "band_max": band_max,
                 "core_min": core_min, "arm_min": arm_min,
                 "panel_seed_min": PANEL_SEED_MIN},
        "primitives": [{"verts": int(len(p["pos"]))} for p in prims],
        "candidates": int(core_cand.sum()),
        "fixed_verts": int(fixed_count),
        "core_fixed_verts": int((core_fixed & fixed).sum()),
        "panel_active": bool(panel_active),
        "panel_seed_verts": int(seed.sum()),
        "panel_fixed_verts": int((panel_fixed & fixed).sum()),
        "hair_panel_verts": int((panel_fixed & hair_panel & fixed).sum()),
        "hair_extension_verts": int(hair_extension.sum()),
        "genuine_protected_core_verts": int(protected_core.sum()),
        "genuine_panel_excluded_verts": int((panel_cand & genuine).sum()),
        "seam_cut_triangles": int(seam_cut.sum()),
        "hair_color_median": (hair_median.astype(int).tolist()
                              if hair_median is not None else None),
        "skirt_color_prototypes": [p.astype(int).tolist() for p in prototypes],
        "arm_weight_moved": round(moved, 4),
    }
    out_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(out_dir, exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(data)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", help="rigged GLB (never modified)")
    parser.add_argument("output", help="fixed GLB to write")
    parser.add_argument("--workdir", help="checkpoint/report directory "
                        "(default: output directory)")
    parser.add_argument("--band-min", type=float, default=0.36)
    parser.add_argument("--band-max", type=float, default=0.62)
    parser.add_argument("--core-min", type=float, default=0.10)
    parser.add_argument("--arm-min", type=float, default=0.02)
    parser.add_argument("--no-checkpoint", action="store_true",
                        help="skip the fix3 checkpoint gate")
    args = parser.parse_args(argv)

    workdir = args.workdir or os.path.dirname(os.path.abspath(args.output))
    os.makedirs(workdir, exist_ok=True)
    report = fix_skirt(args.input, args.output, band_min=args.band_min,
                       band_max=args.band_max, core_min=args.core_min,
                       arm_min=args.arm_min)
    report_path = os.path.join(workdir, "skirt-fix-report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"skirt fix: core_candidates={report['candidates']} "
          f"core_fixed={report['core_fixed_verts']} "
          f"panel_active={report['panel_active']} "
          f"panel_seeds={report['panel_seed_verts']} "
          f"panel_fixed={report['panel_fixed_verts']} "
          f"(hair {report['hair_panel_verts']}) "
          f"genuine_protected={report['genuine_protected_core_verts']} "
          f"seam_cut={report['seam_cut_triangles']} "
          f"fixed_verts={report['fixed_verts']} "
          f"arm_weight_moved={report['arm_weight_moved']}")
    print(f"wrote {args.output}")
    print(f"report {report_path}")

    if not args.no_checkpoint:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from checkpoints import emit_or_exit, validate_file
        _ok, metrics, checks = validate_file("fix3", args.output,
                                             ref=args.input)
        emit_or_exit("fix3", workdir, metrics, checks, source=args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
