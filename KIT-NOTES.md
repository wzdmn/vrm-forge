# 工具包打包说明（给维护者）

本目录是内部 MVP 的干净打包版，准备推到 GitHub。打包时做了以下改动，原因都写在这里，方便以后同步。

## 来源对照

| 工具包文件 | 来源 | 改动 |
| --- | --- | --- |
| `server/server.js` | `mvp/server/server.js` | 原样复制 |
| `server/worker.js` | `mvp/server/worker.js` | 只改了注释：凭证来源说明 |
| `server/lib.js` | `mvp/server/lib.js` | `TRIPO_BIN` 从写死的绝对路径改为工具包内的 `tripo/` |
| `server/seed.js` | `mvp/server/seed.js` | 重写：种子来源从写死的 `test-images/` 改为相对的 `examples/` + manifest 格式 |
| `public/index.html`、`public/preview.html` | `mvp/public/` | 原样复制 |
| `preview/package.json` | `mvp/preview/package.json` | 原样复制（`node_modules/` 不带，用户自己 `npm install`） |
| `tripo/*.py` | 内部 Tripo 调用脚本 | 认证方式改掉，见下 |
| `agent/agent-prompts.md` | 内部 Agent 提示词文档 | 原样复制 |
| `agent/harness.py`、`agent/mock_server.py` | 内部 Agent 测试架子 | 原样复制（本来就是环境变量读 Key） |
| `agent/run_qwen.py` | 内部 Qwen 测试脚本 | 认证方式改掉，见下 |
| `docs/VRM-SKIRT-FIX.md` | 内部裙摆修复文档 | 原样复制 |
| `docs/EXPRESSION-MTOON.md` | 内部 MToon 与表情文档 | 原样复制（2026-12-10 同步了第 5 节：分割 + blink/aa） |
| `docs/SEGMENTATION.md` | 内部网格分割文档 | 原样复制，只在文首加了一段工具包路径说明 |
| `tools/export_vrm_mtoon.py` | 内部 MToon 导出脚本 | 原样复制 |
| `tools/segmentation/split.py` | 内部 `mvp/work/segmentation/split.py` | 改成 CLI 参数：`split.py <rigged.glb> <outdir>`；另存 `pos.npy`（morph_export 需要） |
| `tools/segmentation/verify.py` | 内部 `mvp/work/segmentation/verify.py` | 改成 CLI 参数：`verify.py <orig.glb> <segmented.glb> <workdir>` |
| `tools/segmentation/morph_export.py` | 内部 `mvp/work/segmentation/morph_export_v2.py`（6 个 morph） | 只改 SEG 路径为第 4 个 CLI 参数（默认取 segmented.glb 所在目录），其余不动；已在 /tmp 实测复现（blink 438 顶点、其余各 82 顶点，与原版数字一致） |
| `tools/segmentation/README.md` | 新写 | 分割 + morph 流程、实测数字、已知限制（2026-12-10 补了弹簧骨步骤 4） |
| `tools/segmentation/spring_bones.py` | 内部 `mvp/work/segmentation/spring_bones.py` | 只改 SEG 路径为第 5 个 CLI 参数（默认取 blend 所在目录），其余不动；另修了导出摘要里两个查错键的打印（humanoid 骨骼数、morph 数，数据本身没问题）；已在 /tmp 实测复现，输出与原版逐字节一致（md5 `99d829d1…`） |
| `docs/SPRING-BONES.md` | 内部弹簧骨文档 | 原样复制 |
| `tools/skirt_fix.py` | 原 fix3 脚本整理（2026-12-11） | 参数化 CLI，无写死路径；自带 fix3 检查点 |
| `tools/auto_params.py`、`tools/vrm_pipeline.py` | 新写（2026-12-11） | 眼/嘴/发色/马尾链自动推导 + 全自动流水线编排，见 `docs/VRM-PIPELINE.md` |
| `tripo/tripo_generate.py`、`tripo/tripo_upload_rig.py` | 新写（2026-12-11） | 只生成（30）/ 上传小文件绑骨（25），断点续跑不重复扣费 |
| `tools/head-body/decimate_local.py` | 拼装版泛化 + 2026-12-12 两段修复 | 单网格两段减面（均匀到约 4.5×目标 → 脸部保护），双网格拼装模式不变；模式按主导网格占比 ≥90% 判定 |
| `server/worker.js`、`public/index.html`、`public/preview.html` | MVP 同步（2026-12-11） | worker 改调流水线；队列显示每步进度；预览器表情按钮 + 0.3 s 淡入 |

## 必须改掉的一点：凭证怎么读

原版脚本跑在 Muse 内部，用内部凭证代理兑换，在别人电脑上不存在，所以工具包版改成读环境变量：

- Tripo 脚本：`TRIPO_API_KEY`（Bearer 头）
- Qwen 测试：`QWEN_API_KEY`（Bearer 头）

