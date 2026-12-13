# 每步检查点（Checkpoints）

流水线每一步结束时自动验证产物，不合格就地停下，不让坏产物往下游流。
这是对标 Charakuru“每步由用户检查”的做法，只是把检查自动化成了数字门禁。

## 门禁表（数值全部来自 run-01 实测）

| 步骤 | 门禁 | 说明 |
|---|---|---|
| generate | 任务 success；原模型面数 > 100,000；有贴图 | Tripo 生成的原始模型约 147 万面 |
| decimate | 面数 15,000–25,000；顶点 8,000–20,000；文件 < 10 MB；顶点分布：顶部 15% 高度带 ≤ 60%、下部 60% 高度带 ≥ 15%、脸部区域（前帽质心 r ≤ 0.06×身高）占比 ≤ 35% | run-01：19,110 面 / 11,713 顶点，分布 0.239 / 0.356 / 0.011；分布门禁 2026-12-12 新增，见下 |
| rig | 关节数 == 65；面数与减面后一致；rig-check riggable | 65 关节 Mixamo 骨骼 |
| fix3 | 位置逐字不变；权重只改裙摆带顶点（run-01：272 个，全核心权重 ≥ 0.10）；裙摆半径均值 0.09–0.12、最大值 0.12–0.16 | 见下“fix3 为什么不量位移” |
| split | 6 个部件；面数和与输入相等；位置/权重误差 0；关节逐字一致 | 空部件合法（run-02 Q 版无裙摆，skirt 为 0 个三角） |
| morph | 7 个 morph（blinkLeft/blinkRight/aa/ih/ou/ee/oh）；人形骨 52；MToon；双臂水平（相对肩线 cos ≥ 0.98）；肘部对称差 ≤ 0.03 m；裙摆复查 ≤ 0.003；表情注册表绑定（8 preset + winkLeft/winkRight/halfBlink） | 手臂方向是修 90° 错位的同一检查；2026-12-13 P0 更新 |
| spring | P0 布局：发 2 + 裙 8 弹簧；碰撞体 14（4 身体球 + 2 大腿胶囊 + 8 球壁）；编组 9；无 center；根硬裾软梯度；物理实测门（90 帧扰动+90 帧沉降）；静止姿态差 ≤ 1e-6；7 个 morph 保留；裙摆复查 ≤ 0.003 | 2026-12-13 P0；旧版布局直接 fail 并提示重导出，见 SPRING-BONES.md |
| export | VRM 1.0；人形骨 52；morph 7；P0 弹簧布局 + 物理实测门（同 spring）；双臂水平；文件 < 10 MB；裙摆终查 ≤ 0.003 | 即最终交付物的全量门禁 |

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

## decimate 为什么还要量顶点分布（2026-12-12 新增）

2026-12-12 首次实测全新立绘全自动链路（55 积分）在 split 步停下：mouth=0 tris。根因不在 auto_params，在本地减面——脸部顶点组保护是为头身拼装的独立 head 网格设计的（身体有自己的面数预算），套到单网格全身模型上、ratio 约 0.013 时过强：减面后 11,474 个顶点里 10,156 个（88%）留在脸附近，身体被饿死成碎片。而当时 decimate 门禁只量面数/顶点数/文件大小（19,500 面 / 10,855 顶点 / 2.99 MB 全过），量不出分布崩坏；run-01 干跑减面只验了数字、没截图，盲区没暴露。

修复分两半：

- **减面改两段**（`tools/head-body/decimate_local.py` 单网格模式）：先均匀减到约 4.5×目标面数（脸部顶点只剩自然占比约 4%），再带脸部保护减到目标——保护段 ratio 有下界（约 0.22），保护只能偏向脸、饿不死身体。保护中心还下移 0.035×身高：前帽质心在额头，不下移嘴落在保护半径外。双网格拼装模式不动（head 56% 预算 + 保护）。模式按主导网格占比判定（≥90% 算单网格），生成模型带的小配饰网格（如 run-01 原始模型 2 面的 Icosphere）不会误判成拼装模式。
- **门禁加分布三项**（上表）：阈值来自健康产物实测（run-01~04 Tripo 减面 + 拼装本地减面：顶部 15% 占比 0.09–0.27、下部 60% 占比 0.27–0.62、脸部占比 ≤ 0.18），给 Q 版大头留了宽裕量；坏产物三项全爆（0.943 / 0.037 / 0.931）。脸部一项在前帽为空时记 SKIP（如 run-04 剑在最前方，前帽不是脸）。

验证（0 积分）：坏产物 decimate FAIL 3/6（三项分布全 FAIL）；run-01~04 + 拼装版减面产物全 PASS；用已有生成 GLB 两段重减面 19,500 面 / 18,076 顶点 / 3.23 MB，分布 0.281 / 0.474 / 0.125，门禁 6/6，四面截图身体完整、脸部细节保留（眼 r0.02 内约 100 顶点、嘴 r0.03 内 113，坏产物嘴为 1）；拼装双网格重减面与之前一致（脸部顶点 2,820 vs 2,839）；run-01 原始单网格重减面分布 0.188 / 0.431 / 0.012，PASS。重绑骨（25 积分）未做，待确认。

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

- `tools/skirt_fix.py` 已于 2026-12-11 整理进 kit（参数化 CLI，自带 fix3 检查点），fix3 门禁可在脚本内自动跑。
- 裙摆检查的朝向旋转符号已核对：`+90°`（`(x,y,z) -> (z,y,-x)`），与 `tools/multi-action/skirt_check_nn.py` 尾部和 `mvp/work/armfix/skirt_check_v3.py` 一致；符号错了正向验证会立刻报 0.0283 级别的位移。

## wing gate：裙摆复查的翼片度量（2026-12-12 新增）

旧裙摆复查 mask 只采样 Hips/UpLeg 主导顶点，arm 主导的裙/发面板
被拖成翼片时照样报 mean 0.0019。简单扩 mask 到全裙带 arm 主导顶点
会误杀正常产物（真手臂/马尾在 T-pose 本来就移动，run-01 mean
0.0239）。新指标量蒙皮后三角形几何：质心在身高 36%–62% 带内，
最大边 ≤0.20 且 >0.15 的三角形 ≤10，加入 morph/spring/export
门禁。实测：薄荷旧翼片 max 0.285、>0.15 共 88（拦住）；薄荷
panel 修复版 max 0.143、>0.15 共 0；run-01 max 0.153、>0.15 共 4；
拼装版 max 0.096、>0.15 共 0；run-03 长外套 max 0.495、>0.15 共
163；run-04 剑/披风 max 0.452、>0.15 共 29。已知盲区：翼片被切成
游离碎片时边长指标看不见，仍须四面截图验证。fix3 门禁同步放宽：
权重改动上限 5000、接缝切除上限 700、panel 改动允许 Y 0.18–0.90。
