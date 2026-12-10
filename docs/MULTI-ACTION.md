# 多动作测试（2026-12-10）

Charakuru 七步里有动作测试：多个动作都要能播，弹簧骨在不同动作下都要正常。
之前只验证了 idle 待机 + 一次手动前俯。这次用 Tripo retarget 的真剪辑驱动弹簧版 VRM。

## 剪辑来源

Tripo v3.0 biped 可用 preset（官方文档）：idle、walk、run、dive、climb、jump、slash、shoot、hurt、fall、turn。
本次选了与 idle 差异最大的三个：**walk（2.37 s）、run（1.27 s）、jump（2.23 s）**，
用 run-01 的绑骨任务 `b3d4d775-…` 跑 retarget，各 10 积分。

| 动作 | 任务 ID | 耗时 | 积分 | 余额 | 文件 |
| --- | --- | --- | --- | --- | --- |
| walk | e066a122-d211-471a-b71d-03ff950f539d | 约 35 s | 10 | 180→170 | 2.7 MB，195 通道 |
| run | 2bc2d498-efd4-408d-89a2-85b817705799 | 21 s | 10 | 170→160 | 2.8 MB，195 通道 |
| jump | 8919944b-d947-403f-9613-f550d9932810 | 21 s | 10 | 160→150 | 2.8 MB，195 通道 |

总计 30 积分，余额 180→150，正好到本次底线。**注意**：绑骨任务有 7 天有效期
（`files_expire_at`），run-01 的绑骨任务 2026-12-17 过期，过期后要重绑（25 积分）。

## 途中修好的工具 bug：下载断点续传

`custom.tripo` 的 `tripo_retarget.py` 下载是单次 `urllib read()`，2.7 MB 的文件
在 2.45 MB 处报 `IncompleteRead` 崩溃，且日志只在最后才写，任务 ID 当场丢失。
walk 的任务 ID 是用 `GET /account/usage` 找回来的，没重花 10 积分。
之后改用 `retarget_robust.py`（任务 ID 一拿到就写 checkpoint，下载走
`curl -C - --retry`）：run、jump 一次成功。这个 bug 和 kit-test 时发现的
`tripo_gen_decimate.py` 下载 bug 是同一类，kit 里的 6 个 tripo 脚本已在
kit-test 时全部修好；**connector 的 `tripo_retarget.py` 仍是旧版，下次用它
之前要先修，或者直接用 `retarget_robust.py`**。

## 测试方法

`preview-test/action-test.html` + `shot-tool/action-check.js`：
- 把 Tripo 剪辑（骨骼名 `mixamorig:Hips`）重定向到弹簧版 VRM（骨骼名
  `mixamorigHips`，GLTFLoader 读出时冒号已被去掉，轨道名实际已对齐），
  用 `AnimationMixer` 绑到 `vrm.scene` 上。
- 水平根运动归零（只留 Y），模型留在画面中央；跳跃的 Y 起伏保留。
- 定步长 1/60 s 采样弹簧响应：发尾（HairR3/HairL3）、裙骨（SkirtFront/Back）
  的 lag/转角、到最近碰撞球的间隙；Hips Y 变化；t=0/中段/末段/静置四张截图。
- 每个动作播 2 圈。

### 两个坑（都已定位根因并修复）

1. **`vrm.update()` 会覆盖剪辑旋转**：three-vrm 默认 `autoUpdateHumanBones: true`，
   每帧把 normalized 人形骨姿态拷回 raw 骨骼。第一次测试 195 条绑定全在、动作
   在跑，但骨骼一动不动、lag 全是 0。修复：加载 VRM 时传
   `new VRMLoaderPlugin(parser, { autoUpdateHumanBones: false })`，弹簧骨仍正常更新。
2. **静置基线期间不要跑 mixer**：第一版静置 2 s 时也在跑 mixer，2 s 静置吃掉了
   动作的大半预算，采样中途动作结束、绑定突然恢复 T-pose，头发被甩出 147° 的
   假峰值。修复：基线只跑 `vrm.update`，基线之后才 `action.play()`。

## 结果

| 动作 | 发尾最大转角 | 裙骨最大转角 | Hips Y 变化 | 最小间隙 | 结论 |
| --- | --- | --- | --- | --- | --- |
| walk | 0.84° | 1.26° | −0.025～0 m | 发 0.100 / 裙 0.0115 m | 通过，摆动轻微 |
| run（无淡入） | 157° | 6.71° | −0.087～0 m | 发 0.030 / 裙 0.0115 m | 见下：启动瞬态问题 |
| run（0.3 s 淡入） | 6.6° | 3.36° | −0.087～0 m | 发 0.074 / 裙 0.0115 m | 通过 |
| jump | 6.57° | 1.57° | −0.085～+0.205 m | 发 0.062 / 裙 0.0115 m | 通过，腾空 20 cm |

- **walk**：截图中段是标准走路步态，腿分开、手臂摆动；弹簧摆动很小（drag 0.5
  阻尼较强），无穿模。
- **jump**：截图中段双脚离地、膝盖弯曲，腾空约 20 cm；发尾最大 6.57°，
  裙骨 1.57°，无穿模。
- **run**：截图中段是标准跑姿（身体前倾、腿蹬开、头发向后飘）。无淡入时
  开头 0.5 s 内发尾甩到 157°，之后全程 1–5°；这是**启动瞬态**，不是稳态失稳：
  剪辑开头一帧从 T-pose 直接跳到深蹲跑姿，头部瞬间位移 8.7 cm，弹簧被甩飞。
  加 0.3 s 淡入（`action.fadeIn(0.3)`）后峰值降到 6.6°，全程无 >30° 样本。
  **结论：播动作必须淡入，至少 0.3 s；不淡入的前半秒会穿帮。** 这是给 MVP
  预览器的明确要求，不是可选项。
- 裙骨在三个动作里最大 6.71°（run），最小间隙始终 0.0115 m，无穿模。

## 裙摆检查（无退化）

`skirt_check_nn.py`（原脚本，GLB 裙带 598 顶点为基准）：弹簧版 VRM
裙摆平均位移 0.0012、最大 0.0063，半径 0.109/0.141，PASS，与 v2 一致。
注意：不要用 `skirt_check_mtoon.py` 的通用 mask 直接比——分割后的 VRM
顶点数不同（12576 vs 11708），mask 口径不一致会得出错误的 0.13。

## 表情复查（6 个 morph 全部保留）

头部特写（`?model=segspring&head=1`）像素复查，vs-back（表情复位后）：
blink 1,835 px、aa 198 px、ih 77 px、ou 44 px、ee 78 px、oh 147 px。
ou 仍最弱，与之前结论一致。数据层：6 个 morph target 绑定
blink→0、aa→1、ih→2、ou→3、ee→4、oh→5，weight 1.0；VRM JSON 里
8 弹簧、1 编组、6 碰撞体全部在。

## 遗留 / 下一步

- 多动作测试完成。Charakuru 对照剩下的差距：背面/侧面质量检查、头身分开生成、每步检查点。
- 淡入 0.3 s 要进 MVP 预览器的播放逻辑（现在预览器播动画没有淡入）。
- 发尾在 walk/jump 里摆动偏小（<7°），想更活泼可降 drag 或降 stiffness，
  但先保持现状——稳定比活泼重要，等种子用户反馈再调。
- run-01 绑骨任务 2026-12-17 过期；之后的新动作测试要先确认任务有效期。
