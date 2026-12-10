#!/usr/bin/env python3
"""Tripo rig-check + rig for the kit (reads TRIPO_API_KEY from the environment). Usage: tripo_rig.py <model_task_id> <outdir> [--do-rig]
rig-check is free. Rig is paid; only run with --do-rig.
"""
import json, os, sys, time, urllib.request
BASE = "https://openapi.tripo3d.com/v3"
ALLOWED = ["openapi.tripo3d.com"]
def _api_key():
    key = os.environ.get("TRIPO_API_KEY", "").strip()
    if not key:
        print("缺少 TRIPO_API_KEY：请先在 Tripo 国内站 developers.tripo3d.com 注册并创建 API Key，"
              "再 export TRIPO_API_KEY=...（不要把 Key 写进文件或提交到仓库）", file=sys.stderr)
        raise SystemExit(2)
    return key

def _auth(req):
    req.add_header("Authorization", "Bearer " + _api_key())

def read_json_response(resp):
    return json.load(resp)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")
def opener(): return urllib.request.build_opener(NoRedirect())
def get(path):
    req = urllib.request.Request(BASE+path, method="GET")
    _auth(req)
    with opener().open(req, timeout=60) as r: return read_json_response(r)
def post_json(path, payload):
    data=json.dumps(payload).encode()
    req=urllib.request.Request(BASE+path, data=data, method="POST")
    req.add_header("Content-Type","application/json")
    _auth(req)
    with opener().open(req, timeout=60) as r: return read_json_response(r)
def poll(task_id, label):
    t0=time.time()
    for i in range(60):
        time.sleep(20)
        task=get(f"/tasks/{task_id}")
        st=task.get("data",{}).get("status","")
        print(f"{label} poll {i+1}: {st} elapsed {int(time.time()-t0)}s", flush=True)
        if st in ("success","failed","banned","expired","cancelled","unknown"):
            return task, int(time.time()-t0)
    return task, int(time.time()-t0)

def main():
    if len(sys.argv)<3:
        print("usage: tripo_rig.py <model_task_id> <outdir> [--do-rig]"); return 2
    model_task, outdir = sys.argv[1], sys.argv[2]
    do_rig = "--do-rig" in sys.argv
    os.makedirs(outdir, exist_ok=True)
    log={"model_task_id": model_task, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    log["balance_before"]=get("/account/balance")
    print("balance_before:", json.dumps(log["balance_before"], ensure_ascii=False))
    check=post_json("/animations/rig-check", {"input": model_task})
    log["rig_check"]=check
    print("rig_check:", json.dumps(check, ensure_ascii=False))
    if not do_rig:
        json.dump(log, open(os.path.join(outdir,"rig-check.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
        return 0
    # rig: use v3.0-20260909 per official quick start, biped, spec mixamo for Unity/Unreal compat
    rig_type = check.get("data",{}).get("rig_type") or "biped"
    rig=post_json("/animations/rig", {"input": model_task, "model": "v3.0-20260909", "rig_type": rig_type, "spec": "mixamo", "out_format": "glb"})
    log["rig"]=rig
    print("rig:", json.dumps(rig, ensure_ascii=False))
    rig_task=rig["data"]["task_id"]
    log["rig_task_id"]=rig_task
    task, elapsed = poll(rig_task, "rig")
    log["rig_task_final"]=task; log["rig_elapsed_seconds"]=elapsed
    log["balance_after"]=get("/account/balance")
    print("balance_after:", json.dumps(log["balance_after"], ensure_ascii=False))
    if task.get("data",{}).get("status")=="success":
        out=task["data"].get("output",{})
        log["output"]=out
        url=out.get("model_url") or ""
        print("rigged model_url:", url)
        if url:
            req=urllib.request.Request(url, method="GET")
            with opener().open(req, timeout=120) as r: data=r.read()
            p=os.path.join(outdir, f"{rig_task}.glb")
            open(p,"wb").write(data)
            log["downloaded_glb"]=p; log["glb_bytes"]=len(data)
            print("downloaded:", p, len(data))
    json.dump(log, open(os.path.join(outdir,"rig-result.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0 if task.get("data",{}).get("status")=="success" else 1

if __name__=="__main__":
    raise SystemExit(main())
