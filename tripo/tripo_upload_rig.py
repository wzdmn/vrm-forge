#!/usr/bin/env python3
"""Upload a locally decimated GLB and rig it (25 credits).
Usage:
    tripo_generate.py <image> <outdir>
    tripo_upload_rig.py <decimated.glb> <outdir> [--ref <decimated.glb>]

Resume-safe: task IDs / upload tokens are checkpointed as soon as Tripo
returns them; re-running in the same outdir polls/downloads the existing
task instead of submitting (and paying for) a new one.
"""
import hashlib
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid

def _api_key():
    key = os.environ.get("TRIPO_API_KEY", "").strip()
    if not key:
        print("缺少 TRIPO_API_KEY：请先在 Tripo 国内站 "
              "developers.tripo3d.com 注册并创建 API Key，"
              "再 export TRIPO_API_KEY=<redacted>")
        raise SystemExit(2)
    return key


def _auth(req):
    req.add_header("Authorization", "Bearer " + _api_key())


def read_json_response(resp):
    return json.load(resp)


BASE = "https://openapi.tripo3d.com/v3"
ALLOWED = ["openapi.tripo3d.com"]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "tools"))
try:
    from checkpoints import emit_or_exit, validate_file
    _HAVE_CKPT = True
except Exception as _err:
    _HAVE_CKPT = False
    print("checkpoints.py unavailable, skipping gates:", _err)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


def opener():
    return urllib.request.build_opener(NoRedirect())


def get(path):
    req = urllib.request.Request(BASE + path, method="GET")
    _auth(req)
    with opener().open(req, timeout=60) as resp:
        return read_json_response(resp)


def post_json(path, payload):
    req = urllib.request.Request(BASE + path,
                                 data=json.dumps(payload).encode(),
                                 method="POST")
    req.add_header("Content-Type", "application/json")
    _auth(req)
    with opener().open(req, timeout=60) as resp:
        return read_json_response(resp)


def post_file(path, file_path):
    boundary = "----tripo" + uuid.uuid4().hex
    filename = os.path.basename(file_path)
    ctype = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    with open(file_path, "rb") as f:
        file_bytes = f.read()
    body = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n").encode() + file_bytes + \
        f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + path, data=body, method="POST")
    req.add_header("Content-Type",
                   f"multipart/form-data; boundary={boundary}")
    _auth(req)
    with opener().open(req, timeout=600) as resp:
        return read_json_response(resp)


def poll(task_id, label, timeout_min=15):
    t0 = time.time()
    task = None
    for i in range(timeout_min * 3):
        task = get(f"/tasks/{task_id}")
        status = task.get("data", {}).get("status", "")
        print(f"{label} poll {i + 1}: {status} "
              f"elapsed {int(time.time() - t0)}s", flush=True)
        if status in ("success", "failed", "banned", "expired",
                      "cancelled", "unknown"):
            return task, int(time.time() - t0)
        time.sleep(20)
    return task, int(time.time() - t0)


