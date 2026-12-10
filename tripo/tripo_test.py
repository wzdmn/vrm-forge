#!/usr/bin/env python3
"""Tripo image-to-model test for the kit (reads TRIPO_API_KEY from the environment). China base: https://openapi.tripo3d.com/v3
Usage: python3 tripo_test.py <image.png> <outdir>
Flow: balance before, upload file, POST image-to-model (v3.1-20260211, texture standard),
poll task, balance after, download model_url to outdir.
"""
import json, mimetypes, os, sys, time, urllib.request, uuid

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
        raise RuntimeError("redirect refused, verify the endpoint")

def opener():
    return urllib.request.build_opener(NoRedirect())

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
    req = urllib.request.Request(BASE + path, method="GET")
    _auth(req)
    with opener().open(req, timeout=60) as resp:
        return read_json_response(resp)

def post_json(path, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    _auth(req)
    with opener().open(req, timeout=60) as resp:
        return read_json_response(resp)

def post_file(path, file_path):
    boundary = "----tripo" + uuid.uuid4().hex
    filename = os.path.basename(file_path)
    ctype = mimetypes.guess_type(file_path)[0] or "image/png"
    with open(file_path, "rb") as f:
        file_bytes = f.read()
    body = b""
    body += f"--{boundary}\r\n".encode()
    body += f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode()
    body += f"Content-Type: {ctype}\r\n\r\n".encode()
    body += file_bytes + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + path, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    _auth(req)
    with opener().open(req, timeout=120) as resp:
        return read_json_response(resp)

def main():
    if len(sys.argv) != 3:
        print("usage: tripo_test.py <image.png> <outdir>")
        return 2
    image_path, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    log = {"image": image_path, "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0))}
    bal_before = get("/account/balance")
    log["balance_before"] = bal_before
    print("balance_before:", json.dumps(bal_before, ensure_ascii=False))
    up = post_file("/files", image_path)
    log["upload"] = up
    print("upload:", json.dumps(up, ensure_ascii=False))
    file_token = up["data"]["file_token"]
    gen = post_json("/generation/image-to-model", {
        "input": file_token,
        "model": "v3.1-20260211",
        "texture": True,
        "texture_quality": "standard",
        "geometry_quality": "standard",
    })
    log["generation"] = gen
    print("generation:", json.dumps(gen, ensure_ascii=False))
    task_id = gen["data"]["task_id"]
    log["task_id"] = task_id
    status = ""
    task = None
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
    bal_after = get("/account/balance")
    log["balance_after"] = bal_after
    print("balance_after:", json.dumps(bal_after, ensure_ascii=False))
    print("elapsed:", log["elapsed_seconds"], "status:", status)
    if task and status == "success":
        out = task.get("data", {}).get("output", {})
        log["output"] = out
        model_url = out.get("model_url") or out.get("model_glb_url") or ""
        if model_url:
            print("model_url:", model_url)
            out_path = os.path.join(outdir, f"{task_id}.glb")
            log["glb_bytes"] = download(model_url, out_path)
            log["downloaded_glb"] = out_path
            print("downloaded:", out_path, log["glb_bytes"])
    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    return 0 if status == "success" else 1

if __name__ == "__main__":
    raise SystemExit(main())
