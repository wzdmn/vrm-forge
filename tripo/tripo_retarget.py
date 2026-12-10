#!/usr/bin/env python3
"""Tripo retarget for the kit (reads TRIPO_API_KEY from the environment). Usage: tripo_retarget.py <rig_task_id> <outdir> <animation>
e.g. preset:idle. Failed runs are not charged per Tripo docs.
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
def main():
    if len(sys.argv)!=4:
        print("usage: tripo_retarget.py <rig_task_id> <outdir> <animation>"); return 2
    rig_task, outdir, anim = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(outdir, exist_ok=True)
    log={"rig_task_id": rig_task, "animation": anim, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    log["balance_before"]=get("/account/balance")
    print("balance_before:", json.dumps(log["balance_before"], ensure_ascii=False))
    ret=post_json("/animations/retarget", {"input": rig_task, "animation": anim, "out_format": "glb"})
    log["retarget"]=ret
    print("retarget:", json.dumps(ret, ensure_ascii=False))
    if ret.get("code")!=0:
        log["balance_after"]=get("/account/balance")
        json.dump(log, open(os.path.join(outdir,"retarget-result.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
        return 1
    task_id=ret["data"]["task_id"]
    log["task_id"]=task_id
    t0=time.time(); task=None; status=""
    for i in range(60):
        time.sleep(20)
        task=get(f"/tasks/{task_id}")
        status=task.get("data",{}).get("status","")
        print(f"poll {i+1}: {status} elapsed {int(time.time()-t0)}s", flush=True)
        if status in ("success","failed","banned","expired","cancelled","unknown"): break
    log["task_final"]=task; log["elapsed_seconds"]=int(time.time()-t0); log["status"]=status
    log["balance_after"]=get("/account/balance")
    print("balance_after:", json.dumps(log["balance_after"], ensure_ascii=False))
    if status=="success":
        out=task["data"].get("output",{})
        log["output"]=out
        urls=out.get("model_urls") or ([out.get("model_url")] if out.get("model_url") else [])
        log["model_urls"]=urls
        for j,u in enumerate(urls):
            print("model_url:", u)
            req=urllib.request.Request(u, method="GET")
            with opener().open(req, timeout=120) as r: data=r.read()
            p=os.path.join(outdir, f"{task_id}-{j}.glb")
            open(p,"wb").write(data)
            log.setdefault("downloaded",[]).append({"path":p,"bytes":len(data)})
            print("downloaded:", p, len(data))
    json.dump(log, open(os.path.join(outdir,"retarget-result.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0 if status=="success" else 1
if __name__=="__main__":
    raise SystemExit(main())
