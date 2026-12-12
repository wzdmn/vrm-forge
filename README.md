# 3D 角色制作工具包（本地版）

一句话：**一张全身立绘 → 可用 VRM 角色**，在你自己的电脑上跑。

上传一张正面全身立绘，工具包全自动依次做：Tripo 单图生成 3D 模型 → 本地减面到约 2 万面 → 自动绑骨（65 关节 Mixamo 骨架）→ 裙摆修复 → 网格分割 → 表情/MToon → 弹簧骨 → 导出 VRM 1.0，每步自动检查点。生成过程在本地网页里排队、看每步进度、在线预览、下载成品。

这是一个**本地工具包**，不是在线平台：模型生成调的是你自己的 Tripo 账号，费用由你的 Tripo 余额扣；不需要我们的服务器，也不用把图传给第三方平台。

## 能做什么

- 单图生成：全身立绘 → 带贴图的 3D 模型（Tripo v3.1，标准画质）
- 减面：本地 Blender 两段减面约 148 万面 → 约 1.95 万面（0 积分，先均匀后脸部保护，防身体被饿死；检查点含顶点分布门禁），文件降到约 3.2 MB
- 绑骨：65 关节 Mixamo 骨架，可接动画
- 动画：待机 idle 动画（15.37 秒，195 通道，可选 +10 积分，不自动跑）
- VRM 导出：全自动，VRM 1.0，52 个人形骨骼，含六表情、MToon、弹簧骨，可在 VRChat / VRM 查看器里用（见 `docs/VRM-PIPELINE.md`）
- MToon 材质：默认导出的 VRM 已是 MToon（卡通渲染，带描边），不是标准 PBR；转换脚本在 `tools/export_vrm_mtoon.py`，做法和验证见 `docs/EXPRESSION-MTOON.md`
- 在线预览：本地网页看 GLB / VRM，带动画播放、视线（头转 ±10°）和表情按钮
- Agent 测试：Qwen 等国产大模型当流水线执行者，按 7 步提示词跑计划测试（不花 Tripo 积分）

实测记录（2026-12-09～10）：4 张测试图全部成功，平均每角色约 5 分钟。

## 需要什么

| 东西 | 用途 | 怎么拿 |
| --- | --- | --- |
| Node.js 18+ | 跑本地服务 | https://nodejs.org |
| Python 3.10+ | 调 Tripo API 的脚本 | 系统自带或 https://www.python.org |
| Blender 4.x | VRM 导出（及表情/弹簧骨） | https://www.blender.org |
| ffmpeg | 预览截图等（可选） | https://ffmpeg.org |
| Tripo 国内站 API Key | 生成、减面、绑骨、动画都要扣它的积分 | https://developers.tripo3d.com 注册后在控制台创建 |
| Qwen 百炼 API Key（可选） | 只在跑 Agent 测试时用 | https://bailian.console.aliyun.com 密钥管理里创建 |

先跑一次检查脚本，它会告诉你缺什么：

```bash
bash scripts/check.sh
```

Windows 用户请在 Git Bash 或 WSL 里跑上面这条命令，原生 cmd / PowerShell 跑不了 bash 脚本。

## 安装

```bash
git clone https://github.com/wzdmn/vrm-forge.git
cd vrm-forge

# 1. 装预览用的 three.js / three-vrm（只在 preview/ 里装，不污染全局）
cd preview && npm install && cd ..

# 2. 配 Key（只放环境变量，不要写进任何文件，更不要提交）
export TRIPO_API_KEY=sk-...        # 必需
export QWEN_API_KEY=sk-...         # 可选，只跑 Agent 测试时用
```

## 一次完整生成流程

```bash
# 启动本地服务（只监听 127.0.0.1，本机访问）
node server/server.js
# 打开 http://127.0.0.1:8932/
```

1. 在页面上传一张**正面全身立绘**：单人、正面、四肢分开、背景干净，见 `examples/README.md` 的立绘要求。
2. 任务进入队列，全自动跑生成（30 积分）→ 本地减面（0）→ 绑骨（25）→ fix3 → 分割 → 表情/MToon → 弹簧骨 → VRM 导出，共 55 积分；队列里能看到每步进度，失败标明步骤和原因，重试续跑已完成步骤、不重复扣费。
3. 角色完成后角色库里直接有 VRM 下载，在线预览 GLB / 动画（0.3 s 淡入）/ VRM（可切换表情）。

