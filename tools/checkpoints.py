#!/usr/bin/env python3
"""Per-step checkpoints for the vrm-forge pipeline (0 Tripo credits).

Every pipeline step ends by writing a ``check.json`` next to its product and
failing loudly if any gate fails, so a bad product never flows downstream
unnoticed. Gates are numeric and come from run-01 measurements (2026-12-09/10):

    generate  task success; original model > 100,000 faces; has textures
    decimate  15,000-25,000 faces; 8,000-20,000 verts; file < 10 MB;
              vertex distribution sane (top-15% height band <= 60% of
              verts, lower-60% band >= 15%, face-region share <= 35%).
              Distribution gates added 2026-12-12: face protection applied
              to a single full-body mesh once kept 88% of verts near the
              face and starved the body into fragments while face/vert
              counts still passed -- counts alone cannot see that.
    rig       65 joints; faces equal to the decimated model; rig-check riggable
    fix3      raw positions untouched; weights changed on skirt-band verts
              only (run-01: 272, all core weight >= 0.10); radius mean
              0.09-0.12, max 0.12-0.16. NOTE: the <= 0.003 displacement is
              verified downstream (morph/spring/export skirt recheck, VRM vs
              fixed GLB), because at bind pose skinning is weight-invariant:
              a fixed GLB and its rigged input have identical skinned rest
              positions (0.0000) by construction, so a displacement check
              here would pass vacuously and catch nothing.
    split     6 parts; face sum equals input; position/weight error 0; joints identical
    morph     7 morph targets (blinkLeft/blinkRight/aa/ih/ou/ee/oh);
              52 humanoid bones; MToon; arms sideways
              (LeftArm +X / RightArm -X relative to the shoulder line, cos >= 0.98);
              elbow symmetry <= 0.03 m; skirt recheck <= 0.003; wing gate;
              expressions bound via the 26-key registry (8 presets +
              winkLeft/winkRight/halfBlink customs)
    spring    P0 layout: 2 hair + 8 skirt springs, 14 colliders
              (4 body spheres + 2 thigh capsules + 8 ball walls),
              9 collider groups, no spring center, root-hard/tip-soft
              parameter gradient, physics measured gate (90-frame
              sinusoidal parent perturbation + settle, tools/
              spring_physics.py); rest-pose diff <= 1e-6; 7 morphs kept;
              skirt recheck <= 0.003; wing gate
    export    VRM 1.0; 52 humanoid bones; 7 morphs; P0 spring layout +
              physics gate as above; arms sideways; file < 10 MB;
              skirt final check <= 0.003; wing gate

Wing gate (2026-12-12): the skirt recheck mask only samples Hips/UpLeg-
dominant verts, so arm-dominant skirt/hair panels dragged into T-pose wing
sheets were invisible to it (mint twin-tail: mean disp 0.0019, visual FAIL).
The wing gate measures candidate skinned triangle edges whose centroid sits
in the hip band (36-62% of height): max edge <= 0.20 and at most 10 edges
> 0.15. Measured: mint wing VRM max 0.285 / 88 over 0.15 (FAIL); run-01
0.153 / 4, assembled 0.096 / 0, run-02 0.122 / 0 (PASS); known-issue run-03
0.495 / 163 and run-04 0.452 / 29 (FAIL, as they should).

Two ways to use it:

1.  In-step hook (what the pipeline scripts do): after a step produces its
    output, call :func:`validate_file` on it and :func:`emit_or_exit` to write
    ``<workdir>/check-<step>.json`` and stop the pipeline on failure
    (one file per step, so split/morph/spring sharing a workdir do not
    overwrite each other)::

        from checkpoints import validate_file, emit_or_exit
        ok, metrics, checks = validate_file("decimate", dec_glb, ref=gen_glb)
        emit_or_exit("decimate", outdir, metrics, checks, source=dec_glb)

2.  Standalone re-check of an existing product (no Tripo, no Blender)::

        python3 tools/checkpoints.py validate <step> <file>
            [--ref <reference file>] [--workdir <dir>] [--status <task status>]
            [--rig-check <rig-check result json>]

    ``--ref`` is the previous step's product: decimated GLB for rig, rigged
    GLB for fix3/split, fixed rigged GLB for morph/spring/export skirt
    rechecks. ``--workdir`` (split only) holds the ``part_*_orig_idx.npy``
    files split.py wrote. ``--status`` (generate only) is the Tripo task
    status, e.g. ``success``.

The skirt recheck compares a candidate VRM's skinned rest positions against
the fixed rigged GLB by nearest neighbour. Arm-fixed VRMs face glTF +Z while
the GLB faces +X, so the candidate is rotated +90 deg about Y
``(x, y, z) -> (z, y, -x)`` back into the GLB frame first, detected from the
Head joint's world +Y axis. Without this rotation an arm-fixed VRM
false-fails at ~0.028 (a frame artifact, not a skirt defect).
"""
import hashlib
import json
import math
import os
import struct
import sys
import time

import numpy as np

STEPS = ["generate", "decimate", "rig", "fix3", "split", "morph", "spring", "export"]

# ---------------------------------------------------------------------------
# glTF / GLB reading (patterns shared with tools/segmentation/verify.py and
# tools/multi-action/skirt_check_nn.py)
# ---------------------------------------------------------------------------

COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
        5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    """Return (gltf json, bin chunk bytes) for a .glb / .vrm file."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"glTF":
        raise ValueError(f"{path}: not a GLB file")
    clen, _ = struct.unpack("<II", data[12:20])
    js = json.loads(data[20:20 + clen])
    off = 20 + clen
    blen, _ = struct.unpack("<II", data[off:off + 8])
    return js, data[off + 8:off + 8 + blen]


def accessor(js, buf, idx):
    a = js["accessors"][idx]
    bv = js["bufferViews"][a["bufferView"]]
    comp, size = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    stride = bv.get("byteStride", size * n)
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    out = np.empty((a["count"], n), dtype=np.float64)
    for i in range(a["count"]):
        out[i] = struct.unpack_from("<" + comp * n, buf, start + i * stride)
    return out


def glb_stats(path):
    """Face/vert/primitive/joint/texture counts + file size for a GLB/VRM."""
    js, _ = load_glb(path)
    faces = verts = prims = 0
    for m in js.get("meshes", []):
        for pr in m["primitives"]:
            prims += 1
            faces += js["accessors"][pr["indices"]]["count"] // 3
            verts += js["accessors"][pr["attributes"]["POSITION"]]["count"]
    skins = js.get("skins", [])
    joints = len(skins[0]["joints"]) if skins else 0
    return {
        "faces": int(faces),
        "verts": int(verts),
        "primitives": int(prims),
        "joints": int(joints),
        "textures": len(js.get("textures", [])),
        "images": len(js.get("images", [])),
        "size_mb": round(os.path.getsize(path) / 1e6, 2),
    }


def vertex_positions(path):
    """World-space POSITION of every primitive, concatenated (glTF coords).

    Decimated GLBs face +X with up +Y. Node transforms are applied so
    multi-mesh products (assembled head/body) measure in one frame."""
    js, buf = load_glb(path)
    world = node_worlds(js)
    mesh_world = {}
    for i, n in enumerate(js.get("nodes", [])):
        if "mesh" in n and n["mesh"] not in mesh_world:
            mesh_world[n["mesh"]] = world[i]
    out = []
    for mi, mesh in enumerate(js.get("meshes", [])):
        M = mesh_world.get(mi, np.eye(4))
        for prim in mesh["primitives"]:
            p = accessor(js, buf, prim["attributes"]["POSITION"])
            out.append(p @ M[:3, :3].T + M[:3, 3])
    return np.concatenate(out) if out else np.zeros((0, 3))


def quat_to_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def node_local(node):
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T
    M = np.eye(4)
    M[:3, :3] = quat_to_mat(node.get("rotation", [0, 0, 0, 1]))
    M[:3, 3] = node.get("translation", [0, 0, 0])
    s = node.get("scale", [1, 1, 1])
    M[:3, :3] = M[:3, :3] @ np.diag(s)
    return M


def node_worlds(js):
    """World matrix per node index (glTF coords)."""
    nodes = js["nodes"]
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = i
    world = {}

    def wmat(i):
        if i in world:
            return world[i]
        M = node_local(nodes[i])
        if i in parent:
            M = wmat(parent[i]) @ M
        world[i] = M
        return M

    for i in range(len(nodes)):
        wmat(i)
    return world


def skinned_positions(path):
    """Linear-blend-skinned rest pose for ALL primitives.

    Returns (skinned, raw, joints, weights, joint_names, joint_world_mats).
    """
    js, buf = load_glb(path)
    world = node_worlds(js)
    skin = js["skins"][0]
    ibm = accessor(js, buf, skin["inverseBindMatrices"]).reshape(-1, 4, 4)
    ibm = np.transpose(ibm, (0, 2, 1))
    joint_nodes = skin["joints"]
    world_arr = np.array([world[j] for j in joint_nodes])
    all_pos, all_skin, all_j, all_w = [], [], [], []
    # Multi-mesh products (head/body assembled character) carry primitives in
    # several meshes sharing one skin; include every mesh, not just meshes[0].
    for mesh in js.get("meshes", []):
        for prim in mesh["primitives"]:
            pos = accessor(js, buf, prim["attributes"]["POSITION"])
            joints = accessor(js, buf, prim["attributes"]["JOINTS_0"]).astype(int)
            weights = accessor(js, buf, prim["attributes"]["WEIGHTS_0"])
            n = len(pos)
            out = np.zeros((n, 3))
            for k in range(4):
                j = joints[:, k]
                w = weights[:, k]
                m = np.einsum("nij,njk->nik", world_arr[j], ibm[j])
                p = np.einsum("nij,nj->ni", m[:, :3, :3], pos) + m[:, :3, 3]
                out += w[:, None] * p
            all_pos.append(pos)
            all_skin.append(out)
            all_j.append(joints)
            all_w.append(weights)
    return (np.concatenate(all_skin), np.concatenate(all_pos),
            np.concatenate(all_j), np.concatenate(all_w),
            [js["nodes"][j].get("name", "") for j in joint_nodes],
            world_arr)


HIP_NAMES = {"mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg"}


def skirt_mask(pos, joints, weights, joint_names):
    """Skirt-band verts: y in (0.38, 0.60), radius > 0.07, dominant joint in
    Hips/UpLegs. Same rule as tools/multi-action/skirt_check_nn.py."""
    r = np.sqrt(pos[:, 0] ** 2 + pos[:, 2] ** 2)

    def main_joint(i):
        return joint_names[joints[i][int(np.argmax(weights[i]))]]

    return np.array([(pos[i, 1] > 0.38) and (pos[i, 1] < 0.60)
                     and (r[i] > 0.07) and (main_joint(i) in HIP_NAMES)
                     for i in range(len(pos))])


def to_glb_frame(p):
    """Rotate +90 deg about Y: (x, y, z) -> (z, y, -x).

    Arm-fixed VRMs face glTF +Z; the GLB frame faces +X. Verified against
    kit/tools/multi-action/skirt_check_nn.py and
    mvp/work/armfix/skirt_check_v3.py (both use this exact rotation).
    """
    return np.stack([p[:, 2], p[:, 1], -p[:, 0]], axis=1)


def nn_stats(ref_pos, cand_pos, mask):
    """Nearest-neighbour distances from masked ref verts to candidate verts."""
    ref = ref_pos[mask]
    best = np.full(len(ref), np.inf)
    nn_idx = np.zeros(len(ref), dtype=int)
    for s in range(0, len(cand_pos), 2000):
        chunk = cand_pos[s:s + 2000]
        d2 = ((ref[:, None, :] - chunk[None, :, :]) ** 2).sum(axis=2)
        m = d2.argmin(axis=1)
        upd = d2.min(axis=1) < best
        nn_idx[upd] = m[upd] + s
        best = np.minimum(best, d2.min(axis=1))
    return np.sqrt(best), nn_idx


def skirt_recheck(cand_path, ref_fixed_glb):
    """Skirt check of a candidate VRM/GLB against the fixed rigged GLB.

    Returns dict with mean/max displacement and candidate skirt radius
    mean/max. Red line (fix3 diag3): mean displacement <= 0.003.
    """
    gp_skin, gp, gj, gw, gjn, _ = skinned_positions(ref_fixed_glb)
    mask = skirt_mask(gp, gj, gw, gjn)
    cp_skin, _, _, _, cjn, world_arr = skinned_positions(cand_path)
    # Wing metrics on the candidate's own skinned triangles (edge lengths
    # are frame-invariant, so measure before the frame rotation below).
    _cjs, _cbuf = load_glb(cand_path)
    _cpos, _cj, _cw, ctris = _all_primitive_data(_cjs, _cbuf)
    wing = {"wing_band_tris": 0, "wing_max_edge": 0.0,
            "wing_edges_over_015": 0, "wing_edges_over_020": 0}
    if len(ctris) and len(cp_skin) == len(_cpos):
        cent = cp_skin[ctris].mean(axis=1)
        ylo, yhi = float(cp_skin[:, 1].min()), float(cp_skin[:, 1].max())
        h = yhi - ylo
        band = (cent[:, 1] > ylo + 0.36 * h) & (cent[:, 1] < ylo + 0.62 * h)
        edges = np.stack([np.linalg.norm(
            cp_skin[ctris[:, i]] - cp_skin[ctris[:, (i + 1) % 3]], axis=1)
            for i in range(3)], axis=1)
        mx = edges.max(axis=1)
        if band.any():
            wing = {"wing_band_tris": int(band.sum()),
                    "wing_max_edge": round(float(mx[band].max()), 3),
                    "wing_edges_over_015": int((mx[band] > 0.15).sum()),
                    "wing_edges_over_020": int((mx[band] > 0.20).sum())}
    # Facing detection: shoulder line axis tells the frame (arm-fixed VRMs:
    # shoulders along X, face +Z; GLB frame: shoulders along Z, face +X).
    # The old Head-+Y-tilt test fails when the head bone is upright
    # (assembled character: hy=(0,1,0), skirt false-failed at 0.0313 while
    # the rotated centroid matched the ref to ~0.001). Toe direction gives
    # the facing sign.
    def _jpos(name):
        return world_arr[cjn.index(name)][:3, 3]
    shoulder = _jpos("mixamorig:LeftShoulder") - _jpos("mixamorig:RightShoulder")
    toe_dir = _jpos("mixamorig:LeftToeBase") - _jpos("mixamorig:LeftFoot")
    if abs(shoulder[0]) > abs(shoulder[2]):
        if toe_dir[2] >= 0:  # faces +Z
            cp_skin = to_glb_frame(cp_skin)
        else:  # faces -Z: rotate the other way, (x,y,z)->(-z,y,x)
            cp_skin = np.stack([-cp_skin[:, 2], cp_skin[:, 1], cp_skin[:, 0]], axis=1)
    d, nn_idx = nn_stats(gp_skin, cp_skin, mask)
    rr = np.sqrt(cp_skin[nn_idx, 0] ** 2 + cp_skin[nn_idx, 2] ** 2)
    return {
        "skirt_verts": int(mask.sum()),
        "skirt_mean_disp": round(float(d.mean()), 4),
        "skirt_max_disp": round(float(d.max()), 4),
        "skirt_radius_mean": round(float(rr.mean()), 3),
        "skirt_radius_max": round(float(rr.max()), 3),
        **wing,
    }


def vrm_analysis(path):
    """VRM 1.0 JSON facts + arm geometry from node world matrices.

    Arm direction: each arm bone's local +Y axis in world space (glTF).
    The shoulder line (RightShoulder -> LeftShoulder) defines the model's
    left; a correct T-pose has LeftArm ~ +left and RightArm ~ -left.
    Elbow symmetry: elbow offsets along the shoulder line, left vs right.
    """
    js, _ = load_glb(path)
    ext = js.get("extensions", {})
    vrm = ext.get("VRMC_vrm", {})
    hb = vrm.get("humanoid", {}).get("humanBones", {})
    # All meshes: assembled characters export body+head as separate meshes.
    prims = [p for mesh in js.get("meshes", []) for p in mesh["primitives"]]
    targets = [len(p.get("targets", [])) for p in prims]
    mtoon = sum(1 for m in js.get("materials", [])
                if "VRMC_materials_mtoon" in m.get("extensions", {}))
    sb = ext.get("VRMC_springBone", {})
    world = node_worlds(js)
    skin = js["skins"][0]
    jn = [js["nodes"][j].get("name", "") for j in skin["joints"]]

    def jw(name):
        return world[skin["joints"][jn.index(name)]]

    la = jw("mixamorig:LeftArm")[:3, 1]
    la = la / np.linalg.norm(la)
    ra = jw("mixamorig:RightArm")[:3, 1]
    ra = ra / np.linalg.norm(ra)
    ls = jw("mixamorig:LeftShoulder")[:3, 3]
    rs = jw("mixamorig:RightShoulder")[:3, 3]
    le = jw("mixamorig:LeftForeArm")[:3, 3]
    re = jw("mixamorig:RightForeArm")[:3, 3]
    left_dir = ls - rs
    left_dir = left_dir / np.linalg.norm(left_dir)
    elbow_l = float((le - ls) @ left_dir)
    elbow_r = float((re - rs) @ left_dir)
    presets = sorted(vrm.get("expressions", {}).get("preset", {}).keys())
    customs = sorted(vrm.get("expressions", {}).get("custom", {}).keys())
    target_names = []
    for p in prims:
        target_names.append(
            (p.get("extras") or {}).get("targetNames") or [])
    spring_detail = []
    for s in sb.get("springs", []):
        joints = s.get("joints", [])
        spring_detail.append({
            "name": s.get("name"),
            "center": s.get("center"),
            "joints": len(joints),
            "stiffness": [round(float(j.get("stiffness", 0)), 3)
                          for j in joints],
            "drag": [round(float(j.get("dragForce", 0)), 3)
                     for j in joints],
            "gravity": [round(float(j.get("gravityPower", 0)), 3)
                        for j in joints],
            "collider_groups": len(s.get("colliderGroups", [])),
        })
    collider_shapes = []
    for c in sb.get("colliders", []):
        shape = c.get("shape", {})
        kind = "capsule" if "capsule" in shape else "sphere"
        collider_shapes.append({
            "node": js["nodes"][c["node"]].get("name", "")
            if "node" in c else "",
            "kind": kind,
            "radius": round(float(shape.get(kind, {}).get("radius", 0)), 4),
        })
    return {
        "spec_version": vrm.get("specVersion"),
        "human_bones": len(hb),
        "morph_targets": targets,
        "morph_targets_min": min(targets) if targets else 0,
        "mtoon_materials": mtoon,
        "springs": len(sb.get("springs", [])),
        "spring_joints": [len(s.get("joints", [])) for s in sb.get("springs", [])],
        "colliders": len(sb.get("colliders", [])),
        "collider_groups": [(g.get("name"), len(g.get("colliders", [])))
                            for g in sb.get("colliderGroups", [])],
        "arm_cos_left": round(float(la @ left_dir), 3),
        "arm_cos_right": round(float(ra @ (-left_dir)), 3),
        "elbow_offset_left": round(elbow_l, 3),
        "elbow_offset_right": round(elbow_r, 3),
        "elbow_sym_diff": round(abs(elbow_l + elbow_r), 3),
        "expr_presets": presets,
        "expr_customs": customs,
        "morph_target_names": target_names,
        "spring_detail": spring_detail,
        "collider_shapes": collider_shapes,
        "size_mb": round(os.path.getsize(path) / 1e6, 2),
    }


# ---------------------------------------------------------------------------
# Gates: each returns (metrics dict, checks list of {name, passed, detail})
# ---------------------------------------------------------------------------

def _check(name, passed, detail):
    return {"name": name, "passed": bool(passed), "detail": str(detail)}


def check_generate(path, status=None):
    st = glb_stats(path)
    checks = []
    if status is not None:
        checks.append(_check("task success", status == "success",
                             f"status={status}"))
    checks.append(_check("faces > 100,000", st["faces"] > 100000,
                         f"faces={st['faces']:,}"))
    checks.append(_check("has textures", st["textures"] >= 1,
                         f"textures={st['textures']}"))
    return st, checks


def check_decimate(path):
    st = glb_stats(path)
    checks = [
        _check("faces 15,000-25,000", 15000 <= st["faces"] <= 25000,
               f"faces={st['faces']:,}"),
        _check("verts 8,000-20,000", 8000 <= st["verts"] <= 20000,
               f"verts={st['verts']:,}"),
        _check("file < 10 MB", st["size_mb"] < 10, f"size={st['size_mb']} MB"),
    ]
    # Vertex-distribution gates (2026-12-12). Counts alone passed a model
    # whose body had collapsed into fragments: face protection on a single
    # full-body mesh kept 88% of verts near the face (94% in the top 15%
    # height band, 3.6% in the lower 60%). Healthy decimated characters
    # measured 2026-12-12 (run-01..04 Tripo-decimated, assembled local):
    # top-15% share 0.09-0.27, lower-60% share 0.27-0.62, face-region
    # (r <= 0.06*height around the front-cap centroid) share <= 0.18.
    # Thresholds keep wide margin for chibi/big-head proportions while
    # still catching body starvation outright.
    pos = vertex_positions(path)
    if len(pos):
        y = pos[:, 1]
        lo, hi = float(y.min()), float(y.max())
        h = hi - lo
        if h > 0:
            upper = float((y >= lo + 0.85 * h).mean())
            lower = float((y < lo + 0.60 * h).mean())
            st["upper15_share"] = round(upper, 4)
            st["lower60_share"] = round(lower, 4)
            checks.append(_check(
                "verts not concentrated at top (upper15 <= 60%)",
                upper <= 0.60, f"upper15_share={upper:.3f}"))
            checks.append(_check(
                "body not starved (lower60 >= 15%)",
                lower >= 0.15, f"lower60_share={lower:.3f}"))
            # Face region: same front-cap estimate decimate_local.py uses
            # (GLB faces +X): centroid of verts near max X in the upper
            # region. Skipped when the cap is empty (e.g. a sword held
            # forward is the front-most geometry, run-04).
            cap = pos[(pos[:, 0] > pos[:, 0].max() - 0.03 * h)
                      & (y > hi - 0.22 * h)]
            if len(cap):
                fc = cap.mean(axis=0)
                face_share = float(
                    (np.linalg.norm(pos - fc, axis=1) <= 0.06 * h).mean())
                st["face_region_share"] = round(face_share, 4)
                checks.append(_check(
                    "face-region verts capped (share <= 35%)",
                    face_share <= 0.35,
                    f"face_region_share={face_share:.3f}"))
            else:
                checks.append({"name": "face-region verts capped "
                                       "(share <= 35%)",
                               "passed": None,
                               "detail": "skipped: no front cap verts "
                                         "(front-most geometry is not "
                                         "the face)"})
    return st, checks


def check_rig(path, ref=None, rig_check=None):
    st = glb_stats(path)
    checks = [_check("joints == 65", st["joints"] == 65,
                     f"joints={st['joints']}")]
    if ref is not None:
        rst = glb_stats(ref)
        checks.append(_check("faces == decimated", st["faces"] == rst["faces"],
                             f"rigged={st['faces']:,} decimated={rst['faces']:,}"))
        st["ref_faces"] = rst["faces"]
    if rig_check is not None:
        data = rig_check.get("data", {}) if isinstance(rig_check, dict) else {}
        riggable = (data.get("riggable") is True
                    or data.get("rig_type") in ("biped", "quadruped")
                    or data.get("output", {}).get("riggable") is True)
        checks.append(_check("rig-check riggable", riggable,
                             f"rig_type={data.get('rig_type')}"))
    else:
        checks.append({"name": "rig-check riggable", "passed": None,
                       "detail": "skipped: no --rig-check result given; "
                                 "poll the rig-check task to confirm"})
    return st, checks


CORE_JOINTS = {"mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
               "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:Spine",
               "mixamorig:Spine1", "mixamorig:Spine2"}


def _all_primitive_data(js, buf):
    """Concatenate POSITION/JOINTS/WEIGHTS/triangles over ALL meshes.

    Assembled head/body products have two meshes sharing one skin; the
    concatenated vertex order is mesh order, matching split_asm.py's
    pos.npy / part_*_orig_idx.npy convention. Triangle indices are offset
    into the concatenated vertex array.
    """
    poss, joints, weights, tris = [], [], [], []
    offset = 0
    for mesh in js.get("meshes", []):
        for prim in mesh["primitives"]:
            p = accessor(js, buf, prim["attributes"]["POSITION"])
            poss.append(p)
            joints.append(accessor(js, buf, prim["attributes"]["JOINTS_0"]).astype(int))
            weights.append(accessor(js, buf, prim["attributes"]["WEIGHTS_0"]))
            if "indices" in prim:
                tris.append(accessor(js, buf, prim["indices"]).astype(int).reshape(-1, 3) + offset)
            offset += len(p)
    return (np.concatenate(poss), np.concatenate(joints),
            np.concatenate(weights),
            np.concatenate(tris) if tris else np.zeros((0, 3), dtype=int))


def check_fix3(path, ref):
    """Candidate fixed rigged GLB vs pre-fix rigged GLB (same vert order).

    fix3 only edits weights (VRM-SKIRT-FIX.md: run-01 changed 272 verts, all
    with Hips/leg/Spine core weight >= 0.10, positions untouched). At bind
    pose skinning is weight-invariant, so skinned positions of the fixed and
    rigged GLBs are identical (0.0000) by construction -- a displacement
    check here would pass vacuously. The gate therefore checks what fix3
    actually does: positions identical, weights changed on skirt-band verts
    only, and the skirt radius sanity range. The <= 0.003 displacement is
    verified downstream by the morph/spring/export skirt recheck (VRM vs
    fixed GLB), where T-pose normalisation makes the weights matter.
    """
    if ref is None:
        raise ValueError("fix3 needs --ref <pre-fix rigged GLB>")
    cjs, cbuf = load_glb(path)
    rjs, rbuf = load_glb(ref)
    # All meshes (assembled character: body+head); vert order must match ref.
    cpos, cj, cw, _ctris = _all_primitive_data(cjs, cbuf)
    rpos, rj, rw, _rtris = _all_primitive_data(rjs, rbuf)
    rjn = [rjs["nodes"][j].get("name", "") for j in rjs["skins"][0]["joints"]]
    pos_diff = float(np.abs(cpos - rpos).max())
    wdiff = np.abs(cw - rw).max(axis=1)
    changed = np.where(wdiff > 1e-9)[0]
    # changed verts must all be skirt-band verts with core weight >= 0.10
    core_w = np.array([rw[i][[k for k in range(4)
                               if rjn[int(rj[i][k])] in CORE_JOINTS]].sum()
                       for i in changed]) if len(changed) else np.array([])
    # Panel-rule verts (skirt_fix_asm.py): navy skirt side panels with core
    # ~0 and arm/hand weight ~1.0. They are legitimately changed despite
    # core < 0.10; hands/forearms are excluded by the fix script's colour+
    # region rule, which this gate cannot re-check without textures, so the
    # gate accepts arm/hand-dominated band verts as panel fixes.
    arm_w = np.array([rw[i][[k for k in range(4)
                              if any(t in rjn[int(rj[i][k])]
                                     for t in ("Arm", "Hand", "Shoulder"))]].sum()
                      for i in changed]) if len(changed) else np.array([])
    core_or_panel = (core_w >= 0.10) | (arm_w > 0.5)
    # Band matches the fix3 script's documented rule (Y 0.36..0.62,
    # VRM-SKIRT-FIX.md). It was 0.38..0.60, calibrated to run-01's observed
    # range; the assembled character's skirt waistband reaches Y 0.62 (8
    # verts at 0.614-0.620, core weight 0.89-0.95, radius 0.04-0.06), so the
    # tighter band falsely failed a correct fix (2026-12-11).
    in_band = ((rpos[changed, 1] > 0.36) & (rpos[changed, 1] < 0.62)
               if len(changed) else np.array([], dtype=bool))
    # Hair-panel extension verts (2026-12-12) sit outside the hip band:
    # hair-coloured arm-dominant twin-tail sections at Y 0.18-0.90.  The
    # gate cannot re-check colour, so it accepts arm-dominant changed
    # verts in that height range as panel fixes; core-rule verts must
    # still be in band.
    panel_range = ((rpos[changed, 1] > 0.18) & (rpos[changed, 1] < 0.90)
                   & (arm_w > 0.5) if len(changed)
                   else np.array([], dtype=bool))
    in_band_or_panel = in_band | panel_range
    rr = np.sqrt(cpos[:, 0] ** 2 + cpos[:, 2] ** 2)
    mask = skirt_mask(rpos, rj, rw, rjn)
    cst = glb_stats(path)
    rst = glb_stats(ref)
    metrics = {"faces": cst["faces"], "ref_faces": rst["faces"],
               "max_pos_diff": pos_diff,
               "weight_changed_verts": int(len(changed)),
               "weight_changed_in_band": int(in_band.sum()) if len(changed) else 0,
               "weight_changed_panel_range": int(panel_range.sum()) if len(changed) else 0,
               "weight_changed_core_ok": int((core_w >= 0.10).sum()) if len(changed) else 0,
               "weight_changed_panel": int(((core_w < 0.10) & (arm_w > 0.5)).sum()) if len(changed) else 0,
               "skirt_radius_mean": round(float(rr[mask].mean()), 3),
               "skirt_radius_max": round(float(rr[mask].max()), 3)}
    checks = [
        # Seam-cut cap 300 -> 700 (2026-12-12): the mint twin-tail's fused
        # arm/skirt/hair contact seam is 588 triangles (3% of faces); the
        # assembled character cut 76-142. The cap only catches a runaway
        # rule; the wing gate downstream verifies the result visually
        # relevant numbers.
        _check("faces unchanged or seam-cut only (<=700)",
               0 <= rst["faces"] - cst["faces"] <= 700,
               f"fixed={cst['faces']:,} rigged={rst['faces']:,} "
               f"cut={rst['faces'] - cst['faces']}"),
        _check("positions untouched", pos_diff == 0.0,
               f"max pos diff={pos_diff:.2e}"),
        # Cap raised 2000 -> 4000 (2026-12-12): the mint twin-tail live
        # test changed 2,761 verts. Verified genuine contamination, not
        # arms: changed verts are central (|z| median 0.05 vs 0.107 for
        # genuine arm-dominant band verts) and 76% wine-red skirt colour
        # by base-colour sampling; Tripo's skinner had blended ForeArm
        # weight (median 0.42) across the whole skirt. run-01: 272,
        # assembled: 759. The band/core checks below remain the real
        # protection; this cap only catches a runaway rule.
        # Cap 4000 -> 5000 (2026-12-12): mint twin-tail core rule 2,686 +
        # panel rule 1,582 = 4,268 changed verts, all in-band and either
        # core >= 0.10 or arm-dominant panel verts (checked below).
        _check("weights changed on 1-5000 verts", 1 <= len(changed) <= 5000,
               f"changed={len(changed)} verts (run-01 fix3: 272)"),
        _check("changed verts in skirt band or hair-panel range",
               len(changed) > 0
               and int(in_band_or_panel.sum()) == len(changed),
               f"in band {int(in_band.sum())} + panel range "
               f"{int(panel_range.sum())}/{len(changed)}"),
        _check("changed verts core >= 0.10 or panel (arm/hand > 0.5)",
               len(changed) > 0 and int(core_or_panel.sum()) == len(changed),
               f"core-ok {int((core_w >= 0.10).sum())} + panel "
               f"{int(((core_w < 0.10) & (arm_w > 0.5)).sum())}/{len(changed)}"),
        _check("skirt radius mean 0.09-0.12",
               0.09 <= rr[mask].mean() <= 0.12,
               f"mean={rr[mask].mean():.3f}"),
        _check("skirt radius max 0.12-0.16",
               0.12 <= rr[mask].max() <= 0.16,
               f"max={rr[mask].max():.3f}"),
    ]
    return metrics, checks


def check_split(path, ref, workdir):
    """Segmented GLB vs input rigged GLB; workdir holds part_*_orig_idx.npy.

    Multi-mesh aware: assembled characters split body+head meshes, so a part
    (hair/body) may span primitives in several meshes. split_asm.py tags each
    primitive with extras.part; legacy single-mesh splits have no tag and use
    primitive order eyeA/eyeB/mouth/hair/skirt/body in meshes[0].
    part_*_orig_idx.npy indexes the concatenated [mesh0; mesh1; ...] vertex
    array, in primitive encounter order within each part.
    """
    if ref is None:
        raise ValueError("split needs --ref <input rigged GLB>")
    if workdir is None:
        raise ValueError("split needs --workdir <split output dir>")
    from collections import Counter
    sjs, sbuf = load_glb(path)
    ojs, obuf = load_glb(ref)
    opos, ojoints, oweights, otris = _all_primitive_data(ojs, obuf)
    parts = ["eyeA", "eyeB", "mouth", "hair", "skirt", "body"]
    prim_records = []
    for mesh in sjs.get("meshes", []):
        for prim in mesh["primitives"]:
            prim_records.append(prim)
    grouped = {name: [] for name in parts}
    if any((prim.get("extras") or {}).get("part") for prim in prim_records):
        for prim in prim_records:
            name = (prim.get("extras") or {}).get("part")
            if name in grouped:
                grouped[name].append(prim)
    else:
        for name, prim in zip(parts, sjs["meshes"][0]["primitives"]):
            grouped[name].append(prim)
    max_pos_err = max_w_err = 0.0
    joint_mismatch = 0
    total_tris = 0
    all_tris = []
    present_parts = []
    for name in parts:
        orig_idx = np.load(os.path.join(workdir, f"part_{name}_orig_idx.npy"))
        if grouped[name]:
            present_parts.append(name)
        sps, sjs_list, sws, sts = [], [], [], []
        voff = 0
        for prim in grouped[name]:
            sp = accessor(sjs, sbuf, prim["attributes"]["POSITION"])
            sps.append(sp)
            sjs_list.append(accessor(sjs, sbuf, prim["attributes"]["JOINTS_0"]).astype(int))
            sws.append(accessor(sjs, sbuf, prim["attributes"]["WEIGHTS_0"]))
            sts.append(accessor(sjs, sbuf, prim["indices"]).astype(int).reshape(-1, 3) + voff)
            voff += len(sp)
        sp = np.concatenate(sps) if sps else np.zeros((0, 3))
        sj = np.concatenate(sjs_list) if sjs_list else np.zeros((0, 4), dtype=int)
        sw = np.concatenate(sws) if sws else np.zeros((0, 4))
        st = np.concatenate(sts) if sts else np.zeros((0, 3), dtype=int)
        if len(sp) != len(orig_idx):
            raise ValueError(f"{name}: vert count {len(sp)} != orig_idx {len(orig_idx)}")
        # Empty parts are legal (e.g. run-02 Q版 has no skirt: 0 tris);
        # max() over an empty array raises, so guard it.
        if len(sp):
            max_pos_err = max(max_pos_err, float(np.abs(sp - opos[orig_idx]).max()))
            max_w_err = max(max_w_err, float(np.abs(sw - oweights[orig_idx]).max()))
            joint_mismatch += int((sj != ojoints[orig_idx]).sum())
        total_tris += len(st)
        if len(st):
            all_tris.append(orig_idx[st])

    def canon(t):
        return Counter(map(tuple, np.sort(t, axis=1).tolist()))

    tri_equal = canon(np.vstack(all_tris)) == canon(otris) if all_tris else len(otris) == 0
    sst = glb_stats(path)
    ost = glb_stats(ref)
    metrics = {"parts": len(present_parts),
               "primitives": len(prim_records),
               "total_tris": int(total_tris), "ref_tris": int(len(otris)),
               "max_pos_err": max_pos_err, "max_weight_err": max_w_err,
               "joint_mismatches": int(joint_mismatch),
               "triangle_multiset_equal": bool(tri_equal),
               "faces": sst["faces"], "ref_faces": ost["faces"]}
    checks = [
        _check("6 parts", len(present_parts) == 6,
               f"parts={present_parts} primitives={len(prim_records)}"),
        _check("face sum == input", total_tris == len(otris),
               f"split={total_tris} input={len(otris)}"),
        _check("triangle multiset equal", tri_equal, f"equal={tri_equal}"),
        _check("position error 0", max_pos_err <= 1e-9,
               f"max={max_pos_err:.2e}"),
        _check("weight error 0", max_w_err <= 1e-9,
               f"max={max_w_err:.2e}"),
        _check("joints identical", joint_mismatch == 0,
               f"mismatches={joint_mismatch}"),
    ]
    return metrics, checks

def _arm_checks(m):
    return [
        _check("LeftArm sideways (cos >= 0.98)", m["arm_cos_left"] >= 0.98,
               f"cos={m['arm_cos_left']}"),
        _check("RightArm sideways (cos >= 0.98)", m["arm_cos_right"] >= 0.98,
               f"cos={m['arm_cos_right']}"),
        _check("elbow symmetry <= 0.03 m", m["elbow_sym_diff"] <= 0.03,
               f"diff={m['elbow_sym_diff']} L={m['elbow_offset_left']} "
               f"R={m['elbow_offset_right']}"),
    ]


def _wing_check(r):
    return _check(
        "wing gate (band max edge <= 0.20, <=10 edges > 0.15)",
        r["wing_max_edge"] <= 0.20 and r["wing_edges_over_015"] <= 10,
        f"max_edge={r['wing_max_edge']} over_0.15={r['wing_edges_over_015']} "
        f"over_0.20={r['wing_edges_over_020']} band_tris={r['wing_band_tris']}")


def _skirt_recheck_check(metrics, ref):
    """Append the skirt recheck (candidate VRM vs fixed rigged GLB)."""
    if ref is None:
        return {"name": "skirt recheck <= 0.003", "passed": None,
                "detail": "skipped: no --ref <fixed rigged GLB> given"}
    return None  # filled in by callers that run skirt_recheck


MORPH_TARGET_NAMES = ["blinkLeft", "blinkRight", "aa", "ih", "ou",
                      "ee", "oh"]


def _morph_common(path, ref):
    m = vrm_analysis(path)
    names_ok = all(sorted(names) == sorted(MORPH_TARGET_NAMES)
                   for names in m["morph_target_names"]) \
        if m["morph_target_names"] and all(m["morph_target_names"]) \
        else None
    checks = [
        _check("VRM spec 1.0", m["spec_version"] == "1.0",
               f"spec={m['spec_version']}"),
        _check("humanoid bones == 52", m["human_bones"] == 52,
               f"bones={m['human_bones']}"),
        _check("morph targets == 7", m["morph_targets_min"] == 7
               and len(set(m["morph_targets"])) == 1,
               f"targets/prim={m['morph_targets']} "
               f"(pre-P0 products have 6; re-export with the current "
               f"pipeline)"),
        _check("MToon material", m["mtoon_materials"] >= 1,
               f"mtoon_mats={m['mtoon_materials']}"),
    ]
    if names_ok is not None:
        checks.append(_check(
            "morph target names blinkLeft/blinkRight/aa/ih/ou/ee/oh",
            names_ok, f"names={m['morph_target_names']}"))
    checks += _arm_checks(m)
    return m, checks


def check_morph(path, ref=None):
    m, checks = _morph_common(path, ref)
    need = {"blink", "blinkLeft", "blinkRight",
            "aa", "ih", "ou", "ee", "oh"}
    checks.append(_check("8 expression presets bound",
                         need <= set(m["expr_presets"]),
                         f"presets={m['expr_presets']}"))
    need_custom = {"winkLeft", "winkRight", "halfBlink"}
    checks.append(_check("registry customs bound",
                         need_custom <= set(m["expr_customs"]),
                         f"customs={m['expr_customs']}"))
    if ref is not None:
        r = skirt_recheck(path, ref)
        m.update(r)
        checks.append(_check("skirt recheck <= 0.003",
                             r["skirt_mean_disp"] <= 0.003,
                             f"mean={r['skirt_mean_disp']} max={r['skirt_max_disp']} "
                             f"radius={r['skirt_radius_mean']}/{r['skirt_radius_max']}"))
        checks.append(_wing_check(r))
    else:
        checks.append(_skirt_recheck_check(m, ref))
    return m, checks


def _spring_layout_checks(path, m):
    """P0 spring layout + gradient + center + physics measured gate.

    Counts are derived from the spring names so a hair-only product
    still validates, but a skirt product must have the full
    8-direction layout: colliders = 4 body spheres + 2 thigh capsules
    + 1 ball wall per skirt chain; groups = Body + 1 per skirt chain.
    Pre-P0 products (8 springs / 6 colliders / centers set) fail here
    with a re-export message instead of silently passing structure.
    """
    detail = m["spring_detail"]
    skirt = [s for s in detail if (s["name"] or "").startswith("Skirt")]
    hair = [s for s in detail if not (s["name"] or "").startswith("Skirt")]
    shapes = m["collider_shapes"]
    capsules = [c for c in shapes if c["kind"] == "capsule"]
    walls = [c for c in shapes
             if c["kind"] == "sphere" and c["radius"] > 0.3]
    checks = []
    legacy = (len(detail) == 8 and len(shapes) == 6
              and any(s["center"] is not None for s in detail))
    checks.append(_check(
        "P0 spring layout (not pre-P0 8 springs/6 colliders/center)",
        not legacy,
        "pre-P0 layout detected; re-export with the current pipeline"
        if legacy else f"springs={len(detail)} colliders={len(shapes)}"))
    checks.append(_check(
        "skirt springs == 8 directions (or none)",
        len(skirt) in (0, 8),
        f"skirt={len(skirt)} hair={len(hair)} "
        f"names={[s['name'] for s in detail]}"))
    expected_colliders = 4 + (2 + len(skirt) if skirt else 0)
    checks.append(_check(
        "colliders == 4 body + 2 thigh capsules + 1 wall/skirt chain",
        len(shapes) == expected_colliders,
        f"colliders={len(shapes)} expected={expected_colliders} "
        f"capsules={len(capsules)} walls={len(walls)}"))
    checks.append(_check(
        "thigh capsules on UpLegs, walls R~0.45 on Hips",
        (not skirt) or (len(capsules) == 2
                        and all("UpLeg" in c["node"] for c in capsules)
                        and len(walls) == len(skirt)
                        and all(c["node"].endswith("Hips") for c in walls)),
        f"capsules={[(c['node'], c['radius']) for c in capsules]} "
        f"walls={[(c['node'], c['radius']) for c in walls]}"))
    groups = m["collider_groups"]
    checks.append(_check(
        "collider groups == Body + 1 per skirt chain",
        len(groups) == 1 + len(skirt),
        f"groups={groups}"))
    centers = [s["name"] for s in detail if s["center"] is not None]
    checks.append(_check(
        "no spring center (center cancels inertia)",
        not centers, f"centers set on: {centers or 'none'}"))
    # root-hard / tip-soft gradient + skirt gravity discipline
    grad_bad = []
    for s in detail:
        stiff = s["stiffness"]
        if len(stiff) >= 2 and not stiff[0] > stiff[-1]:
            grad_bad.append(f"{s['name']} stiffness {stiff}")
        if (s["name"] or "").startswith("Skirt") \
                and any(g > 0.1 for g in s["gravity"]):
            grad_bad.append(f"{s['name']} gravity {s['gravity']}")
    checks.append(_check(
        "parameter gradient root-hard/tip-soft, skirt gravity <= 0.1",
        not grad_bad, f"bad: {grad_bad or 'none'}"))
    # physics measured gate
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from spring_physics import physics_metrics
        phys = physics_metrics(path)
    except Exception as exc:  # gate must fail loudly, never skip
        checks.append(_check("physics measured gate", False,
                             f"simulation crashed: {exc}"))
        return checks, {}
    m_phys = {"hair": phys["hair"], "skirt": phys["skirt"]}
    checks.append(_check("physics finite (no explosion/NaN)",
                         phys["finite"]
                         and all(s["max_disp_overall"] <= 0.30
                                 for s in phys["per_spring"]),
                         f"max overall="
                         f"{max(s['max_disp_overall'] for s in phys['per_spring'])}"))
    if phys["hair"]:
        h = phys["hair"]
        checks.append(_check(
            "hair physics alive (max disp >= 0.010)",
            h["min_max_disp"] >= 0.010,
            f"hair max_disp min={h['min_max_disp']} "
            f"max={h['max_max_disp']}"))
        checks.append(_check(
            "hair settles (residual <= 0.025, clearance >= -0.006)",
            h["max_residual"] <= 0.025 and h["min_clearance"] >= -0.006,
            f"residual={h['max_residual']} "
            f"clearance={h['min_clearance']}"))
    if phys["skirt"]:
        s = phys["skirt"]
        checks.append(_check(
            "skirt physics alive (max disp >= 0.004)",
            s["min_max_disp"] >= 0.004,
            f"skirt max_disp min={s['min_max_disp']} "
            f"max={s['max_max_disp']}"))
        checks.append(_check(
            "skirt settles, no leg penetration "
            "(residual <= 0.025, clearance >= -0.006)",
            s["max_residual"] <= 0.025 and s["min_clearance"] >= -0.006,
            f"residual={s['max_residual']} "
            f"clearance={s['min_clearance']}"))
    return checks, m_phys


def check_spring(path, ref=None, rest_pose_max_diff=None):
    m, checks = _morph_common(path, ref)
    layout_checks, phys = _spring_layout_checks(path, m)
    checks += layout_checks
    m["physics"] = phys
    if rest_pose_max_diff is not None:
        m["rest_pose_max_diff"] = rest_pose_max_diff
        checks.append(_check("rest-pose diff <= 1e-6",
                             rest_pose_max_diff <= 1e-6,
                             f"max diff={rest_pose_max_diff:.2e}"))
    if ref is not None:
        r = skirt_recheck(path, ref)
        m.update(r)
        checks.append(_check("skirt recheck <= 0.003",
                             r["skirt_mean_disp"] <= 0.003,
                             f"mean={r['skirt_mean_disp']} max={r['skirt_max_disp']} "
                             f"radius={r['skirt_radius_mean']}/{r['skirt_radius_max']}"))
        checks.append(_wing_check(r))
    else:
        checks.append(_skirt_recheck_check(m, ref))
    return m, checks


def check_export(path, ref=None):
    m, checks = _morph_common(path, ref)
    layout_checks, phys = _spring_layout_checks(path, m)
    checks += layout_checks
    m["physics"] = phys
    checks.append(_check("file < 10 MB", m["size_mb"] < 10,
                         f"size={m['size_mb']} MB"))
    if ref is not None:
        r = skirt_recheck(path, ref)
        m.update(r)
        checks.append(_check("skirt final <= 0.003",
                             r["skirt_mean_disp"] <= 0.003,
                             f"mean={r['skirt_mean_disp']} max={r['skirt_max_disp']} "
                             f"radius={r['skirt_radius_mean']}/{r['skirt_radius_max']}"))
        checks.append(_wing_check(r))
    else:
        checks.append(_skirt_recheck_check(m, ref))
    return m, checks


# ---------------------------------------------------------------------------
# validate / emit API
# ---------------------------------------------------------------------------

def validate_file(step, path, ref=None, workdir=None, status=None,
                  rig_check=None, rest_pose_max_diff=None):
    """Run one step's gate on a product file.

    Returns (ok, metrics, checks). ``ok`` is False if any decisive check
    failed; checks with passed=None are skipped (no ref/result given) and
    do not fail the gate.
    """
    if step == "generate":
        metrics, checks = check_generate(path, status=status)
    elif step == "decimate":
        metrics, checks = check_decimate(path)
    elif step == "rig":
        metrics, checks = check_rig(path, ref=ref, rig_check=rig_check)
    elif step == "fix3":
        metrics, checks = check_fix3(path, ref)
    elif step == "split":
        metrics, checks = check_split(path, ref, workdir)
    elif step == "morph":
        metrics, checks = check_morph(path, ref=ref)
    elif step == "spring":
        metrics, checks = check_spring(path, ref=ref,
                                       rest_pose_max_diff=rest_pose_max_diff)
    elif step == "export":
        metrics, checks = check_export(path, ref=ref)
    else:
        raise ValueError(f"unknown step {step!r}; steps: {STEPS}")
    ok = all(c["passed"] is not False for c in checks)
    return ok, metrics, checks


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def emit(step, workdir, metrics, checks, source=None):
    """Write <workdir>/check-<step>.json and print a one-line verdict.

    Returns True if every decisive check passed. Checks with passed=None
    were skipped (missing optional reference) and do not fail the gate.
    """
    os.makedirs(workdir, exist_ok=True)
    ok = all(c["passed"] is not False for c in checks)
    record = {
        "step": step,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "source_sha256": _sha256(source) if source and os.path.exists(source) else None,
        "passed": ok,
        "metrics": metrics,
        "checks": checks,
    }
    out = os.path.join(workdir, f"check-{step}.json")
    json.dump(record, open(out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    n_pass = sum(1 for c in checks if c["passed"] is True)
    n_skip = sum(1 for c in checks if c["passed"] is None)
    print(f"CHECKPOINT {step}: {'PASS' if ok else 'FAIL'} "
          f"({n_pass}/{len(checks)} passed"
          + (f", {n_skip} skipped" if n_skip else "") + f") -> {out}")
    for c in checks:
        mark = "ok " if c["passed"] is True else ("SKIP" if c["passed"] is None else "FAIL")
        print(f"  [{mark}] {c['name']}: {c['detail']}")
    return ok


def emit_or_exit(step, workdir, metrics, checks, source=None):
    """emit() and stop the pipeline (exit 1) on failure."""
    if not emit(step, workdir, metrics, checks, source=source):
        print(f"CHECKPOINT {step} FAILED - stopping here; "
              "fix the product and re-run this step.", file=sys.stderr)
        raise SystemExit(1)
    return True


def main(argv):
    if len(argv) < 4 or argv[1] != "validate":
        print(__doc__)
        print("usage: checkpoints.py validate <step> <file> "
              "[--ref <file>] [--workdir <dir>] [--status <s>] "
              "[--rig-check <json>]")
        print("steps:", ", ".join(STEPS))
        return 2
    step, path = argv[2], argv[3]
    ref = workdir = status = rig_check = None
    i = 4
    while i < len(argv):
        if argv[i] == "--ref":
            ref = argv[i + 1]; i += 2
        elif argv[i] == "--workdir":
            workdir = argv[i + 1]; i += 2
        elif argv[i] == "--status":
            status = argv[i + 1]; i += 2
        elif argv[i] == "--rig-check":
            rig_check = json.load(open(argv[i + 1])); i += 2
        else:
            print(f"unknown arg: {argv[i]}"); return 2
    if step not in STEPS:
        print(f"unknown step {step!r}; steps: {STEPS}")
        return 2
    ok, metrics, checks = validate_file(
        step, path, ref=ref, workdir=workdir, status=status,
        rig_check=rig_check)
    print(f"CHECKPOINT {step}: {'PASS' if ok else 'FAIL'} "
          f"({sum(1 for c in checks if c['passed'] is True)}/{len(checks)} passed)")
    for c in checks:
        mark = "ok " if c["passed"] is True else ("SKIP" if c["passed"] is None else "FAIL")
        print(f"  [{mark}] {c['name']}: {c['detail']}")
    print("metrics:", json.dumps(metrics, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
