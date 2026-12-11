#!/usr/bin/env python3
"""Head/body assembly validation (0 credits): landmark-fit scale+translate the
head model onto the body model, cut the head torso (keep tails), delete the
body's detached tails (color + proximity to the head's tails), stitch the neck
interface, write assembled.glb + assembly_report.json.

Usage (run in mvp/work/head-body/):
  python3 assemble.py [--s 0.6852] [--tx 0.0047] [--ty 0.4044] [--tz 0.0009]
                      [--cut-y 0.06] [--tail-y-min -0.05] [--prox 0.04]
                      [--out assembled.glb]

Rules (from probe_align/probe2/probe3, 2026-12-11):
- scale/translate from overlap-zone landmark fit: Z-width ratios median 0.685,
  tx/tz from cross-section centroids, ty from shared source-y mapping.
- head: keep tri if centroid Y >= cut_y (unscaled) OR (hair>=2/3 AND connected
  to the head's above-cut hair by a <=5 mm flood fill). The flood fill keeps
  the tails (they grow from the head hair) but drops lavender fold highlights
  on the shirt/skirt, which are disconnected islands. Everything else below
  the cut is duplicated torso.
- body: delete tri if hair>=2/3 AND centroid Y >= tail_y_min AND within `prox`
  of a transformed head hair-tri centroid (the head's tails are the template
  for what "tail" means; this protects shoes/soles + skirt highlights, which
  are also lavender in texture but far from any head tail) AND free-hanging:
  no non-tail body vertex within `free_hang` (on-torso tail patches are kept
  because Tripo does not model the torso surface under the tails -- deleting
  them leaves holes; the head's tails drape over the same places).
- neck seam: head cut ring (unscaled Y 0.06..0.09) transforms to Y 0.445..0.466,
  body neck top is Y 0.50 -> ~0.04 overlap; seam gap measured by KD-tree.
"""
import argparse, io, json, struct, sys
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

sys.path.insert(0, ".")
from gltf_util import load

HEAD = "head-gen/model.glb"
BODY = "body-gen/model.glb"


