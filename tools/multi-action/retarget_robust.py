#!/usr/bin/env python3
"""Robust Tripo retarget: checkpoint task_id immediately, curl download with resume.
Usage: retarget_robust.py <rig_task_id> <outdir> <animation>
Same API as tripo_retarget.py but the download does not die on IncompleteRead
(single urllib read truncated ~2.8MB files) and the task_id is checkpointed
the moment it is returned, so a download failure never loses the task.
"""
import json, os, subprocess, sys, time, urllib.request
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://openapi.tripo3d.com/v3"
ALLOWED = ["openapi.tripo3d.com"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


def opener():
    return urllib.request.build_opener(NoRedirect())


def get(path):
    req = urllib.request.Request(BASE + path, method="GET")
    add_surrogate_to_request(req, "custom.tripo", allowed_hosts=ALLOWED)
    with opener().open(req, timeout=60) as r:
        return read_json_response(r)


def post_json(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    add_surrogate_to_request(req, "custom.tripo", allowed_hosts=ALLOWED)
    with opener().open(req, timeout=60) as r:
        return read_json_response(r)


def main():
    rig_task, outdir, anim = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(outdir, exist_ok=True)
    ckpt = os.path.join(outdir, "checkpoint.json")
    log = {"rig_task_id": rig_task, "animation": anim,
           "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    log["balance_before"] = get("/account/balance")
    print("balance_before:", json.dumps(log["balance_before"], ensure_ascii=False))
    ret = post_json("/animations/retarget",
                    {"input": rig_task, "animation": anim, "out_format": "glb"})
    log["retarget"] = ret
    print("retarget:", json.dumps(ret, ensure_ascii=False))
    if ret.get("code") != 0:
        json.dump(log, open(os.path.join(outdir, "retarget-result.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=2)
        return 1
    task_id = ret["data"]["task_id"]
    log["task_id"] = task_id
    json.dump(log, open(ckpt, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("checkpointed task_id:", task_id, flush=True)
    t0 = time.time()
    task = None
    status = ""
    for i in range(60):
        time.sleep(20)
        task = get(f"/tasks/{task_id}")
        status = task.get("data", {}).get("status", "")
        print(f"poll {i+1}: {status} elapsed {int(time.time()-t0)}s", flush=True)
        if status in ("success", "failed", "banned", "expired", "cancelled", "unknown"):
            break
    log["task_final"] = task
    log["elapsed_seconds"] = int(time.time() - t0)
    log["status"] = status
    log["balance_after"] = get("/account/balance")
    print("balance_after:", json.dumps(log["balance_after"], ensure_ascii=False))
    if status == "success":
        out = task["data"].get("output", {})
        log["output"] = out
        urls = out.get("model_urls") or ([out.get("model_url")] if out.get("model_url") else [])
        log["model_urls"] = urls
        for j, u in enumerate(urls):
            p = os.path.join(outdir, f"{task_id}-{j}.glb")
            r = subprocess.run(["curl", "-sL", "-C", "-", "--retry", "3",
                                "-o", p, u], capture_output=True, text=True)
            if r.returncode != 0:
                print("curl failed:", r.stderr[:500])
                json.dump(log, open(os.path.join(outdir, "retarget-result.json"),
                                    "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                return 1
            size = os.path.getsize(p)
            log.setdefault("downloaded", []).append({"path": p, "bytes": size})
            print("downloaded:", p, size)
    json.dump(log, open(os.path.join(outdir, "retarget-result.json"), "w",
                        encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0 if status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
