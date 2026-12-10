# 多动作测试工具

- `retarget_robust.py`：Tripo retarget（带 checkpoint + curl 断点续传）。用法：
  `python3 retarget_robust.py <绑骨任务ID> <输出目录> preset:walk|run|jump`，
  每个动作 10 积分。`TRIPO_API_KEY` 从环境变量读。注意：connector 版的
  `tripo_retarget.py` 下载仍是单次 urllib 读，大文件会断且丢任务 ID，
  用这个版本代替。
- `action-test.html` + `action-check.js`：把 Tripo 剪辑重定向到弹簧版 VRM
  上播，定步长 1/60 s 采样弹簧响应。用法见 `docs/MULTI-ACTION.md`。
  这两个文件要放在有 `node_modules/three`、`node_modules/@pixiv/three-vrm`
  和 `models/segmented-spring.vrm` 的目录里跑（即 `preview-test/` 的布局），
  直接拷走跑不起来。
- `skirt_check_nn.py`：裙摆检查（以 fix3 的 GLB 裙带为基准，最近邻比对）。
  用法：`python3 skirt_check_nn.py`，PASS 线：平均位移 ≤0.003。
  朝向自动检测：面朝 +Z 的手臂修正版 VRM 会先绕 Y +90° 转回 GLB 坐标系再比对，
  否则最近邻会匹配错顶点而误报失败（见 docs/ARM-FIX.md）。

关键结论（详见 `docs/MULTI-ACTION.md`）：播动作必须淡入至少 0.3 s，
否则开头半秒头发会被甩飞（实测 157°）；加载 VRM 做动作测试时要传
`autoUpdateHumanBones: false`，否则 `vrm.update()` 会覆盖剪辑旋转。
