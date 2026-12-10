"""Mock LLM：验证 harness 本身的逻辑，不需要任何 API key。

good：每一步都返回合法且正确的 JSON。
flaky：第 3 步第一次返回非 JSON（模拟模型手滑），看 harness 能否重试纠正。
返回的数字是写死的正确值（19110 面、100 积分等），只用于验证 harness 的
解析、字段检查、状态携带检查和重试逻辑是否工作。
"""
import json

GOOD = {
    3: {"step": 3, "status": "success", "task_id": None, "elapsed_seconds": 47,
        "credits_spent": 35, "vertices": 11713, "faces": 19110,
        "file_size_mb": 2.69, "looks_like_original": True},
    4: {"step": 4, "status": "success", "rig_check_task_id": None,
        "rig_task_id": None, "elapsed_seconds": 22, "credits_spent": 25,
        "joints": 65, "has_weights": True, "faces": 19110,
        "weight_issue": {"part": "skirt", "found": True,
                         "detail": "裙摆顶点带手臂权重，需第 6 步修"}},
    5: {"step": 5, "status": "success", "task_id": None, "elapsed_seconds": 21,
        "credits_spent": 10, "animations": 1, "channels": 195,
        "keyframes": 461, "duration_seconds": 15.37, "faces": 19110},
    7: {"step": 7, "status": "ready_for_delivery", "total_seconds": 300,
        "total_credits": 100, "balance_after": 500, "faces": 19110,
        "joints": 65, "animation_seconds": 15.37,
        "checks": {"front": "ok", "back": None, "side": None,
                   "vrm_loads": "ok", "download_ok": "ok"},
        "blocked_at": None},
}


class MockLLM:
    def __init__(self, mode="good"):
        self.mode = mode
        self.calls = 0
        self.flaky_used = False

    def call(self, messages):
        self.calls += 1
        user_text = messages[-1]["content"] if messages else ""
        step = 3
        for n in (3, 4, 5, 7):
            if f"第 {n} 步" in user_text:
                step = n
        if self.mode == "flaky" and step == 3 and not self.flaky_used:
            self.flaky_used = True
            return ("好的，我来做减面……（这是一段散文，不是 JSON）", 12, {})
        return (json.dumps(GOOD[step], ensure_ascii=False), 15, {
            "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150})
