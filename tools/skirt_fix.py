#!/usr/bin/env python3
"""Fix skirt vertices contaminated by arm/hand skin weights (fix3).

Tripo's auto-skinner can assign arm/hand weights to skirt vertices that hang
near the A-pose arms.  When a VRM exporter normalises the character to a
T-pose, those vertices are dragged sideways and the skirt flares open.

Rule (validated on run-01; see docs/VRM-SKIRT-FIX.md):
  candidate = hip band (0.36 < Y < 0.62)
              AND arm/hand weight > 0.02
              AND core weight (Hips/legs/Spine) >= 0.10
  action    = move the arm/hand weight onto the vertex's remaining non-arm
              weights in proportion; if none remain, assign it to Hips.

The core-weight condition is the hand/forearm protection: genuine hands and
inner forearms carry approximately no Hips/leg/Spine weight, whereas the
contaminated skirt vertices do.  Positions, normals, UVs, indices and every
other accessor are left byte-for-byte untouched; only JOINTS_0/WEIGHTS_0
values for candidate vertices change.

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
import json
import os
import struct
import sys

import numpy as np

CORE_NAMES = {
    "mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightUpLeg",
    "mixamorig:LeftLeg", "mixamorig:RightLeg", "mixamorig:Spine",
    "mixamorig:Spine1", "mixamorig:Spine2",
}
ARM_TOKENS = ("Arm", "ForeArm", "Hand", "Thumb", "Index", "Middle",
              "Pinky", "Ring")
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
    return joint_names, arm, core, joint_names.index("mixamorig:Hips")


def fix_skirt(input_path, output_path, band_min=0.36, band_max=0.62,
              core_min=0.10, arm_min=0.02):
    """Apply fix3 and return a JSON-serialisable report dict."""
    if os.path.abspath(input_path) == os.path.abspath(output_path):
        raise ValueError("output must differ from input; originals are kept")
    gltf, data, bin_off, bin_len = load_glb(input_path)
    binary = bytes(data[bin_off:bin_off + bin_len])
    joint_names, arm_joints, core_joints, hips_idx = _joint_sets(gltf)

    # A JOINTS/WEIGHTS accessor pair can be shared by several primitives;
    # process each pair once so shared vertices are never fixed twice.
    pairs = []
    seen = set()
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if not {"POSITION", "JOINTS_0", "WEIGHTS_0"} <= set(attrs):
                continue
            key = (attrs["JOINTS_0"], attrs["WEIGHTS_0"])
            if key in seen:
                continue
            seen.add(key)
            pairs.append((attrs["POSITION"], attrs["JOINTS_0"],
                          attrs["WEIGHTS_0"]))
    if not pairs:
        raise ValueError("input GLB has no skinned POSITION/JOINTS_0/WEIGHTS_0 primitive")

    report = {
        "input": os.path.abspath(input_path),
        "output": os.path.abspath(output_path),
        "rule": {"band_min": band_min, "band_max": band_max,
                 "core_min": core_min, "arm_min": arm_min},
        "primitives": [],
        "candidates": 0,
        "fixed_verts": 0,
        "arm_weight_moved": 0.0,
    }
    for pos_idx, joints_idx, weights_idx in pairs:
        pos = read_accessor(gltf, binary, pos_idx)
        joints = read_accessor(gltf, binary, joints_idx).astype(int)
        weights = read_accessor(gltf, binary, weights_idx)
        if not (len(pos) == len(joints) == len(weights)):
            raise ValueError("POSITION/JOINTS_0/WEIGHTS_0 vertex counts differ")

        is_arm = np.isin(joints, list(arm_joints))
        is_core = np.isin(joints, list(core_joints))
        arm_w = np.where(is_arm, weights, 0.0).sum(axis=1)
        core_w = np.where(is_core, weights, 0.0).sum(axis=1)
        candidates = np.where(
            (pos[:, 1] > band_min) & (pos[:, 1] < band_max)
            & (arm_w > arm_min) & (core_w >= core_min))[0]

        new_joints = joints.copy()
        new_weights = weights.copy()
        fixed = 0
        moved = 0.0
        for i in candidates:
            hand_weight = float(new_weights[i][is_arm[i]].sum())
            if hand_weight <= 0:
                continue
            keep = [k for k in range(new_weights.shape[1])
                    if not is_arm[i, k] and new_weights[i, k] > 0]
            if keep:
                total = float(new_weights[i, keep].sum())
                for k in keep:
                    new_weights[i, k] += hand_weight * new_weights[i, k] / total
            else:
                # No surviving influence: park the weight on Hips in the
                # first slot, exactly as the validated fix3 script did.
                new_joints[i, 0] = hips_idx
                new_weights[i, 0] = hand_weight
            new_weights[i][is_arm[i]] = 0.0
            total = float(new_weights[i].sum())
            if total <= 0:
                raise ValueError(f"vertex {i} lost all skin weights during fix")
            new_weights[i] /= total
            fixed += 1
            moved += hand_weight

        write_accessor(gltf, data, bin_off, joints_idx, new_joints)
        write_accessor(gltf, data, bin_off, weights_idx, new_weights)
        report["primitives"].append({
            "verts": int(len(pos)), "candidates": int(len(candidates)),
            "fixed_verts": int(fixed), "arm_weight_moved": round(moved, 4),
        })
        report["candidates"] += int(len(candidates))
        report["fixed_verts"] += int(fixed)
        report["arm_weight_moved"] += moved
    report["arm_weight_moved"] = round(report["arm_weight_moved"], 4)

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
    print(f"skirt fix: candidates={report['candidates']} "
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
