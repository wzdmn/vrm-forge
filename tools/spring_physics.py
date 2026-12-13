#!/usr/bin/env python3
"""Spring-bone physics measured gate (0 Tripo credits).

Structural checks (spring counts, collider counts) cannot tell whether
the physics actually moves, settles, or clips -- a spring with zero
stiffness, a center that cancels inertia, or a misplaced collider all
pass structure and fail in the viewer.  This gate simulates the
exported VRM's spring bones with the same verlet update three-vrm
runs at runtime:

    nextTail = currentTail + (currentTail - prevTail) * (1 - drag)
             + restAxisWorld * stiffness * dt
             + gravityDir * gravityPower * dt
    nextTail = bonePos + normalize(nextTail - bonePos) * boneLength
    push out of colliders (sphere/capsule, minus hitRadius), renorm

Perturbation: 90 frames at 60 Hz of sinusoidal parent motion (head
yaw/pitch, hips roll/yaw/bob/sway, opposite-phase thigh swing like a
walk cycle so the skirt is tested against the legs), then 90 frames
of settle at rest.  Measured per spring:

* max tail displacement vs the rigid (physics-off) tail -- proves the
  spring is alive and inertia is not cancelled;
* residual displacement after settle -- proves it returns to rest;
* minimum collider clearance after the collision pass -- proves no
  residual penetration;
* overall max displacement -- proves no explosion.

Springs that set a center fail outright: a center makes the tail
follow the center bone and cancels the inertia this gate measures
(our pipeline never sets one; see spring_bones_gen.py).

Usage: python3 tools/spring_physics.py <character.vrm>
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from checkpoints import load_glb, node_local, quat_to_mat  # noqa: E402

DT = 1.0 / 60.0
PERTURB_FRAMES = 90
SETTLE_FRAMES = 90


# ---------------------------------------------------------------------------
# quaternion helpers (xyzw)
# ---------------------------------------------------------------------------

def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz])


def quat_axis_angle(axis, angle):
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    s = math.sin(angle / 2.0)
    return np.array([axis[0] * s, axis[1] * s, axis[2] * s,
                     math.cos(angle / 2.0)])


def quat_from_unit_vectors(a, b):
    """three.js Quaternion.setFromUnitVectors equivalent."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    r = float(a @ b) + 1.0
    if r < 1e-8:
        # opposite vectors: pick any orthogonal axis
        axis = (np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9
                else np.array([0.0, 1.0, 0.0]))
        axis = np.cross(a, axis)
        axis /= np.linalg.norm(axis)
        return np.array([axis[0], axis[1], axis[2], 0.0])
    q = np.array([a[1] * b[2] - a[2] * b[1],
                  a[2] * b[0] - a[0] * b[2],
                  a[0] * b[1] - a[1] * b[0], r])
    return q / np.linalg.norm(q)


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------