def tri_hair_frac(cls, tris):
    tcls = cls[tris]
    return np.array([np.mean([c == "hair" for c in t]) for t in tcls])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--s", type=float, default=0.6852)
    ap.add_argument("--tx", type=float, default=0.0047)
    ap.add_argument("--ty", type=float, default=0.4044)
    ap.add_argument("--tz", type=float, default=0.0009)
    ap.add_argument("--cut-y", type=float, default=0.06)
    ap.add_argument("--tail-y-min", type=float, default=-0.05)
    ap.add_argument("--prox", type=float, default=0.04)
    ap.add_argument("--free-hang", type=float, default=0.01,
                    help="delete a body tail tri only if the nearest non-tail "
                    "body vertex is FARTHER than this (m): free-hanging tail. "
                    "On-torso tail patches are kept (they are the only surface "
                    "there; Tripo does not model the torso under the tails)")
    ap.add_argument("--tail-step", type=float, default=0.005,
                    help="flood-fill step (m) for head below-cut hair connectivity")
    ap.add_argument("--no-head-bow", action="store_true",
                    help="drop the head model's bow (hair tris in the collar box); "
                    "the body model provides the single bow, otherwise the two "
                    "bows double and the head's loops stick out at the back "
                    "of the neck")
    ap.add_argument("--out", default="assembled.glb")
    args = ap.parse_args()
    s, t = args.s, np.array([args.tx, args.ty, args.tz])
    print(f"params: s={s} t={t.tolist()} cut_y={args.cut_y} "
          f"tail_y_min={args.tail_y_min} prox={args.prox} "
          f"free_hang={args.free_hang} tail_step={args.tail_step}")

    # ---------- load ----------
    hjs, hbin, hp, hn, huv, hidx, hcls, htex = load(HEAD)
    bjs, bbin, bp, bn, buv, bidx, bcls, btex = load(BODY)
    htris = hidx.reshape(-1, 3)
    btris = bidx.reshape(-1, 3)
    hpos_c = hp[htris].mean(axis=1)
    bpos_c = bp[btris].mean(axis=1)
    hhair = tri_hair_frac(hcls, htris)
    bhair = tri_hair_frac(bcls, btris)
    print(f"HEAD tris={len(htris)} hair>=2/3={int((hhair >= 2/3 - 1e-9).sum())}")
    print(f"BODY tris={len(btris)} hair>=2/3={int((bhair >= 2/3 - 1e-9).sum())}")

    # ---------- diagnostics: collar ribbon box (is the blue bow hair-colored?) ----------
    # collar front-center box, both models, in their own coords
    for tag, pos, cls, ylo, yhi in [
            ("HEAD collar", hp, hcls, 0.04, 0.16),
            ("BODY collar", bp, bcls, 0.42, 0.50)]:
        sel = (pos[:, 1] > ylo) & (pos[:, 1] < yhi) & (pos[:, 0] > 0.05) & \
              (np.abs(pos[:, 2]) < 0.06)
        if sel.sum():
            c, n = np.unique(cls[sel], return_counts=True)
            print(f"  {tag} front-center box: n={sel.sum()} mix={dict(zip(c.tolist(), n.tolist()))}")

    # ---------- head: torso cut, keep CONNECTED tails ----------
    # Flood fill from above-cut hair: a below-cut hair tri is kept only if it
    # chains back to the head hair in <=tail_step hops (tails do; shirt/skirt
    # fold highlights are disconnected islands and are dropped).
    above_hair = np.where((hpos_c[:, 1] >= args.cut_y) &
                          (hhair >= 2/3 - 1e-9))[0]
    below_hair = np.where((hpos_c[:, 1] < args.cut_y) &
                          (hhair >= 2/3 - 1e-9))[0]
    btree = cKDTree(hpos_c[below_hair])
    atree = cKDTree(hpos_c[above_hair])
    d_seed, _ = atree.query(hpos_c[below_hair], k=1)
    reached = d_seed < args.tail_step
    for _ in range(200):
        fr = np.where(reached)[0]
        if len(fr) == 0:
            break
        hits = btree.query_ball_point(hpos_c[below_hair][fr],
                                      r=args.tail_step)
        new = np.zeros(len(below_hair), dtype=bool)
        for h in hits:
            new[h] = True
        new |= reached
        if new.sum() == reached.sum():
            break
        reached = new
    kept_below = np.zeros(len(htris), dtype=bool)
    kept_below[below_hair[reached]] = True
    hkeep = (hpos_c[:, 1] >= args.cut_y) | kept_below
    print(f"HEAD keep {int(hkeep.sum())} / {len(htris)} tris "
          f"(cut torso {int((~hkeep).sum())}, below-cut hair total "
          f"{len(below_hair)}, kept connected {int(reached.sum())}, "
          f"dropped islands {int((~reached).sum())})")
    if args.no_head_bow:
        # collar bow box (head coords): the bow is dark blue = hair-classified;
        # neck/chin in the same box are skin and are unaffected.
        bow = (hhair >= 2/3 - 1e-9) & (hpos_c[:, 1] > 0.0) & \
              (hpos_c[:, 1] < 0.16) & (hpos_c[:, 0] > 0.04) & \
              (np.abs(hpos_c[:, 2]) < 0.12)
        print(f"  dropping head bow tris in collar box: {int(bow.sum())}")
        hkeep &= ~bow

    # ---------- body: delete tails by color + proximity to head tails ----------
    # KD-tree of transformed head hair-tri centroids
    hhair_tri = hhair >= 2/3 - 1e-9
    hhair_pos_t = hpos_c[hhair_tri] * s + t
    tree = cKDTree(hhair_pos_t)
    bhair_tri = bhair >= 2/3 - 1e-9
    cand = np.where(bhair_tri & (bpos_c[:, 1] >= args.tail_y_min))[0]
    d, _ = tree.query(bpos_c[cand], k=1)
    near_head = cand[d < args.prox]
    # free-hanging test: delete only tail tris hanging in the air (no non-tail
    # body vertex nearby). On-torso tail patches are kept: Tripo does not model
    # the torso surface under the tails, so deleting them leaves holes; the
    # head's tails drape over the same places and hide them.
    nontail_verts = np.unique(btris[bhair < 2/3 - 1e-9])
    stree = cKDTree(bp[nontail_verts])
    ds, _ = stree.query(bpos_c[near_head], k=1)
    del_idx = near_head[ds > args.free_hang]
    keep_ontorso = near_head[ds <= args.free_hang]
    bdel = np.zeros(len(btris), dtype=bool)
    bdel[del_idx] = True
    print(f"BODY delete {int(bdel.sum())} tris (candidates Y>={args.tail_y_min}: "
          f"{len(cand)}; within {args.prox} m of head tails: {len(near_head)}; "
          f"of those, on-torso (non-tail vertex within "
          f"{args.free_hang*1000:.0f} mm, kept as surface): {len(keep_ontorso)}; "
          f"hair tris kept (far from head tails): "
          f"{int((bhair_tri & ~bdel).sum())})")
    # where are the kept hair tris? (should be shoes + stragglers, low Y)
    kept_hair = bhair_tri & ~bdel
    if kept_hair.sum():
        p = bpos_c[kept_hair]
        print(f"  kept body hair tris: {int(kept_hair.sum())} "
              f"Y {p[:,1].min():.3f}..{p[:,1].max():.3f} "
              f"Y>=0: {int((p[:,1] >= 0).sum())} (leftover tail fragments if >0)")
    bkeep = ~bdel
    print(f"BODY keep {int(bkeep.sum())} / {len(btris)} tris")

    # ---------- seam metrics (before writing) ----------
    hp_t = hp * s + t
    # head cut-ring verts: kept head verts, unscaled Y in [cut_y, cut_y+0.03], non-hair
    hring = np.where((hp[:, 1] >= args.cut_y) & (hp[:, 1] < args.cut_y + 0.03)
                     & (hcls != "hair"))[0]
    # only verts actually used by kept tris
    used_h = np.unique(htris[hkeep])
    hring = hring[np.isin(hring, used_h)]
    btree = cKDTree(bp[np.unique(btris[bkeep])])
    d_ring, _ = btree.query(hp_t[hring], k=1)
    print(f"SEAM head cut-ring -> nearest kept body vert: n={len(hring)} "
          f"median={np.median(d_ring):.4f} p90={np.percentile(d_ring, 90):.4f} "
          f"max={d_ring.max():.4f}")
    # body neck-top verts -> nearest kept head vert
    htree = cKDTree(hp_t[used_h])
    btop = np.where(bp[:, 1] > 0.48)[0]
    used_b = np.unique(btris[bkeep])
    btop = btop[np.isin(btop, used_b)]
    d_top, _ = htree.query(bp[btop], k=1)
    print(f"SEAM body neck-top -> nearest kept head vert: n={len(btop)} "
          f"median={np.median(d_top):.4f} p90={np.percentile(d_top, 90):.4f} "
          f"max={d_top.max():.4f}")
    # back alignment check: min-X (back surface) at matched heights
    for ylo, yhi, tag in [(0.30, 0.40, "assembled Y 0.30-0.40 (chest)")]:
        hb = hp_t[(hp_t[:, 1] > ylo) & (hp_t[:, 1] < yhi)]
        bb = bp[(bp[:, 1] > ylo) & (bp[:, 1] < yhi)]
        print(f"  BACK-CHECK {tag}: head minX={hb[:,0].min():.3f} "
              f"body minX={bb[:,0].min():.3f} diff={hb[:,0].min()-bb[:,0].min():+.3f}")

    # ---------- build assembled GLB ----------
    new_gltf = json.loads(json.dumps(hjs))
    new_bin = bytearray(hbin)

    def add_accessor(arr, comp_type, type_str):
        while len(new_bin) % 4:
            new_bin.append(0)
        offset = len(new_bin)
        b = arr.tobytes()
        new_bin.extend(b)
        while len(new_bin) % 4:
            new_bin.append(0)
        bv_idx = len(new_gltf["bufferViews"])
        new_gltf["bufferViews"].append(
            {"buffer": 0, "byteOffset": offset, "byteLength": len(b)})
        acc_idx = len(new_gltf["accessors"])
        mn = mx = None
        if arr.size and arr.ndim == 2 and arr.dtype == np.float32:
            mn = arr.min(axis=0).tolist()
            mx = arr.max(axis=0).tolist()
        acc = {"bufferView": bv_idx, "componentType": comp_type,
               "count": int(arr.shape[0]), "type": type_str}
        if mn is not None:
            acc["min"] = mn
            acc["max"] = mx
        new_gltf["accessors"].append(acc)
        return acc_idx

    def subset_part(pos, nrm, uv, tris, keep_mask, transform=None):
        tri_idx = np.where(keep_mask)[0]
        tri_verts = tris[tri_idx]
        uniq, inverse = np.unique(tri_verts, return_inverse=True)
        new_idx = inverse.reshape(-1, 3).astype(np.uint32)
        p = pos[uniq].astype(np.float64)
        if transform is not None:
            p = p * transform[0] + transform[1]
        p = p.astype(np.float32)
        n = nrm[uniq].astype(np.float32)
        u = uv[uniq].astype(np.float32)
        pa = add_accessor(p, 5126, "VEC3")
        na = add_accessor(n, 5126, "VEC3")
        ta = add_accessor(u, 5126, "VEC2")
        ia = add_accessor(new_idx.reshape(-1), 5125, "SCALAR")
        return {"attributes": {"POSITION": pa, "NORMAL": na, "TEXCOORD_0": ta},
                "indices": ia, "mode": 4}, len(uniq), len(tri_idx)

    head_prim, hverts, htris_n = subset_part(
        hp, hn, huv, htris, hkeep, transform=(s, t))
    head_prim["material"] = 0
    print(f"HEAD part: {hverts} verts, {htris_n} tris")

    # body images/textures/material: copy all 3 images + textures + material
    img_map, tex_map = {}, {}
    for i, im in enumerate(bjs["images"]):
        bv = bjs["bufferViews"][im["bufferView"]]
        raw = bbin[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
        while len(new_bin) % 4:
            new_bin.append(0)
        offset = len(new_bin)
        new_bin.extend(raw)
        while len(new_bin) % 4:
            new_bin.append(0)
        bv_idx = len(new_gltf["bufferViews"])
        new_gltf["bufferViews"].append(
            {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)})
        img_map[i] = len(new_gltf["images"])
        new_im = dict(im)
        new_im["bufferView"] = bv_idx
        new_gltf["images"].append(new_im)
    for i, tx_ in enumerate(bjs["textures"]):
        tex_map[i] = len(new_gltf["textures"])
        new_gltf["textures"].append({"source": img_map[tx_["source"]]})
    bmat = json.loads(json.dumps(bjs["materials"][0]))
    bmat["pbrMetallicRoughness"]["baseColorTexture"]["index"] = \
        tex_map[bmat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    bmat["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"] = \
        tex_map[bmat["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"]]
    bmat["normalTexture"]["index"] = tex_map[bmat["normalTexture"]["index"]]
    new_gltf["materials"].append(bmat)
    body_mat_idx = len(new_gltf["materials"]) - 1

    body_prim, bverts, btris_n = subset_part(bp, bn, buv, btris, bkeep)
    body_prim["material"] = body_mat_idx
    print(f"BODY part: {bverts} verts, {btris_n} tris")

    new_gltf["meshes"] = [
        {"name": "head", "primitives": [head_prim]},
        {"name": "body", "primitives": [body_prim]},
    ]
    new_gltf["nodes"] = [
        {"name": "head", "mesh": 0},
        {"name": "body", "mesh": 1},
    ]
    new_gltf["scenes"] = [{"nodes": [0, 1]}]
    new_gltf["buffers"] = [{"byteLength": len(new_bin)}]
    # drop skins/animations if any (raw Tripo GLBs have none)
    new_gltf.pop("skins", None)
    new_gltf.pop("animations", None)

    jbytes = json.dumps(new_gltf, separators=(",", ":")).encode("utf-8")
    while len(jbytes) % 4:
        jbytes += b" "
    header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jbytes) + 8 + len(new_bin))
    jchunk = struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
    bchunk = struct.pack("<II", len(new_bin), 0x004E4942) + bytes(new_bin)
    with open(args.out, "wb") as f:
        f.write(header + jchunk + bchunk)
    print(f"wrote {args.out}: {len(header + jchunk + bchunk)} bytes")

    report = {
        "params": {"s": s, "tx": float(t[0]), "ty": float(t[1]), "tz": float(t[2]),
                   "cut_y": args.cut_y, "tail_y_min": args.tail_y_min,
                   "prox": args.prox, "free_hang": args.free_hang,
                   "tail_step": args.tail_step},
        "head": {"tris_in": len(htris), "tris_kept": int(hkeep.sum()),
                 "verts_kept": hverts},
        "head_tail_floodfill": {"below_cut_hair": int(len(below_hair)),
                                "kept_connected": int(reached.sum()),
                                "dropped_islands": int((~reached).sum())},
        "body": {"tris_in": len(btris), "tris_kept": int(bkeep.sum()),
                 "tris_deleted_tails": int(bdel.sum()),
                 "tail_tris_kept_on_torso": int(len(keep_ontorso)),
                 "hair_tris_kept": int(kept_hair.sum()),
                 "verts_kept": bverts},
        "seam": {"head_ring_to_body_median": float(np.median(d_ring)),
                 "head_ring_to_body_p90": float(np.percentile(d_ring, 90)),
                 "head_ring_to_body_max": float(d_ring.max()),
                 "body_top_to_head_median": float(np.median(d_top)),
                 "body_top_to_head_p90": float(np.percentile(d_top, 90)),
                 "body_top_to_head_max": float(d_top.max())},
        "output": args.out,
    }
    with open("assembly_report.json", "w") as f:
        json.dump(report, f, indent=1)
    print("report: assembly_report.json")


if __name__ == "__main__":
    main()