每步结束自动跑检查点（见 `docs/CHECKPOINTS.md`），不合格就地停下、不让坏产物往下游流；也可以对已有产物独立复验：`python3 tools/checkpoints.py validate <step> <file> [--ref <上一步产物>]`。

也可以只用命令行跑单步（都在 `tripo/` 下，用法见各文件头注释）：

```bash
# 全自动流水线（55 积分出 VRM；--rigged 已有绑骨文件干跑 0 积分）
python3 tools/vrm_pipeline.py --image 立绘.png --workdir out/
# 只生成（30 积分）
python3 tripo/tripo_generate.py 立绘.png out/
# 绑骨检查免费；加 --do-rig 才真正绑骨（25 积分）
python3 tripo/tripo_rig.py <减面任务ID> out/ --do-rig
# 待机动画（10 积分）
python3 tripo/tripo_retarget.py <绑骨任务ID> out/ preset:idle
# 查余额（免费）
python3 tripo/tripo.py balance
```

## 成本说明（实测价）

Tripo 国内站 1 积分 = 0.07 元：

| 步骤 | 积分 | 约人民币 |
| --- | --- | --- |
| 单图生成 | 30 | 2.10 元 |
| 本地减面到约 1.95 万面 | 0 | 0 元（旧 Tripo 减面 35 积分已不用） |
| 绑骨 | 25 | 1.75 元 |
| 待机动画（可选） | 10 | 0.70 元 |
| **单角色全自动出 VRM** | **55** | **约 3.85 元**（含待机动画 65 / 约 4.55 元） |

- 绑骨检查、查余额免费；失败的任务 Tripo 一般不扣费；重试只跑没成功的步骤。
- Agent 测试（Qwen3.8-flash，4 步计划测试）约 8,918 token，按标价约 0.02 元/次，百炼新用户免费额度内实际 0 元，不花 Tripo 积分。

## 已知限制

