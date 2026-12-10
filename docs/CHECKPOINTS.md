# 每步检查点（Checkpoints）

流水线每一步结束时自动验证产物，不合格就地停下，不让坏产物往下游流。
这是对标 Charakuru“每步由用户检查”的做法，只是把检查自动化成了数字门禁。

## 门禁表（数值全部来自 run-01 实测）

| 步骤 | 门禁 | 说明 |
|---|---|---|
| generate | 任务 success；原模型面数 > 100,000；有贴图 | Tripo 生成的原始模型约 147 万面 |
| decimate | 面数 15,000–25,000；顶点 8,000–20,000；文件 < 10 MB | run-01：19,110 面 / 11,713 顶点 |
| rig | 关节数 == 65；面数与减面后一致；rig-check riggable | 65 关节 Mixamo 骨骼 |
| fix3 | 位置逐字不变；权重只改裙摆带顶点（run-01：272 个，全核心权重 ≥ 0.10）；裙摆半径均值 0.09–0.12、最大值 0.12–0.16 | 见下“fix3 为什么不量位移” |
| split | 6 个部件；面数和与输入相等；位置/权重误差 0；关节逐字一致 | 空部件合法（run-02 Q 版无裙摆，skirt 为 0 个三角） |
| morph | 6 个 morph；人形骨 52；MToon；双臂水平（相对肩线 cos ≥ 0.98）；肘部对称差 ≤ 0.03 m；裙摆复查 ≤ 0.003 | 手臂方向是修 90° 错位的同一检查 |
| spring | 弹簧 8 根；碰撞体 6 个；编组 1 个且 6 个引用；静止姿态差 ≤ 1e-6；6 个 morph 保留；裙摆复查 ≤ 0.003 | 弹簧数含 tip 骨后的关节数 |
| export | VRM 1.0；人形骨 52；morph 6；弹簧 8；碰撞体 6；双臂水平；文件 < 10 MB；裙摆终查 ≤ 0.003 | 即最终交付物的全量门禁 |

## 用法

### 1. 流水线内自动跑

各脚本产出后自动调检查点，写 `<workdir>/check-<step>.json`，失败直接退出（exit 1）：

- `tripo/tripo_gen_decimate.py`：生成后跑 generate，减面后跑 decimate
- `tripo/tripo_decimate.py`：减面后跑 decimate
- `tripo/tripo_rig.py`：绑骨后跑 rig（`--ref <decimated.glb>` 可加面数一致检查）
- `tools/segmentation/split.py` / `split_gen.py`：分割后跑 split
- `tools/segmentation/morph_export.py` / `morph_export_gen.py`：导出后跑 morph
- `tools/segmentation/spring_bones.py` / `spring_bones_gen.py`：导出后跑 spring

`check-<step>.json` 里有产物 sha256、全部指标和逐项 PASS/FAIL。不同步骤共用一个 workdir 时文件名按步骤区分，不会互相覆盖。

### 2. 独立复验已有产物（0 积分，不调 Tripo、不跑 Blender）

```bash
python3 tools/checkpoints.py validate <step> <file> [--ref <对照文件>] [--workdir <目录>] [--status <任务状态>] [--rig-check <rig-check 结果 json>]
```

- `--ref` 是上一步的产物：rig 用减面 GLB；fix3/split 用绑骨 GLB；morph/spring/export 的裙摆复查用修复版绑骨 GLB。
- `--workdir`（split 专用）：split.py 写出的 `part_*_orig_idx.npy` 所在目录。
- `--status`（generate 专用）：Tripo 任务状态，如 `success`。
- `--rig-check`（rig 专用）：rig-check 任务的结果 JSON；不给则该项记 SKIP（不判失败）。

`checkpoints.py` 本身不依赖 Blender，在系统 Python 下就能跑（只需要 numpy）。

## 两处诚实说明

### fix3 为什么不量位移

fix3 只改权重、不动位置。在绑定姿态下蒙皮是权重不变的：固定 GLB 和绑骨 GLB 的蒙皮静止位置逐点相同（0.0000，见 `docs/VRM-SKIRT-FIX.md`），所以在这里量位移会永远通过、什么都拦不住。fix3 的门禁改成量它实际做的事：位置逐字不变、权重只改裙摆带顶点（run-01 是 272 个，全核心权重 ≥ 0.10）。≤ 0.003 的位移改在下游验证：morph / spring / export 的裙摆复查拿 VRM 对修复版 GLB 比，那时 T-pose 归一化已经让权重起作用了（spring 版 VRM 是 0.0012，morph 版是 0.0024）。

### Blender 脚本里裙摆复查是 SKIP

morph/spring 的 Blender 脚本不知道修复版 GLB 在哪，所以脚本内跑的门禁里裙摆复查记 SKIP（不判失败）。完整门禁（含裙摆复查）用上面的独立复验命令加 `--ref <fixed.glb>` 跑。rig 的 rig-check 同理：脚本只提交了 rig-check 任务、没等结果，不给 `--rig-check` 时该项记 SKIP。

## 验证记录（2026-12-10，run-01 产物，0 积分）

正向：8 步全部 PASS（generate 3/3、decimate 3/3、rig 2/3 + 1 SKIP、fix3 7/7、split 6/6、morph 9/9、spring 11/11、export 11/11）。

反向（坏输入必须拦住，全部 FAIL、exit 1）：

- 原模型当减面产物 → decimate 0/3（147 万面）
- 减面 GLB 当绑骨产物 → rig 关节数 0
- fix3 前版本当已修复产物 → fix3 权重改动 0 个顶点
- 修手臂前的旧 VRM（`char-run-01.vrm.v2`）当 morph/spring 产物 → 手臂 cos 0.0（应 ≥ 0.98）；spring 版还缺 8 根弹簧和 6 个碰撞体

端到端复现（/tmp，全流程重跑，0 积分）：split.py → PASS 6/6；split_gen.py（run-02 参数）→ PASS 6/6（含 0 三角的空 skirt 部件）；morph_export.py（Blender）→ PASS 8/9 + 1 SKIP；spring_bones.py（Blender）→ PASS 11/12 + 1 SKIP，静止姿态差 2.38e-07。

## 已知缺口

- `tools/skirt_fix.py` 至今未整理进 kit（见 KIT-NOTES）：fix3 没有对应的流水线脚本，所以 fix3 门禁目前只能以独立复验形式提供，不能像其他步骤那样在脚本内自动跑。整理脚本是后续任务。
- 裙摆检查的朝向旋转符号已核对：`+90°`（`(x,y,z) -> (z,y,-x)`），与 `tools/multi-action/skirt_check_nn.py` 尾部和 `mvp/work/armfix/skirt_check_v3.py` 一致；符号错了正向验证会立刻报 0.0283 级别的位移。