class SpringSim:
    def __init__(self, vrm_path):
        js, _buf = load_glb(vrm_path)
        self.js = js
        self.nodes = js["nodes"]
        self.parent = {}
        for i, n in enumerate(self.nodes):
            for c in n.get("children", []):
                self.parent[c] = i
        self.order = self._topo_order()
        self.rest_local = [node_local(n) for n in self.nodes]
        self.rest_quat = [np.array(n.get("rotation", [0, 0, 0, 1]),
                                   dtype=float) for n in self.nodes]
        self.rest_trans = [np.array(n.get("translation", [0, 0, 0]),
                                    dtype=float) for n in self.nodes]
        self.name_to_idx = {n.get("name", ""): i
                            for i, n in enumerate(self.nodes)}
        sb = js.get("extensions", {}).get("VRMC_springBone", {})
        self.springs = sb.get("springs", [])
        self.colliders = sb.get("colliders", [])
        self.groups = sb.get("colliderGroups", [])
        self.world = [np.eye(4) for _ in self.nodes]
        self._compute_worlds(self.rest_quat, self.rest_trans)
        self.joints = []  # per spring: list of joint state dicts
        for spring in self.springs:
            joints = []
            for j in spring.get("joints", []):
                node = j["node"]
                children = self.nodes[node].get("children", [])
                if children:
                    child_local = self.rest_trans[children[0]].copy()
                else:
                    # three-vrm fallback for a childless tip joint
                    t = self.rest_trans[node]
                    child_local = (t / np.linalg.norm(t) * 0.07
                                   if np.linalg.norm(t) > 0
                                   else np.array([0.0, 0.07, 0.0]))
                tail_world = (self.world[node][:3, :3] @ child_local
                              + self.world[node][:3, 3])
                joints.append({
                    "node": node,
                    "name": self.nodes[node].get("name", ""),
                    "stiffness": float(j.get("stiffness", 1.0)),
                    "gravity_power": float(j.get("gravityPower", 0.0)),
                    "gravity_dir": np.array(
                        j.get("gravityDir", [0, -1, 0]), dtype=float),
                    "drag": float(j.get("dragForce", 0.4)),
                    "hit_radius": float(j.get("hitRadius", 0.0)),
                    "bone_axis": child_local / np.linalg.norm(child_local),
                    "initial_local": self.rest_local[node].copy(),
                    "initial_quat": self.rest_quat[node].copy(),
                    "current_tail": tail_world.copy(),
                    "prev_tail": tail_world.copy(),
                    "quat": self.rest_quat[node].copy(),
                })
            self.joints.append(joints)

    def _topo_order(self):
        order, seen = [], set()

        def visit(i):
            if i in seen:
                return
            seen.add(i)
            if i in self.parent:
                visit(self.parent[i])
            order.append(i)

        for i in range(len(self.nodes)):
            visit(i)
        return order

    def _compute_worlds(self, quats, trans):
        for i in self.order:
            local = np.eye(4)
            local[:3, :3] = quat_to_mat(quats[i])
            local[:3, 3] = trans[i]
            if i in self.parent:
                self.world[i] = self.world[self.parent[i]] @ local
            else:
                self.world[i] = local

    def _collider_world(self, collider):
        """(kind, a, b, radius): sphere a=center; capsule a/b=endpoints."""
        shape = collider["shape"]
        m = self.world[collider["node"]]
        if "sphere" in shape:
            s = shape["sphere"]
            center = m[:3, :3] @ np.array(s["offset"], dtype=float) \
                + m[:3, 3]
            return "sphere", center, None, float(s["radius"])
        c = shape["capsule"]
        a = m[:3, :3] @ np.array(c["offset"], dtype=float) + m[:3, 3]
        b = m[:3, :3] @ np.array(c["tail"], dtype=float) + m[:3, 3]
        return "capsule", a, b, float(c["radius"])

    @staticmethod
    def _clearance(tail, kind, a, b, radius, hit_radius):
        """Signed clearance: <0 means penetrating by that much."""
        if kind == "sphere":
            d = tail - a
            dist = np.linalg.norm(d)
            normal = d / dist if dist > 1e-9 else np.array([0.0, 1.0, 0.0])
            return dist - radius - hit_radius, normal
        ab = b - a
        t = float(np.clip((tail - a) @ ab / (ab @ ab), 0.0, 1.0)) \
            if ab @ ab > 0 else 0.0
        closest = a + t * ab
        d = tail - closest
        dist = np.linalg.norm(d)
        normal = d / dist if dist > 1e-9 else np.array([0.0, 1.0, 0.0])
        return dist - radius - hit_radius, normal

    def _perturbation(self, frame):
        """Local quat/translation overrides for frame (None = rest)."""
        quats = list(self.rest_quat)
        trans = list(self.rest_trans)
        # spring bones keep their simulated rotation
        for joints in self.joints:
            for j in joints:
                quats[j["node"]] = j["quat"]
        if frame >= PERTURB_FRAMES:
            return quats, trans
        t = frame * DT
        w1 = 2 * math.pi * 1.0
        w08 = 2 * math.pi * 0.8

        def rotate(name, axis, angle):
            idx = self.name_to_idx.get(name)
            if idx is not None:
                quats[idx] = quat_mul(quat_axis_angle(axis, angle),
                                      quats[idx])

        # head shake/nod (hair inertia)
        rotate("mixamorig:Head", [0, 1, 0], 0.14 * math.sin(w1 * t))
        rotate("mixamorig:Head", [1, 0, 0],
               0.08 * math.sin(w1 * t + math.pi / 2))
        # hips sway/roll/bob (skirt inertia)
        rotate("mixamorig:Hips", [0, 0, 1], 0.06 * math.sin(w08 * t))
        rotate("mixamorig:Hips", [0, 1, 0], 0.05 * math.sin(w08 * t + 1.0))
        rotate("mixamorig:Hips", [1, 0, 0], 0.10 * math.sin(w08 * t + 2.0))
        hips = self.name_to_idx.get("mixamorig:Hips")
        if hips is not None:
            trans[hips] = self.rest_trans[hips] + np.array([
                0.015 * math.sin(w08 * t),
                0.010 * math.sin(2 * w08 * t),
                0.0])
        # walk-like thigh swing, opposite phase (skirt vs legs)
        rotate("mixamorig:LeftUpLeg", [1, 0, 0], 0.45 * math.sin(w08 * t))
        rotate("mixamorig:RightUpLeg", [1, 0, 0],
               0.45 * math.sin(w08 * t + math.pi))
        return quats, trans

    def run(self):
        """Simulate perturb+settle; return per-spring metrics."""
        metrics = []
        for spring in self.springs:
            metrics.append({
                "name": spring.get("name", "?"),
                "center": spring.get("center"),
                "max_disp": 0.0,
                "max_disp_overall": 0.0,
                "residual_disp": 0.0,
                "min_clearance": float("inf"),
            })
        group_colliders = []
        for spring in self.springs:
            colliders = []
            for gi in spring.get("colliderGroups", []):
                for ci in self.groups[gi].get("colliders", []):
                    colliders.append(self.colliders[ci])
            group_colliders.append(colliders)

        total = PERTURB_FRAMES + SETTLE_FRAMES
        for frame in range(total):
            quats, trans = self._perturbation(frame)
            self._compute_worlds(quats, trans)
            for si, joints in enumerate(self.joints):
                colliders = [self._collider_world(c)
                             for c in group_colliders[si]]
                for j in joints:
                    node = j["node"]
                    parent_world = (self.world[self.parent[node]]
                                    if node in self.parent else np.eye(4))
                    bone_pos = self.world[node][:3, 3].copy()
                    # rest tail direction given current parent orientation
                    axis_world = parent_world[:3, :3] @ (
                        j["initial_local"][:3, :3] @ j["bone_axis"])
                    axis_world /= np.linalg.norm(axis_world)
                    # bone length from child rest position
                    children = self.nodes[node].get("children", [])
                    if children:
                        child_pos = self.world[children[0]][:3, 3]
                        bone_len = float(np.linalg.norm(child_pos - bone_pos))
                    else:
                        bone_len = 0.07
                    rigid_tail = bone_pos + axis_world * bone_len

                    next_tail = (
                        j["current_tail"]
                        + (j["current_tail"] - j["prev_tail"])
                        * (1.0 - j["drag"])
                        + axis_world * j["stiffness"] * DT
                        + j["gravity_dir"] * j["gravity_power"] * DT)
                    d = next_tail - bone_pos
                    next_tail = bone_pos + d / np.linalg.norm(d) * bone_len
                    # collision pass (three-vrm order)
                    for kind, a, b, radius in colliders:
                        clearance, normal = self._clearance(
                            next_tail, kind, a, b, radius, j["hit_radius"])
                        if clearance < 0:
                            next_tail = next_tail - normal * clearance
                            d = next_tail - bone_pos
                            next_tail = (bone_pos
                                         + d / np.linalg.norm(d) * bone_len)
                    # residual clearance after the pass
                    for kind, a, b, radius in colliders:
                        clearance, _n = self._clearance(
                            next_tail, kind, a, b, radius, j["hit_radius"])
                        metrics[si]["min_clearance"] = min(
                            metrics[si]["min_clearance"], float(clearance))
                    j["prev_tail"] = j["current_tail"]
                    j["current_tail"] = next_tail
                    # derive bone rotation like three-vrm, refresh world
                    inv = np.linalg.inv(parent_world @ j["initial_local"])
                    local_dir = inv[:3, :3] @ next_tail + inv[:3, 3]
                    j["quat"] = quat_mul(
                        quat_from_unit_vectors(j["bone_axis"], local_dir),
                        j["initial_quat"])
                    local = np.eye(4)
                    local[:3, :3] = quat_to_mat(j["quat"])
                    local[:3, 3] = self.rest_trans[node]
                    self.world[node] = parent_world @ local

                    disp = float(np.linalg.norm(next_tail - rigid_tail))
                    if frame < PERTURB_FRAMES:
                        metrics[si]["max_disp"] = max(
                            metrics[si]["max_disp"], disp)
                    metrics[si]["max_disp_overall"] = max(
                        metrics[si]["max_disp_overall"], disp)
                    if frame == total - 1:
                        metrics[si]["residual_disp"] = max(
                            metrics[si]["residual_disp"], disp)
        for m in metrics:
            for k in ("max_disp", "max_disp_overall", "residual_disp",
                      "min_clearance"):
                m[k] = round(float(m[k]), 4)
        return metrics


def physics_metrics(vrm_path):
    """Aggregate gate metrics: hair vs skirt springs."""
    sim = SpringSim(vrm_path)
    per_spring = sim.run()
    hair = [m for m in per_spring if not m["name"].startswith("Skirt")]
    skirt = [m for m in per_spring if m["name"].startswith("Skirt")]

    def agg(group):
        if not group:
            return None
        return {
            "springs": len(group),
            "min_max_disp": min(m["max_disp"] for m in group),
            "max_max_disp": max(m["max_disp"] for m in group),
            "max_residual": max(m["residual_disp"] for m in group),
            "min_clearance": min(m["min_clearance"] for m in group),
            "max_disp_overall": max(m["max_disp_overall"] for m in group),
        }

    return {
        "per_spring": per_spring,
        "hair": agg(hair),
        "skirt": agg(skirt),
        "centers_set": [m["name"] for m in per_spring
                        if m["center"] is not None],
        "finite": all(math.isfinite(m["max_disp_overall"])
                      for m in per_spring),
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: spring_physics.py <character.vrm>")
        raise SystemExit(2)
    result = physics_metrics(sys.argv[1])
    print(json.dumps(result, ensure_ascii=False, indent=2))
