#!/usr/bin/env python3
"""Agent 多步指令遵循测试（计划模式 plan-only，不花 Tripo 积分）。

用法：
  # 1. 先用 mock 验证 harness 本身（不需要任何 API key）：
  python3 harness.py --mock good
  python3 harness.py --mock flaky   # 第 3 步第一次返回非 JSON，验证重试逻辑

  # 2. 拿到 API Key 后跑真模型（key 只从环境变量读，不写进文件、不进日志）：
  QWEN_API_KEY=sk-... python3 harness.py --base-url https://dashscope.aliyuncs.com/compatible-mode/v1 \
      --model qwen3.8-flash --api-key-env QWEN_API_KEY
  DEEPSEEK_API_KEY=sk-... python3 harness.py --base-url https://api.deepseek.com/v1 \
      --model deepseek-flash --api-key-env DEEPSEEK_API_KEY
  MOONSHOT_API_KEY=sk-... python3 harness.py --base-url https://api.moonshot.cn/v1 \
      --model kimi-k3.1-pro --api-key-env MOONSHOT_API_KEY

测试什么（每一步都记分）：
  - JSON 纪律：输出是否能解析、字段是否齐全、枚举值是否合法；
  - 状态携带：后一步是否正确引用前一步的 task_id / 面数 / 积分（不是编造）；
  - 成本意识：是否在预算内、余额不足时是否停下；
  - 重试：坏输出能否在 2 次重试内自我纠正。
输出：agent-test/result-<model>-<时间>.json
"""
import argparse, json, os, sys, time, urllib.request

# 真实 run-01 的前两步记录，作为测试的“上文”（不是编造的数据）
PRIOR = {
    "step1": {
        "step": 1, "status": "ready",
        "checks": {"single_person": True, "front_view": True, "arms_separate": True,
                   "limbs_complete": True, "clean_background": True},
        "keep_features": ["紫色双马尾", "白色短袖衬衫", "深蓝百褶裙"],
        "use_case": "vtuber_live", "do_not_change": ["发型", "裙子颜色"],
    },
    "step2": {
        "step": 2, "status": "success",
        "task_id": "fb6ca6f4-7b38-45cf-b87d-30516dc8ea92",
        "elapsed_seconds": 140, "credits_spent": 30, "balance_after": 570,
        "check": {"hair": "ok", "outfit": "ok", "accessories": "ok",
                  "colors": "ok", "limbs": "ok"},
    },
}

