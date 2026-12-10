#!/usr/bin/env python3
"""Tripo API v3 helper for the kit (reads TRIPO_API_KEY from the environment). China base: https://openapi.tripo3d.com/v3
Usage:
  python3 tripo.py balance
  python3 tripo.py task <task_id>
"""
import json, os, sys, urllib.request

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

def get(path):
    req = urllib.request.Request(BASE + path, method="GET")
    _auth(req)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as resp:
        return read_json_response(resp)

def main():
    if len(sys.argv) < 2:
        print("usage: tripo.py balance | task <task_id>")
        return 2
    cmd = sys.argv[1]
    if cmd == "balance":
        print(json.dumps(get("/account/balance"), ensure_ascii=False, indent=2))
        return 0
    if cmd == "task" and len(sys.argv) == 3:
        print(json.dumps(get(f"/tasks/{sys.argv[2]}"), ensure_ascii=False, indent=2))
        return 0
    print("unknown command")
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