除此之外 API 地址、参数、轮询逻辑都没动。改动后只做了语法检查，没有真实调用——第一次推仓库前，维护者应用自己的 Key 在本机实测一次生成全流程。

## 刻意没放进来的东西

- `data/models/` 里的全部模型文件（32 MB）：用户自己生成的成果，不进仓库。
- `mvp/preview/` 的 `node_modules/`、`models/`、`shots/`、`shot-tool/`：依赖用户自己装；截图是验证过程产物。
- `mvp/tools/` 里的裙摆诊断脚本（skirt_diag*.py）：诊断过程脚本，不进 kit。原 fix3 已于 2026-12-11 整理为参数化 `tools/skirt_fix.py`（与拼装版 `tools/skirt_fix_asm.py` 并列），对 run-01 原始绑骨文件输出与手动修复版逐字节一致。
- `mvp/work/`：过程草稿。
- 表情 / MToon：2026-12-10 已同步进来（`docs/EXPRESSION-MTOON.md`、`tools/export_vrm_mtoon.py`，默认 VRM 已是 MToon）。

## 同步规则

- `mvp/` 是开发现场，`kit/` 是对外 staging：`mvp/` 里验证通过的东西，手动同步到 `kit/`，同步时更新上面这张表。
- 同步后必做：`bash scripts/check.sh`、全仓库扫密钥（见下）、`node --check server/*.js`、`python3 -m py_compile tripo/*.py agent/*.py`。

## 扫查记录

2026-12-10 打包时扫过一遍：用密钥特征正则（Key 前缀、Key 赋值、密码、私钥、助记词等模式）全仓库无命中；内部凭证代理、写死的本机绝对路径无残留；无 Charakuru 代码、Skills 原文、donor 资产（本项目是 clean-room 重写，见 `CONTRIBUTING.md`）。

2026-12-10 推仓库前又扫了一遍（MToon 同步后）：密钥/密码/私钥/钱包/内部连接名/写死本机绝对路径/模型文件全部 0 命中；LICENSE 已换成 MIT。

2026-12-10 分割 + 表情同步后又扫了一遍：密钥/密码/私钥/钱包/内部连接名/写死本机绝对路径/模型文件（.vrm/.glb/.blend/.env/.npy）/1MB 以上大文件全部 0 命中；三个新脚本的硬编码内部路径已改成 CLI 参数；`morph_export.py` 在 /tmp 实测复现 v2（6 个 morph、顶点数与原版一致）。

2026-12-10 弹簧骨同步后又扫了一遍：密钥/密码/私钥/钱包/内部连接名/写死本机绝对路径/模型文件（.vrm/.glb/.blend/.env/.npy）/1MB 以上大文件全部 0 命中；`spring_bones.py` 的硬编码 SEG 路径已改成 CLI 参数；kit 版脚本在 /tmp 实测复现，输出与原版逐字节一致（md5 `99d829d1…`，3,452,088 字节，87 节点、8 弹簧、6 碰撞体、6 morph）。

2026-12-10 检查点同步：新增 `tools/checkpoints.py` + `docs/CHECKPOINTS.md`，8 个脚本接入检查点（`tripo_gen_decimate.py`、`tripo_decimate.py`、`tripo_rig.py`、`split.py`、`split_gen.py`、`morph_export.py`、`morph_export_gen.py`、`spring_bones.py`、`spring_bones_gen.py`）。正向 8 步全过、反向 5 类坏输入全部拦住；/tmp 端到端复现 split / split_gen / morph_export / spring_bones 全部通过。实施时发现并修了两个问题：fix3 门禁原设计量位移是空检查（绑定姿态下蒙皮与权重无关，固定 GLB 与绑骨 GLB 蒙皮位置逐点相同），改成量权重改动（272 个顶点，全裙摆带、核心权重 ≥ 0.10）；`check_split` 在空部件上 `max()` 会崩（run-02 无裙摆），已修。`tools/skirt_fix.py` 仍未整理进 kit，fix3 门禁目前只能独立复验，不能在脚本内自动跑。

2026-12-12 减面修复同步：实测新角色失败（split 步 mouth=0 tris，55 积分）根因是本地减面脸部保护套到单网格全身模型过强、身体饿死成碎片，decimate 门禁只量计数没拦住。修复：`decimate_local.py` 单网格改两段减面（均匀到约 4.5×目标 → 脸部保护，中心下移覆盖嘴；双网格拼装模式不动；模式按主导网格占比判定），`checkpoints.py` decimate 门禁加顶点分布三项（顶部 15% ≤ 60%、下部 60% ≥ 15%、脸部占比 ≤ 35%）。验证：坏产物三项全 FAIL，run-01~04 + 拼装版全 PASS，已有生成 GLB 重减面四面完整，拼装重减面与之前一致。推前扫查改动文件：密钥/私钥/钱包/内部连接名/写死本机路径/模型文件 0 命中。
