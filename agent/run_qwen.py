#!/usr/bin/env python3
"""Run the Agent multi-step test against real Qwen via Alibaba Bailian (DashScope).

Plan-only: no Tripo calls, no Tripo credits. The API key comes from the
environment variable QWEN_API_KEY (create one in the Bailian console at
https://bailian.console.aliyun.com/ under key management; never commit it).

Usage:
  export QWEN_API_KEY=sk-...
  python3 run_qwen.py [--model qwen3.8-flash]
Writes result-qwen3.8-flash-<time>.json next to this file.
"""
import argparse, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness

BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call_qwen(model, messages, timeout=120):
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + "/chat/completions", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    api_key = os.environ.get("QWEN_API_KEY", "").strip()
    if not api_key:
        print("缺少 QWEN_API_KEY：请先在百炼控制台创建 API Key，再 export QWEN_API_KEY=...",
              file=sys.stderr)
        raise SystemExit(2)
    req.add_header("Authorization", "Bearer " + api_key)
    t0 = time.time()
    with urllib.request.build_opener(NoRedirect()).open(
            req, timeout=timeout) as resp:
        data = json.load(resp)
    ms = int((time.time() - t0) * 1000)
    return (data["choices"][0]["message"]["content"], ms,
            data.get("usage", {}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.8-flash")
    args = ap.parse_args()
    call_fn = lambda msgs: call_qwen(args.model, msgs)
    results = []
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0,
                   "total_tokens": 0}
    for step_def in harness.STEPS:
        print(f"--- 第 {step_def['step']} 步：{step_def['name']} ---",
              flush=True)
        r = harness.run_step(call_fn, step_def)
        for a in r["attempts"]:
            u = a.get("usage") or {}
            for k in total_usage:
                total_usage[k] += int(u.get(k, 0) or 0)
        print(f"    {'通过' if r['passed'] else '失败'}，"
              f"用了 {r['attempts_used']} 次尝试", flush=True)
        results.append(r)
    passed = sum(1 for r in results if r["passed"])
    report = {
        "model": args.model,
        "base_url": BASE_URL,
        "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "plan-only（不花 Tripo 积分）",
        "score": f"{passed}/{len(results)}",
        "total_usage": total_usage,
        "steps": results,
    }
    out = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        f"result-{args.model}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"总分 {passed}/{len(results)}，总用量 {total_usage}，"
          f"报告已写到 {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