- **网格分割已完成**：Tripo 生成的单网格已能切成眼 / 嘴 / 头发 / 裙摆 / 身体六个部件（`tools/segmentation/split.py`），权重逐字复制，裙摆 fix3 不受影响，见 `docs/SEGMENTATION.md`。
- **表情**：视线（头转 ±10°）可用，四个方向验证过；真眨眼 blink 和口型 aa / ih / ou / ee / oh 六个 morph 全部做成并验证通过（blink 眼部 2,158 px 变化，aa 嘴 + 下颌 249 px 变化，ih 76 px、ee 77 px、oh 176 px；ou 最弱只有 34 px，三轮加强后接受，动态播放时比静态差分更易读），见 `tools/segmentation/morph_export.py` 和 `docs/EXPRESSION-MTOON.md`。
- **弹簧骨 + 碰撞体**：已完成并设为默认。双马尾各 4 节发骨、裙摆 6 根裙骨、身体 6 个球形碰撞体（编组 Body）；前俯 34° 定步长仿真发尾位移 0.031–0.034 m、裙骨转角 4.32°、回正后归零，全程无穿模（最小间隙 0.0115 m）；裙摆检查平均位移 0.0012（红线 0.003），fix3 未破坏；6 个 morph 全部保留。构建脚本见 `tools/segmentation/spring_bones.py`，详见 `docs/SPRING-BONES.md`。
- **MToon 材质**：已完成并设为默认（shade 0.8，描边 0.01），渲染和裙摆复查都通过；脸在 MToon 下比 PBR 暗一档，是卡通阴影风格本身。
- **裙摆**：VRM 导出后裙摆曾横向张开，已用 fix3（核心权重规则，只改 272 个顶点）修好；2026-12-12 panel 规则泛化进通用 `skirt_fix.py`（发色盒+裙色推导、真手/袖保护、接缝切除），重污染绑骨的翼片也能修，检查点加 wing gate 量翼片。见 `docs/VRM-SKIRT-FIX.md`；自动化流水线每步自动跑检查点含裙摆复查。
- **自动化适用范围**：自动参数推导只对正面、单网格、Mixamo 绑骨、有裙摆、有双马尾/长侧发的角色可靠；不符合会在对应步骤明确失败说明原因，不会静默导出错的 VRM。头身拼装双网格角色走 `*_asm.py` + 实测参数。
- **手臂方向修正（2026-12-10）**：VRM 静置时双臂曾错 90°（左臂朝前、右臂朝后，肘部前后各偏 14 cm），根因是导出器按 +Z 是前方做 T-pose 归一化而 Tripo 模型面朝 +X；现导出前骨架绕 Y −90° 旋转再归一化，模型面朝 +Z，双臂水平对称（肘部肩旁 ±0.139 m），四面截图、裙摆（0.0012）、6 个 morph、弹簧骨、多动作（walk/run/jump）全部重验证通过，与修前一致。见 `docs/ARM-FIX.md`。
- **run-02/03/04 已绑骨 + 出 VRM（2026-12-10，75 Tripo 积分）**：同一 −90° 修正经参数化脚本（`tools/segmentation/split_gen.py` / `morph_export_gen.py` / `spring_bones_gen.py`，脸部与发/裙参数由各角色 JSON 给出）应用到三个新角色，四面 T-pose 全部通过；run-02（Q 版）全项通过无弹簧骨，run-03（长外套）8 根弹簧运动验证通过，run-04（银发剑客）无弹簧骨。已知问题：run-03 长外套 T-pose 外张（fix4/fix5/part-level 三次权重尝试均失败，已回退 fix3，见 `docs/VRM-SKIRT-FIX.md`）；run-04 的剑 T-pose 下斜 across 身体、披风轻微外张；run-04 在 three-vrm 里只报 49 根骨（缺 3 根手指骨，导出 JSON 正常，手指渲染无碍）。
- **薄荷双马尾全自动实测通过（2026-12-12，共 55 积分）**：全新立绘生成 30 → 本地减面 0 → 绑骨 25 → panel 修复（core 2,664 + panel 2,339 + 接缝切 488）→ 分割 → 六 morph → MToon → 弹簧骨 → VRM，检查点全过、四面 T-pose 正确、wing gate max 0.143、idle/run 弹簧运动验证通过，入库 MVP 角色库 `char-run-05`。见 `docs/VRM-PIPELINE.md`。
- **头身拼装角色已走完全管线（2026-12-11，25 Tripo 积分）**：头/身分开生成拼装的 2 网格角色完成本地减面（上传上行约 38 KB/s 传不了 107 MB，改 Blender 本地减面 0 积分，19,520 面）→ Tripo 绑骨（25 积分，65 关节）→ 裙摆 panel 规则 + 接缝切除（切 142 三角形，19,378 面）→ 分割 → 六 morph → MToon → 弹簧骨 → VRM 导出，检查点全过、四面 T-pose 正确、裙摆复查 0.0014、idle/run 弹簧运动无穿模，入库 MVP 角色库。见 `docs/HEAD-BODY-PIPELINE.md`。
- **背面/侧面**：run-01 至 run-04 四个角色均已四面截图验证（见 `docs/ARM-FIX.md`、`docs/BACKSIDE-CHECK.md`）。
- **本地服务**：只监听 127.0.0.1，重启电脑后要重新启动；数据存在 `data/*.json`，没有数据库。

## 目录结构

```text
server/     本地服务：上传、任务队列、角色库、下载（Node 标准库，零依赖）
public/     网页：角色库 + 3D 预览
preview/    预览依赖（three.js + three-vrm，npm install 后才有 node_modules）
tripo/      Tripo 调用脚本：生成、减面、绑骨、动画、查余额
agent/      Agent 提示词 + 多步测试架子（Qwen / DeepSeek / Kimi）
docs/       验证记录：裙摆修复、MToon 与表情、网格分割、弹簧骨
tools/      Blender 工具脚本：VRM 转 MToon 导出、网格分割 + 表情 morph + 弹簧骨（tools/segmentation/）
examples/   立绘要求 + 成品角色的种子格式（仓库里不带模型文件）
scripts/    check.sh 环境检查
data/       运行时数据（本地生成，不进仓库）
```

## 许可证

MIT，见 [LICENSE](LICENSE)。

## 路线图

见 [ROADMAP.md](ROADMAP.md)。
