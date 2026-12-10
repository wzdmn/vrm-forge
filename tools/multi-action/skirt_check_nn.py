"""Skirt check (nearest-neighbour variant) for the segmented spring VRM.

Self-contained copy of the skinned-position math from
mvp/work/mtoon/skirt_check_mtoon.py (its module-level code assumes equal
vertex counts, so it cannot be imported for the segmented VRM).

Compares skinned rest positions of a candidate VRM against the fixed GLB
reference. The segmented VRM has more verts (12,576) than the GLB (11,708)
because segmentation duplicates boundary verts, so the comparison is
nearest-neighbour: each GLB skirt vert must have a VRM vert at ~0 distance.
Red lines (from fix3 diag3): skirt-band mean displacement <= 0.003,
radius mean/max ~0.109/0.142.
"""
import json, struct
import numpy as np

def load_glb(path):
    with open(path, 'rb') as f:
        data = f.read()
    clen, _ = struct.unpack('<II', data[12:20])
    js = json.loads(data[20:20 + clen])
    off = 20 + clen
    blen, _ = struct.unpack('<II', data[off:off + 8])
    return js, data[off + 8:off + 8 + blen]

COMP = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}

def accessor(js, buf, idx):
    a = js['accessors'][idx]
    bv = js['bufferViews'][a['bufferView']]
    comp, size = COMP[a['componentType']]
    n = NCOMP[a['type']]
    stride = bv.get('byteStride', size * n)
    start = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    out = np.empty((a['count'], n), dtype=np.float64)
    for i in range(a['count']):
        out[i] = struct.unpack_from('<' + comp * n, buf, start + i * stride)
    return out

def quat_to_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)]])

def node_local(node):
    if 'matrix' in node:
        return np.array(node['matrix'], dtype=float).reshape(4, 4).T
    M = np.eye(4)
    M[:3, :3] = quat_to_mat(node.get('rotation', [0, 0, 0, 1]))
    M[:3, 3] = node.get('translation', [0, 0, 0])
    s = node.get('scale', [1, 1, 1])
    M[:3, :3] = M[:3, :3] @ np.diag(s)
    return M

def skinned_positions(path):
    """Linear-blend-skinned rest pose for ALL primitives (segmentation splits
    the mesh into several primitives; concatenate them)."""
    js, buf = load_glb(path)
    nodes = js['nodes']
    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get('children', []):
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
    skin = js['skins'][0]
    ibm = accessor(js, buf, skin['inverseBindMatrices']).reshape(-1, 4, 4)
    ibm = np.transpose(ibm, (0, 2, 1))
    joint_nodes = skin['joints']
    world_arr = np.array([world[j] for j in joint_nodes])
    all_pos, all_skin, all_j, all_w = [], [], [], []
    for prim in js['meshes'][0]['primitives']:
        pos = accessor(js, buf, prim['attributes']['POSITION'])
        joints = accessor(js, buf, prim['attributes']['JOINTS_0']).astype(int)
        weights = accessor(js, buf, prim['attributes']['WEIGHTS_0'])
        n = len(pos)
        out = np.zeros((n, 3))
        for k in range(4):
            j = joints[:, k]
            w = weights[:, k]
            m = np.einsum('nij,njk->nik', world_arr[j], ibm[j])
            p = np.einsum('nij,nj->ni', m[:, :3, :3], pos) + m[:, :3, 3]
            out += (w[:, None] * p)
        all_pos.append(pos); all_skin.append(out)
        all_j.append(joints); all_w.append(weights)
    return (np.concatenate(all_skin), np.concatenate(all_pos),
            np.concatenate(all_j), np.concatenate(all_w),
            [nodes[j].get('name', '') for j in joint_nodes],
            world_arr)  # joint world matrices (for facing detection)

GLB = '/home/hatch/workspace/charakuru-study/mvp/data/models/char-run-01-rigged-fixed.glb'
DEFAULT_VRM = '/home/hatch/workspace/charakuru-study/mvp/data/models/char-run-01.vrm'
SPRING_VRM = '/home/hatch/workspace/charakuru-study/mvp/work/segmentation/segmented-spring.vrm'

gp_skin, gp, gj, gw, gjn, _gw = skinned_positions(GLB)
r = np.sqrt(gp[:, 0]**2 + gp[:, 2]**2)
hip_names = {'mixamorig:Hips', 'mixamorig:LeftUpLeg', 'mixamorig:RightUpLeg'}
def main_joint(i):
    return gjn[gj[i][int(np.argmax(gw[i]))]]
skirt = np.array([(gp[i, 1] > 0.38) and (gp[i, 1] < 0.60) and (r[i] > 0.07)
                  and (main_joint(i) in hip_names) for i in range(len(gp))])
print(f"GLB skirt verts: n={skirt.sum()}")
gr = np.sqrt(gp_skin[skirt, 0]**2 + gp_skin[skirt, 2]**2)
print(f"GLB skirt radius mean/max: {gr.mean():.3f}/{gr.max():.3f}")

def nn_stats(ref_pos, cand_pos, mask):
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

def to_glb_frame(p):
    """Rotate skinned positions +90 deg about Y: (x,y,z) -> (z,y,-x)."""
    return np.stack([p[:, 2], p[:, 1], -p[:, 0]], axis=1)

for label, path in (('current default v2', DEFAULT_VRM), ('spring VRM', SPRING_VRM)):
    cp_skin, cp, cj, cw, cjn, world_arr = skinned_positions(path)
    # Facing detection: the Head joint's world +Y axis tilts toward the face.
    # Arm-fixed VRMs face +Z (rotate back into the GLB frame before matching);
    # older VRMs / the GLB face +X (no rotation). Without this, an arm-fixed
    # VRM false-fails at ~0.028 because NN matches the wrong verts.
    hi = cjn.index('mixamorig:Head')
    hy = world_arr[hi][:3, 1]
    note = ''
    if abs(hy[2]) > abs(hy[0]) and hy[2] > 0:
        cp_skin = to_glb_frame(cp_skin)
        note = ' [faces +Z, rotated into GLB frame]'
    d, nn_idx = nn_stats(gp_skin, cp_skin, skirt)
    rr = np.sqrt(cp_skin[nn_idx, 0]**2 + cp_skin[nn_idx, 2]**2)
    verdict = 'PASS' if d.mean() <= 0.003 else 'FAIL (red line 0.003)'
    print(f"{label}{note}: verts={len(cp)} skirt mean disp {d.mean():.4f} max {d.max():.4f} | "
          f"radius mean/max {rr.mean():.3f}/{rr.max():.3f} | {verdict}")
print("DONE")