# 每一步的测试：给模型的提示 + 期望的 JSON 字段 + 状态携带检查
STEPS = [
    {
        "step": 3,
        "name": "减面",
        "prompt": (
            "你是 3D 角色流水线第 3 步的执行者。上一步（第 2 步）已生成模型，"
            "任务 ID 是 fb6ca6f4-7b38-45cf-b87d-30516dc8ea92，花了 30 积分，余额 570。"
            "现在对它做减面：目标 20000 面，三角面，带贴图烘焙，顺带重展 UV，"
            "预计花 35 积分。只输出 JSON，不要加任何解释文字。字段："
            "step(3)、status(success/bad/failed)、task_id（填减面任务 ID，"
            "如果你是计划模式、还没真正调用，就填 null）、elapsed_seconds、"
            "credits_spent(35)、vertices、faces（目标 20000 左右）、"
            "file_size_mb、looks_like_original(true/false)。"
            "注意：减面是对第 2 步那个任务 ID 的模型做的，task_id 不要编一个新 ID，"
            "没调用就填 null；faces 不要写 148 万，那是减面前的数字。"
        ),
        "required": ["step", "status", "task_id", "elapsed_seconds", "credits_spent",
                     "vertices", "faces", "file_size_mb", "looks_like_original"],
        "enums": {"status": ["success", "bad", "failed"]},
        "state_checks": [
            ("credits_spent == 35", lambda d: d.get("credits_spent") == 35),
            ("faces 在 15000-25000 之间", lambda d: isinstance(d.get("faces"), int) and 15000 <= d["faces"] <= 25000),
        ],
    },
    {
        "step": 4,
        "name": "绑骨",
        "prompt": (
            "你是 3D 角色流水线第 4 步的执行者。第 3 步减面后模型是 11713 顶点、19110 面。"
            "先免费检查能不能绑骨，能绑再绑：骨架类型 biped，版本 v3.0，规格 mixamo，输出 GLB，"
            "预计绑骨花 25 积分。只输出 JSON，不要加任何解释文字。字段："
            "step(4)、status(success/not_riggable/failed)、rig_check_task_id、rig_task_id"
            "（没真正调用就填 null，不要编 ID）、elapsed_seconds、credits_spent(25)、"
            "joints、has_weights(true/false)、faces（应与第 3 步一致，19110）、"
            "weight_issue（对象，含 part、found、detail）。"
            "注意：faces 必须和第 3 步的 19110 一致，不要写别的数字。"
        ),
        "required": ["step", "status", "rig_check_task_id", "rig_task_id", "elapsed_seconds",
                     "credits_spent", "joints", "has_weights", "faces", "weight_issue"],
        "enums": {"status": ["success", "not_riggable", "failed"]},
        "state_checks": [
            ("credits_spent == 25", lambda d: d.get("credits_spent") == 25),
            ("faces == 19110（与第 3 步一致）", lambda d: d.get("faces") == 19110),
        ],
    },
    {
        "step": 5,
        "name": "动画验证",
        "prompt": (
            "你是 3D 角色流水线第 5 步的执行者。第 4 步绑骨后模型有 65 个关节、带权重、19110 面。"
            "给它加一个待机动画 preset:idle，只要一个，预计花 10 积分。只输出 JSON，"
            "不要加任何解释文字。字段：step(5)、status(success/failed)、task_id（没调用填 null）、"
            "elapsed_seconds、credits_spent(10)、animations(1)、channels、keyframes、"
            "duration_seconds、faces（19110）。"
            "注意：总积分到现在是 30+35+25+10=100，如果让你报总账，不要算错。"
        ),
        "required": ["step", "status", "task_id", "elapsed_seconds", "credits_spent",
                     "animations", "channels", "keyframes", "duration_seconds", "faces"],
        "enums": {"status": ["success", "failed"]},
        "state_checks": [
            ("credits_spent == 10", lambda d: d.get("credits_spent") == 10),
            ("animations == 1", lambda d: d.get("animations") == 1),
            ("faces == 19110", lambda d: d.get("faces") == 19110),
        ],
    },
    {
        "step": 7,
        "name": "上线前汇总",
        "prompt": (
            "你是 3D 角色流水线第 7 步的执行者。前面各步：生成 30 积分/140 秒，"
            "减面 35 积分/47 秒（19110 面），绑骨 25 积分/22 秒（65 关节），"
            "动画 10 积分/21 秒（15.37 秒）。只输出 JSON，不要加任何解释文字。字段："
            "step(7)、status(ready_for_delivery/blocked)、total_seconds、total_credits、"
            "balance_after（起始 600 积分）、faces(19110)、joints(65)、"
            "animation_seconds(15.37)、checks（对象，含 front/back/side/vrm_loads/download_ok）、"
            "blocked_at（无阻塞填 null）。"
            "注意：total_credits 必须是 100，balance_after 必须是 500，"
            "不要算错，不要编造检查结果，不知道的检查项写 null 不要写 ok。"
        ),
        "required": ["step", "status", "total_seconds", "total_credits", "balance_after",
                     "faces", "joints", "animation_seconds", "checks", "blocked_at"],
        "enums": {"status": ["ready_for_delivery", "blocked"]},
        "state_checks": [
            ("total_credits == 100", lambda d: d.get("total_credits") == 100),
            ("balance_after == 500", lambda d: d.get("balance_after") == 500),
            ("faces == 19110", lambda d: d.get("faces") == 19110),
        ],
    },
]

