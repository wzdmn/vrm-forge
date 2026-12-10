# 淡入修复验证（2026-12-10）

## 背景

多动作测试发现：播 run 动作时，无淡入开头 0.5 s 内发尾甩到 157°（剪辑开头一帧
从 T-pose 直接跳到深蹲跑姿，头部瞬间位移 8.7 cm，弹簧被甩飞），加 0.3 s 淡入后
峰值降到 6.6°。结论：播动作必须淡入，至少 0.3 s。见
`work/multi-action/MULTI-ACTION.md`。

## 改了什么

`mvp/public/preview.html`（MVP 正式预览页）和 `mvp/preview/index.html`
（独立预览器）的 GLB 分支，播动画前加淡入：

```js
if (seekT === null) action.fadeIn(0.3);
action.play();
window.__action = action; // 调试/验证用：可读 getEffectiveWeight()
```

两点注意：

- 定格截图模式（`?t=`）不淡入：定格只调一次 `mixer.setTime()` +
  `mixer.update(0)`，淡入会让那一帧权重为 0、回到 T-pose。
- 切模型（GLB ↔ VRM 按钮）会重建 mixer 和 action，淡入每次都生效；
  暂停后继续播权重已是 1，不需要再淡入。

## 验证（0 Tripo 积分）

验证脚本：`mvp/preview/shot-tool/fade-check.js`（headless Chromium，
采样 `window.__action.getEffectiveWeight()` 和 `action.time`）。

### 1. 淡入确实接上了（实际改过的两个文件）

独立预览器 `mvp/preview/index.html?model=glb`（idle 动画）：

| action 时间 | 权重 |
| --- | --- |
| 0.117 s | 0.39 |
| 0.217 s | 0.72 |
| 0.317 s | 1.0 |

权重 = 时间 / 0.3，线性爬升，0.3 s 后稳定在 1.0，动画继续播，无报错。
（headless swiftshader 每帧很慢，采样间隔 500 ms 才跟得上；权重与时间的
线性关系本身就是淡入的证据。）

正式预览页 `mvp/public/preview.html`（经 MVP 服务器 `http://127.0.0.1:8932/`）：
headless 直连 127.0.0.1 被浏览器的 Local Network Access 检查拦住
（`ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS`，两个禁用 flag 都绕不过），
改用文件副本验证（只改 importmap 路径，动画代码一字未动）：权重
0.413 → 0.464 → 1.0，动画正常播，无报错。两文件淡入代码逐行相同
（仅行号不同）。

### 2. 定格模式没被破坏

`?model=glb&t=5`：权重全程 1，时间固定在 5 s，截图正常（不是 T-pose）。

### 3. 弹簧甩发复测（run 剪辑 + 弹簧版 VRM）

用 `work/segmentation/preview-test/action-test.html` +
`shot-tool/action-check.js`，run 剪辑（1.27 s × 2 圈），定步长 1/60 s 采样：

|  | 开头 0.5 s 内发尾最大转角 | 全程最大 |
| --- | --- | --- |
| 无淡入（fade=0，对照） | HairL 156.93° / HairR 125.61° | 156.93° |
| 淡入 0.3 s（fade=0.3） | HairL 3.14° / HairR 1.82° | 6.58° |

对照组复现了 157° 的原问题，证明测量本身是灵敏的；淡入组开头 0.5 s
内最大 3.14°，远低于 30° 的验收线。裙骨最大 3.36°，最小间隙 0.0115 m，
无穿模。结果与多动作测试的淡入组（6.6°）一致。

## 结论

淡入 0.3 s 已进 MVP 预览器的播放逻辑并验证通过。之后预览器里播任何
动作都默认带淡入；新动作接入时不用再单独处理。
