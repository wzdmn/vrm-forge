# 网格分割 + 表情 morph（本地工具）

把 Tripo 生成的单网格角色切成眼 / 嘴 / 头发 / 裙摆 / 身体六个部件，再给眼和嘴做真 morph（眨眼、口型），导出带表情的 MToon VRM。**0 Tripo 积分**，全是本地工作。

## 为什么要分割

Tripo 输出是一个整网格、0 个 morph target、没有眼/眉/口骨骼，所以眨眼和口型一开始做不了。分割后眼和嘴成了独立部件，才能做 morph；头发和裙摆独立成部件后，才具备加弹簧骨的前提。

## 流程

```bash
# 1. 分割（输入：减面 + 绑骨后的 GLB，最好是 fix3 修过的裙摆版本）
python3 tools/segmentation/split.py <rigged.glb> <workdir>
# 产出：workdir/segmented.glb、split_report.json、pos.npy、part_*_orig_idx.npy

# 2. 验证（属性逐字相等、三角形多重集相等、裙摆带检查）
python3 tools/segmentation/verify.py <rigged.glb> <workdir>/segmented.glb <workdir>

# 3. 加 morph、转 MToon、导出 VRM（需要 Blender 4.x + VRM Add-on）
blender -b --python tools/segmentation/morph_export.py -- \
  <workdir>/segmented.glb <out.vrm> <out.blend> [<workdir>]
# 产出：带 blink / aa / ih / ou / ee / oh 眨眼 + 口型的 MToon VRM
# 手臂修正（2026-12-10）：导出前骨架绕 Y −90° 旋转再归一化，模型面朝 +Z、
# 双臂水平对称；修前版本手臂朝前/朝后错 90°。详见 docs/ARM-FIX.md。

# 4. 加弹簧骨 + 碰撞体、导出弹簧版 VRM（需要 Blender 4.x + VRM Add-on）
blender -b --python tools/segmentation/spring_bones.py -- \
  <workdir>/segmented-morph.blend <workdir>/segmented-spring.blend <out.vrm> [0.6] [<workdir>]
# 产出：双马尾各 4 节发骨、裙摆 6 根裙骨、身体 6 个球形碰撞体的弹簧版 VRM。
# 第 4 个参数是裙摆权重转移比例（默认 0.6，即 60% 转到裙骨、40% 保留原权重）；
# 第 5 个参数是 split.py 的 workdir（默认取 blend 所在目录）。
# 跑完必做裙摆检查：平均位移 ≤0.003 才算通过（fix3 不能退化）。
```

依赖：Python 3.10+、`numpy`、`Pillow`（`pip install numpy Pillow`）。

## 检查点

第 1、3、4 步结束自动跑检查点（`tools/checkpoints.py`，门禁见 `docs/CHECKPOINTS.md`）：分割后写 `check-split.json`，morph 导出后写 `check-morph.json`，弹簧导出后写 `check-spring.json`；任何一项不合格脚本直接退出，不继续往下跑。Blender 脚本里裙摆复查记 SKIP（脚本不知道修复版 GLB 在哪），完整门禁对已有产物独立复验：

```bash
python3 tools/checkpoints.py validate morph <out.vrm> --ref <fixed.glb>
python3 tools/checkpoints.py validate spring <out.vrm> --ref <fixed.glb>
```

## 参数化版（run-02/03/04，2026-12-10）

`split_gen.py` / `morph_export_gen.py` / `spring_bones_gen.py` 是同一流程的
参数化版：脸部中心与半径、发色盒、裙摆规则、发链/裙骨坐标全部由各角色的
JSON 参数文件给出，不再硬编码 run-01 的数字。用 `split_gen.py <params.json>`
代替第 1 步；morph 与 spring 脚本同样读 JSON（`segmented_glb` / `out_vrm`
等字段）。手臂 −90° 修正已 baked 进 `morph_export_gen.py` 与
`spring_bones_gen.py`。run-02（Q 版）、run-03（厚涂长外套）、run-04（银发
剑客）均已用这套脚本出 VRM 并四面验证通过；run-03 的长外套 T-pose 外张是
fix3 的已知极限（见 `docs/VRM-SKIRT-FIX.md`），不要用权重编辑硬修。

## 怎么做到的

- **定位**：模型面朝 +X；脸是画在贴图上的（眼/眉/嘴没有独立几何），所以区域靠 3D 位置 + 法线 + 主骨骼权重 + 贴图颜色四者交叉判定。眼/嘴是椭圆区 + 距离上限；裙摆沿用 fix3 的规则（Y 0.34–0.64 带、核心权重 ≥0.10、半径 >0.07）。
- **分离**：glTF 层按三角形重心切分（不经 Blender 导入，避免重排顶点/重算法线出接缝）；POSITION / NORMAL / UV / JOINTS / WEIGHTS 逐字复制，**一个权重都不改**——fix3 修过的裙摆顶点因此天然不受影响。
- **morph**：blink 是眼顶点沿 Y 向中心线压缩 85% × 衰减；口型是嘴 patch 位移 + 下颌分量（嘴下方脸部顶点下移，平台衰减）。Blender 里顶点匹配须用最近邻（容差 1e-3，优先级眼/嘴 > 发 > 裙 > 身），取整字典匹配会漏顶点。

## 实测数字（run-01，双马尾）

- 分割：eyeA 181 顶点/233 面、eyeB 203/302、mouth 66/92、hair 3015/4497、skirt 796/1209、body 8288/12777，合计 19,110 面；位置/权重误差 0.00；正/背/侧渲染与原模型像素完全相同。
- blink：438 顶点，最大位移 0.0071，预览器实测眼部 2,158 px 变化。
- aa：82 顶点，最大位移 0.0094，嘴 + 下颌 249 px 变化。
- ih/ou/ee/oh：同方法扩展，见 `docs/SEGMENTATION.md`。
- 裙摆无退化：半径 0.109/0.142，与 fix3 验证值一致。

## 已知限制

- 分割规则里的眼/嘴中心、椭圆半径是按 run-01（双马尾、正面全身）调的；换角色、换发型、换脸型要重新标定中心，流程见 `docs/SEGMENTATION.md` 第 8 节。
- 眉毛留在身体网格做顶点组，没有独立成片（独立眉毛薄片做 morph 会漂浮）。
- 弹簧骨已做完（见 `spring_bones.py` 和 `docs/SPRING-BONES.md`）：发骨链 2×4 节、裙骨 6 根、碰撞体 6 个；两个坑已修——Blender RNA 集合悬空包装器会丢碰撞体编组引用（按下标重取 uuid）、three-vrm 只按连续对建弹簧关节所以链尾必须加 tip 骨。想调摆幅可改 stiffness / gravity（当前偏含蓄：裙骨 4.3°、发尾约 3 cm）。

详见 `docs/SEGMENTATION.md`（方案 + 验证）和 `docs/EXPRESSION-MTOON.md`（表情清单）。