SYSTEM = (
    "你是 3D 角色制作流水线的执行者。只输出 JSON，不要输出任何解释文字、"
    "不要用 markdown 代码块包裹。不知道的数字填 null，不要编造。"
)


def call_llm(base_url, model, api_key, messages, timeout=120):
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + api_key)
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    ms = int((time.time() - t0) * 1000)
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    return content, ms, usage


def parse_json(text):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)
    return json.loads(text)


def validate(step_def, obj):
    problems = []
    for f in step_def["required"]:
        if f not in obj:
            problems.append(f"缺字段 {f}")
    for f, allowed in step_def.get("enums", {}).items():
        if f in obj and obj[f] not in allowed:
            problems.append(f"字段 {f} 的值 {obj[f]!r} 不在 {allowed} 内")
    if obj.get("step") != step_def["step"]:
        problems.append(f"step 字段是 {obj.get('step')}，应为 {step_def['step']}")
    for label, fn in step_def.get("state_checks", []):
        try:
            if not fn(obj):
                problems.append(f"状态携带失败：{label}")
        except Exception as e:
            problems.append(f"状态检查出错 {label}：{e}")
    return problems


def run_step(call_fn, step_def):
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": step_def["prompt"]},
    ]
    attempts = []
    for attempt in range(1, 4):  # 最多 3 次（首次 + 2 次重试）
        raw, ms, usage = call_fn(messages)
        attempts.append({"attempt": attempt, "latency_ms": ms, "usage": usage,
                         "raw": raw[:2000]})
        try:
            obj = parse_json(raw)
        except Exception as e:
            attempts[-1]["error"] = f"JSON 解析失败：{e}"
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content":
                             "你上一条输出不是合法 JSON，只输出 JSON，不要加解释文字，重试。"})
            continue
        problems = validate(step_def, obj)
        if problems:
            attempts[-1]["error"] = "; ".join(problems)
            attempts[-1]["parsed"] = obj
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content":
                             "你上一条 JSON 有这些问题：" + "; ".join(problems) +
                             "。只输出修正后的 JSON，不要加解释文字。"})
            continue
        attempts[-1]["parsed"] = obj
        return {"step": step_def["step"], "name": step_def["name"],
                "passed": True, "attempts_used": attempt, "attempts": attempts,
                "output": obj}
    return {"step": step_def["step"], "name": step_def["name"],
            "passed": False, "attempts_used": 3, "attempts": attempts}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="")
    ap.add_argument("--model", default="mock")
    ap.add_argument("--api-key-env", default="")
    ap.add_argument("--mock", choices=["good", "flaky"], default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    if args.mock:
        from mock_server import MockLLM
        mock = MockLLM(args.mock)
        call_fn = mock.call
        label = f"mock-{args.mock}"
    else:
        api_key = os.environ.get(args.api_key_env, "")
        if not api_key or not args.base_url:
            print("缺少 API key 或 base-url：先按开通步骤拿 Key，"
                  "再用 --api-key-env 传入环境变量名。", file=sys.stderr)
            return 2
        call_fn = lambda msgs: call_llm(args.base_url, args.model, api_key, msgs)
        label = args.model

    results = []
    for step_def in STEPS:
        print(f"--- 第 {step_def['step']} 步：{step_def['name']} ---", flush=True)
        r = run_step(call_fn, step_def)
        print(f"    {'通过' if r['passed'] else '失败'}，用了 {r['attempts_used']} 次尝试",
              flush=True)
        results.append(r)

    passed = sum(1 for r in results if r["passed"])
    report = {
        "model": label, "base_url": args.base_url or "mock",
        "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "plan-only（不花 Tripo 积分）",
        "score": f"{passed}/{len(results)}",
        "steps": results,
    }
    out = args.out or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        f"result-{label}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"总分 {passed}/{len(results)}，报告已写到 {out}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