def download(url, out_path, timeout=300, attempts=3):
    """curl-with-resume download; urllib Range fallback (see tripo_test.py)."""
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
                time.sleep(5)
    chunk = 8 * 1024 * 1024
    total = None
    req = urllib.request.Request(url, method="GET")
    req.add_header("Range", "bytes=0-0")
    with opener().open(req, timeout=timeout) as resp:
        if resp.status == 206:
            cr = resp.headers.get("Content-Range", "")
            total = int(cr.split("/")[-1]) if "/" in cr else None
            resp.read()
    if total is None:
        req = urllib.request.Request(url, method="GET")
        with opener().open(req, timeout=timeout) as resp:
            data = resp.read()
        with open(out_path, "wb") as f:
            f.write(data)
        return len(data)
    done = os.path.getsize(out_path) if os.path.exists(out_path) else 0
    mode = "ab" if 0 < done < total else "wb"
    if done >= total:
        return done
    with open(out_path, mode) as f:
        while done < total:
            end = min(done + chunk, total) - 1
            req = urllib.request.Request(url, method="GET")
            req.add_header("Range", f"bytes={done}-{end}")
            with opener().open(req, timeout=timeout) as resp:
                if resp.status != 206:
                    raise IOError(f"range request got HTTP {resp.status}")
                data = resp.read()
            if len(data) != end - done + 1:
                raise IOError("short download chunk")
            f.write(data)
            done += len(data)
    return done


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("<redacted-url>" if k.endswith("_url") and
                    isinstance(v, str) and "auth_key=" in v else redact(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(redact(obj), f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def balance():
    data = get("/account/balance")
    return data.get("data", {}).get("balance")


def main():
    if len(sys.argv) < 3:
        print("usage: tripo_upload_rig.py <decimated.glb> <outdir> "
              "[--ref <decimated.glb>]")
        return 2
    model_path, outdir = sys.argv[1], sys.argv[2]
    ref = sys.argv[sys.argv.index("--ref") + 1] if "--ref" in sys.argv \
        else model_path
    os.makedirs(outdir, exist_ok=True)
    result_path = os.path.join(outdir, "rig-result.json")
    ckpt_path = os.path.join(outdir, "rig-checkpoint.json")
    log = load_json(result_path)
    if log.get("rig_task_id") and log.get("downloaded_glb") \
            and os.path.exists(log["downloaded_glb"]):
        print("resume: rig already done", log["rig_task_id"])
        return 0
    ckpt = load_json(ckpt_path)
    input_sha = sha256(model_path)
    if ckpt.get("input_sha256") != input_sha:
        ckpt = {"input_sha256": input_sha}
    log.setdefault("model_path", model_path)
    log.setdefault("started_at", time.strftime("%Y-%m-%d %H:%M:%S"))

    file_token = ckpt.get("file_token")
    if not file_token:
        up = post_file("/files", model_path)
        file_token = up["data"]["file_token"]
        ckpt["file_token"] = file_token
        save_json(ckpt_path, ckpt)
        print("uploaded decimated GLB, file_token checkpointed", flush=True)

    rig_task = ckpt.get("rig_task_id") or log.get("rig_task_id")
    if not rig_task:
        log["balance_before"] = balance()
        print("balance_before:", log["balance_before"], flush=True)
        check = post_json("/animations/rig-check", {"input": file_token})
        check_task = check["data"]["task_id"]
        ckpt["rig_check_task_id"] = check_task
        save_json(ckpt_path, ckpt)
        final, _elapsed = poll(check_task, "rig-check", timeout_min=5)
        log["rig_check"] = check
        log["rig_check_final"] = final
        out = final.get("data", {}).get("output", {})
        if final.get("data", {}).get("status") != "success" \
                or out.get("riggable") is not True:
            save_json(result_path, log)
            print("rig-check failed or not riggable:", json.dumps(out))
            return 1
        rig_type = out.get("rig_type") or "biped"
        rig = post_json("/animations/rig", {
            "input": file_token, "model": "v3.0-20260909",
            "rig_type": rig_type, "spec": "mixamo", "out_format": "glb"})
        rig_task = rig["data"]["task_id"]
        ckpt["rig_task_id"] = rig_task
        save_json(ckpt_path, ckpt)
        log["rig"] = rig
        log["rig_task_id"] = rig_task
        save_json(result_path, log)
        print("rig_task_id:", rig_task, flush=True)
    else:
        print("resume: polling existing rig task", rig_task, flush=True)
        log["rig_task_id"] = rig_task

    task, elapsed = poll(rig_task, "rig")
    status = task.get("data", {}).get("status", "")
    log.update({"rig_task_final": task, "rig_elapsed_seconds": elapsed,
                "balance_after": balance()})
    if status == "success":
        out = task["data"].get("output", {})
        url = out.get("model_url") or ""
        if not url:
            save_json(result_path, log)
            print("rig succeeded but returned no model_url")
            return 1
        out_path = os.path.join(outdir, f"{rig_task}.glb")
        log["glb_bytes"] = download(url, out_path)
        log["downloaded_glb"] = out_path
        print("downloaded rig:", out_path, log["glb_bytes"], flush=True)
        save_json(result_path, log)
        if _HAVE_CKPT:
            _ok, metrics, checks = validate_file(
                "rig", out_path, ref=ref,
                rig_check=log.get("rig_check_final"))
            emit_or_exit("rig", outdir, metrics, checks, source=out_path)
    save_json(result_path, log)
    return 0 if status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
