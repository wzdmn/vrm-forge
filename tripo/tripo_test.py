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
            dl_req = urllib.request.Request(model_url, method="GET")
            with opener().open(dl_req, timeout=120) as resp:
                data = resp.read()
            out_path = os.path.join(outdir, f"{task_id}.glb")
            with open(out_path, "wb") as f:
                f.write(data)
            log["downloaded_glb"] = out_path
            log["glb_bytes"] = len(data)
            print("downloaded:", out_path, len(data))
    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    return 0 if status == "success" else 1

if __name__ == "__main__":
    raise SystemExit(main())
