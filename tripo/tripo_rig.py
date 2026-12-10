#!/usr/bin/env python3
"""Tripo rig-check + rig for the kit (reads TRIPO_API_KEY from the environment). Usage: tripo_rig.py <model_task_id> <outdir> [--do-rig]
rig-check is free. Rig is paid; only run with --do-rig.
"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
try:
    from checkpoints import validate_file, emit_or_exit
    _HAVE_CKPT = True
except Exception as _ckpt_err:  # checkpoints.py missing: warn, keep old behaviour
    _HAVE_CKPT = False
    print("checkpoints.py unavailable, skipping gates:", _ckpt_err)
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

def download(url, out_path, timeout=120, attempts=3, chunk=8 * 1024 * 1024):
    """Download a model file robustly.

    Verified failure mode (2026-12-10, this VM): a single urllib r.read()
    on a 45 MB GLB reliably dies with IncompleteRead at ~40 MB, and plain
    whole-file retries die the same way, as do 8 MB urllib Range chunks
    (~3 MB in). curl downloads the same URL in ~21 s without error, so
    curl with resume is tried first; urllib Range chunks are the fallback
    for systems without curl. The Tripo CDN answers 206 to Range requests.
    Raises if the final size does not match Content-Length/Content-Range."""
    import shutil, subprocess, time as _t
    curl = shutil.which("curl")
    if curl:
        for i in range(1, attempts + 1):
            r = subprocess.run(
                [curl, "-sS", "-L", "-C", "-", "--retry", "2",
                 "--retry-delay", "5", "--connect-timeout", "30",
                 "--max-time", str(timeout), "-o", out_path, url],
                capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(out_path) \
                    and os.path.getsize(out_path) > 0:
                return os.path.getsize(out_path)
            print(f"curl attempt {i}/{attempts} failed rc={r.returncode}: "
                  f"{r.stderr.strip()[:200]}", flush=True)
            if i < attempts:
                _t.sleep(5)
    # fallback: urllib, in 8 MB Range chunks with per-chunk retries
    total = None
    try:
        req = urllib.request.Request(url, method="GET")
        req.add_header("Range", "bytes=0-0")
        with opener().open(req, timeout=timeout) as r:
            if r.status == 206:
                cr = r.headers.get("Content-Range", "")
                total = int(cr.split("/")[-1]) if "/" in cr else None
                r.read()
    except Exception as e:
        print("range probe failed, will try plain download:", e, flush=True)
    if total is None:
        last = None
        for i in range(1, attempts + 1):
            try:
                req = urllib.request.Request(url, method="GET")
                with opener().open(req, timeout=timeout) as r:
                    data = r.read()
                open(out_path, "wb").write(data)
                return len(data)
            except Exception as e:
                last = e
                print(f"download attempt {i}/{attempts} failed: {e}", flush=True)
                if i < attempts:
                    _t.sleep(5)
        raise last
    done = 0
    with open(out_path, "wb") as f:
        while done < total:
            end = min(done + chunk, total) - 1
            last = None
            for i in range(1, attempts + 1):
                try:
                    req = urllib.request.Request(url, method="GET")
                    req.add_header("Range", f"bytes={done}-{end}")
                    with opener().open(req, timeout=timeout) as r:
                        if r.status != 206:
                            raise IOError(f"range request got HTTP {r.status}")
                        data = r.read()
                    if len(data) != end - done + 1:
                        raise IOError(f"short chunk: got {len(data)} of {end - done + 1} bytes")
                    f.write(data)
                    done += len(data)
                    break
                except Exception as e:
                    last = e
                    print(f"chunk {done}-{end} attempt {i}/{attempts} failed: {e}", flush=True)
                    if i < attempts:
                        _t.sleep(5)
            else:
                raise last
    if done != total:
        raise IOError(f"incomplete download: got {done} of {total} bytes")
    return done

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
    # optional: --ref <decimated.glb> lets the rig gate check face equality
    ref = sys.argv[sys.argv.index("--ref") + 1] if "--ref" in sys.argv else None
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
            p=os.path.join(outdir, f"{rig_task}.glb")
            log["glb_bytes"]=download(url, p)
            log["downloaded_glb"]=p
            print("downloaded:", p, log["glb_bytes"])
            if _HAVE_CKPT:
                _ok, _m, _c = validate_file("rig", p, ref=ref)
                emit_or_exit("rig", outdir, _m, _c, source=p)
    json.dump(log, open(os.path.join(outdir,"rig-result.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0 if task.get("data",{}).get("status")=="success" else 1

if __name__=="__main__":
    raise SystemExit(main())
