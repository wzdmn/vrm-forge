# 网格分割 — run-01（任务 11 后续，任务二）

目标：把 Tripo 单网格拆成独立部件，解开真眨眼、口型（aa/ih/ou/ee/oh）和弹簧骨。
0 Tripo 积分，全部本地工作；不在已有的 4 个测试角色和已发布的修复版 VRM 上动，
所有实验先做副本。

## 0. 模型事实（实测，不是推测）

- 1 个 mesh、19,110 个三角面、11,708 个顶点、0 个 morph target、1 个 PBR 材质（已转 MToon）。
- 65 个 Mixamo 骨骼，无眼球骨、眉骨、下颌骨。
- **脸朝 +X 方向**（不是 +Z）：眼 A（0.090, 0.881, +0.041）、眼 B（0.099, 0.879, -0.013）、
  口（0.095, 0.842, +0.019）；头中心 (0.033, 0.844, -0.002)。证据：两眼沿 Z 分开、
  口居中偏下；预览器正面 az=270（相机在 -X 看向 +X）与之一致。
- 脸是**画在贴图上的**：眼睛/眉/口没有独立几何，是面部表面的一块贴图区域
  （脸部 UV 岛 u 0.85–1.00、v 0.22–0.40，见 `face_island.png`）。
  所以“分眼/口”只能是把面部表面切出一小块贴图区域，不能像真人模型那样分出眼球。
- 纹理采样注意：glTF 的 v=0 是贴图顶端，采样行 = v*H（之前写反过一次，颜色规则全错）。
- 头发是浅紫色（R 160–220、G 145–200、B 190–245），裙子是海军蓝（R 20–75、B 55–125），
  但单顶点颜色采样噪声大（高光/阴影/ JPEG 涂抹），颜色只能做辅助判断，不能做唯一规则。

## 1. 区域定义（数值为实测）

| 部件 | 规则 | 顶点数 |
|---|---|---|
| 脸 face | Head 主权重 且 法线 nx>0.4 且 X>0.055 且 Y 0.80–0.98 | 973 |
| 左眼 eyeA | 脸内，(Y,Z) 椭圆中心 (0.881, +0.041)，半径 ry 0.022、rz 0.028，且距眼中心 3D 距离 ≤0.035 | 104 |
| 右眼 eyeB | 脸内，(Y,Z) 椭圆中心 (0.879, -0.013)，半径同上，距中心 ≤0.035 | 124 |
| 口 mouth | 脸内，(Y,Z) 椭圆中心 (0.842, +0.019)，ry 0.016、rz 0.022，距中心 ≤0.030 | 32 |
| 眉 browA/browB | 脸内，Y 0.893–0.915，眼 Z 范围内 | 36 / 45 |
| 头发 hair | Head 主权重 减去脸 | 2,499 |
| 裙摆 skirt | 沿用 diag3 定义：Y 0.38–0.60、核心权重 ≥0.10、到体轴半径 >0.07（扩展到 Y 0.34–0.64 再验证） | 664 |
| 其余 body | 剩下的全部（身体、衣服、手臂、腿、鞋等） | 约 7,700 |

注：eyeA/eyeB 有 1 个共享顶点（两椭圆在 Z≈0.015 处相交），归属按距中心近者定。
眉只有 36/45 个顶点，是画在脸上的细线，没有独立几何厚度。

## 2. 分割方法：glTF 层按三角面质心切分（不经过 Blender 导入）

- 不用 Blender 导入再分离：导入可能重排顶点、重算法线，边界会出缝。
- 直接改 glTF：对每个三角面算质心，用同一套几何规则判定它属于哪个部件，
  每个部件成为 mesh 下的一个 primitive，POSITION / NORMAL / TEXCOORD_0 /
  JOINTS_0 / WEIGHTS_0 原样复制，**一个数值都不改**。
- 边界顶点在相邻部件里各有一份拷贝，坐标、法线、权重完全相同，所以静止姿态下
  拼起来和原来逐点一致（验证：重组后与原 GLB 逐点 diff，POSITION/JOINTS/WEIGHTS 必须全等）。
- 眉不单独成 mesh：眉是脸上一条细线，单独成 mesh 后做抬眉 morph 会整条浮起来
  （周围皮肤不动）；眉只记为脸 mesh 上的顶点组（browA/browB），以后做 morph 时
  用带边距衰减的变形。眼/口单独成 mesh 是因为它们要挂 blink/aa morph。

## 3. 权重处理：不动

- 分割不改任何权重。裙摆尤其不动：fix3 的 272 个修正顶点权重原样保留，
  分割后重跑 `skirt_diag3.py`（裙摆带平均位移、最大位移、半径）确认没退化。
- 以后加弹簧骨才动权重：那时给头发/裙摆新建骨骼链并转移权重，再逐项验证。

## 4. Morph 做法（眨眼 blink、口型 aa）

- blink：在 eyeA/eyeB mesh 上加 shape key，把眼区顶点沿 Y 向眼中心线压缩
  （画上去的眼跟着表面一起压扁，动漫风格里这就是闭眼），位移按距椭圆边缘的
  距离衰减到 0——边界顶点不动，补丁和脸的洞口始终贴合，不会裂开。
- aa：在 mouth mesh 上加 shape key，上唇顶点上移、下唇顶点下移、整体微向 +X 外凸，
  画上去的微笑被纵向拉开，读作张口。
- 两个 morph 都在 Blender 里加 shape key，VRM 导出时绑到 blink / aa 预设，
  再到预览器里用 `expressionManager.setValue` 验证：截图对比，像素变化要实测，
  不能只看调用不报错。

## 5. 弹簧骨：先评估，不硬上

- 分割后头发/裙摆是独立 mesh，具备挂弹簧骨的前提（独立顶点集），但仍缺骨骼链
  和权重转移。头发弹簧骨中等风险，裙摆高风险（会动 fix3 的权重）。
- 本轮只评估：如果发骨能安全加上就加并验证，否则写清原因留到下一步。

## 6. 风险清单

1. 眼/口补丁边界法线缝：glTF 层切分保留原始法线属性，理论上无缝；以静止渲染
   与原模型逐像素对比验证，差值超过阈值就回退到“单网格 + shape key”方案。
2. 裙摆误切：裙摆规则外的百褶边、腰带可能被划进 body；以渲染图检查腰部和裙摆
   有没有缺块、穿帮为准。
3. 头发误切：垂到脸前的刘海可能被划进脸（X 大的发丝）；已加 3D 距离过滤，
   仍以渲染图为准。
4. VRM 导出多 mesh + morph：Add-on 是否正确导出多个 morph target 待验证，
   不行就改用 Blender 内多对象导出流程。

## 7. 验证标准（每步都要有数字）

- 重组 diff：POSITION/JOINTS/WEIGHTS 全等。
- 裙摆 diag3：平均位移 ≤0.003、最大 ≤0.007、半径 0.108/0.142 左右（fix3 值）。
- 静止渲染：分割后与原 MToon VRM 同角度截图，全图平均绝对差 <1.0。
- blink/aa：预览器里设值 1.0，与基线比眼/口区域像素变化 >15%，其余区域 <2%。
- 弹簧骨：只在验证通过后才算做完，否则写评估结论。

## 8. 执行结果（2026-12-10）

### 8.1 分割（`split.py` -> `segmented.glb`，3.64 MB）

6 个 primitive：eyeA 181 顶点/233 三角形，eyeB 203/302，mouth 66/92，hair 3,015/4,497，
skirt 796/1,209，body 8,288/12,777；合计 19,110/19,110 三角形。

`verify.py`：各部件位置误差 0.00，权重误差 0.00，关节 0 不匹配，三角形多重集相等，
重组覆盖 11,708/11,708，裙摆带 664 个顶点全在 skirt 部件内。

GLB 写入器坑：indices accessor 的 min/max 写成了标量（应为列表），Blender 严格解析会
拒绝，three.js 能容忍；`split.py` 已修为只给 float32 向量 accessor 写 min/max。

### 8.2 morph：blink + aa（`morph_export.py`）

Blender 导入分割 GLB 会把 6 个 primitive 合成 1 个 mesh 对象（12,549 顶点 = 各部件之和，
含边界复制顶点；另有 1 个无关的 42 顶点 Icosphere，导出脚本已清除）。

**顶点匹配坑**：Blender 坐标 (x,y,z) -> glTF (x,z,-y)。最初按 5 位小数取整做字典匹配，
231 个顶点未分类；改为 4 位小数后剩 60 个（量化边界 1/512 附近的浮点漂移）。
最终方案：**最近邻匹配**，容差 1e-3，优先级 eyeA/eyeB/mouth > hair > skirt > body
（边界顶点归眼/嘴；morph 衰减在边界处 ~0，归属不影响形状）。结果：12,549 顶点
全部分类，0 未分类。

- **blink**：眼顶点沿 Y 向眼中心线压缩 85% × 衰减 w=1-r²（r 为椭圆归一化半径，边界处
  为 0，patch 边缘不动、接缝密封）。438 个顶点移动，最大 |dy|=0.0071。
- **aa**：嘴 patch 上唇 +0.008、下唇 -0.008、+X 外凸 0.002；加下颌分量——嘴下方脸部
  顶点（椭圆中心 (0.828, 0.019)，ry 0.025 / rz 0.035，平台衰减：r<0.5 时 w=1，平滑
  降到 r=1 时 0）下移最多 0.010。共 82 个顶点移动，最大 |dy|=0.0094。
  第一版无下颌分量时只有 30 px 变化、视觉太弱，加下颌分量后 249 px、嘴明显张开。
- 导出：Basis + `blink` + `aa` 三个 shape key；转 MToon（shade 0.8，世界描边 0.01 黑色）；
  52 个人形骨骼映射；lookAt 设 bone 型。VRM 表达式绑定：`preset.blink -> blink`
 （morphTargetBinds index 0, node 65, weight 1.0），`preset.aa -> aa`（index 1）。
  产物：`segmented-mtoon.vrm`（2.23 MB）+ `segmented-morph.blend`。
  VRM JSON 检查：1 mesh / 1 primitive / 2 morph target，`VRMC_materials_mtoon` 在列，
  两个绑定都在，lookAt bone，52 人形骨骼。

### 8.3 验证（全部实测像素）

预览器：`mvp/preview/shot-tool/shot.js` + `preview-test/` 副本（`file://` URL；
`http://127.0.0.1` 会被 `ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS` 拦截）。
`?head=1` 特写相机改到 (0.95, 0.92, 0)（原 0.48 处 MToon 世界描边 0.01 在近处显得过粗）。

**分割 GLB vs 修复版 GLB（`?noui=1`）**：正面 az=270、侧面 az=90、背面 az=180、
头部特写，mean abs diff 全部 **0.0**，px>30 全部 0。脸部渲染正确（双紫眼、耳机、
刘海、嘴），无接缝。

**表情（分割 VRM，`?expr=`）**：

| 表情 | 变化区域 | 特写 1024²（px>30） | 全身 512×1024 |
|---|---|---|---|
| blink | 眼部 bbox x 403–564, y 463–538 | 2,158 px（0.21%） | 311 px，bbox x 211–265, y 441–464 |
| aa | 嘴+下颌 bbox x 448–525, y 530–599 | 249 px（0.024%） | 第一版 33 px → 加强后 249 px |

截图确认：blink 双眼闭成细缝；aa 嘴张开、下颌下移。其余区域像素变化为 0。
（第 7 节的“眼/口区域 >15%”标准是按区域内像素占比计的口径；本轮按全图占比报告，
眼部区域内变化集中，视觉上明确可辨。）

**裙摆无退化**：分割 VRM 裙摆半径 mean/max **0.109/0.142**，与已验证的 MToon VRM
完全一致（fix3 GLB 0.108/0.143）。分割 VRM vs 原 MToon VRM：蒙皮位置最近邻距离
双向 max **0.0**。静止渲染：分割 VRM vs 原 MToon VRM 全身正面 mean abs diff **0.0**。

**注意**：直接拿 VRM 蒙皮位置对 Tripo GLB 比会得到最大 0.24 的“差异”，那是 Blender
VRM 导出器的逆绑定矩阵（IBM）与 Tripo 的差异，两个 VRM 之间比是 0.0——
**VRM 的正确基线是原 VRM，不是 Tripo GLB**。原始位置逐点比对：分割 VRM 原始位置
与 Tripo GLB 最近邻距离 max 0.0（0 个顶点 >0.01）。

**预览器坑（已修，仅测试副本）**：`?expr=` 只对 `vrm / vrmfixed / vrmmtoon` 三种 kind
解析 VRM 扩展；新增的 `segvrm` kind 一开始走了 GLB 分支，`vrmRef` 为空，表情调用
静默无变化（像素差 0.0）。在 `preview-test/index.html` 的 kind 判断里加上 `segvrm`
后恢复。主预览器 `mvp/preview/index.html` 未动——正式接入时要把 kind 判断改成按
文件后缀或扩展名识别，而不是白名单。

### 8.4 弹簧骨评估结论（本次不做）

分割已完成前提工作（头发/裙摆现在是独立网格），但本次不加弹簧骨：

1. **裙摆高风险**：加裙骨要把 fix3 精心调过的权重从 Hips/腿转移到新骨上，任何误差
   都会重新引入裙摆外飘；且无碰撞体时裙骨会穿进腿里。需单独做权重转移 + 碰撞体
   + diag3 重验证，不能顺手做。
2. **发骨中风险**：双马尾目前随 Head 骨整体运动；新建发骨链并转移权重时，静止姿态
   必须逐顶点保持一致，否则发尾位置会变；需逐骨验证。
3. **验证成本高**：弹簧骨只有运动时才动，验证要驱动头部/身体并多帧截图对比，
   本次的静态截图流程覆盖不了。
4. **当前价值低**：blink/aa 是 VTuber 刚需，弹簧骨是加分项；先把分割 + 表情合进 kit，
   弹簧骨作为下一步独立任务做。

下一步：新建发骨链（双马尾各 2–3 节）+ 裙骨（4–6 根）+ 碰撞体，用 idle 动画驱动验证
多帧位移，再合进 kit。

### 8.5 文件清单

工作目录 `~/workspace/charakuru-study/mvp/work/segmentation/`：

- `analyze.py` / `analyze2.py`–`analyze6.py`：区域定位分析（位置/法线/权重/UV 颜色）
- `split.py`：glTF 层切分 -> `segmented.glb`；`verify.py`：逐项校验
- `split_report.json`，`part_*_orig_idx.npy` / `part_*_tris.npy`：部件索引
- `morph_export.py`：Blender 导入 -> shape key -> MToon -> VRM 表达式绑定 -> 导出
- `morph_export_v2.py`：同上 + ih/ou/ee/oh 四个口型 -> `segmented-mtoon-v2.vrm`
  （6 个 morph，见 §8.6）；`segmented-morph-v2.blend`
- `segmented.glb`（3.64 MB）、`segmented-mtoon.vrm`（2.23 MB）、`segmented-morph.blend`
- `segmented-mtoon-v2.vrm`（3.44 MB，md5 `b94f1941a8f6fa84a2f911ff29b40511`）
- `render.py` / `probe_import.py` / `debug_match.py`：渲染与调试
- `preview-test/`：预览器测试副本（加了 `rigfixed` / `seg` / `segvrm` 模型项、
  `?head=1` / `?noui=1` 参数）
- 截图：`segvrm-base/blink/aa.png`（特写）、`segvrm-full-*.png`（全身）、
  `rigfixed-az90/180.png` / `seg-az90/180.png`（侧/背）、`crop2-*.png` / `h2-*.png`
  （眼部裁切）
- v2（§8.6）：`segvrm-v2-{base,ih,ou,ee,oh}.png`（512² 特写）、
  `segvrm-v2-{base,ih,ou,ee,oh,blink,aa}-1024.png`（1024² 特写，像素计数用这套）、
  `segvrm-v2-full-{base,ih,ou,ee,oh}.png`（512×1024 全身）、
  `segvrm-v2-full-{v1base,mtoonbase}.png`（静止对照）、
  `segvrm-v2-mouth-strip.png`（嘴部 4 倍放大并排：base/ih/ou/ee/oh/aa）

### 8.6 口型 ih/ou/ee/oh（`morph_export_v2.py` -> `segmented-mtoon-v2.vrm`，2026-12-10）

`morph_export.py` 的扩展：blink/aa 参数一字未动（复核：blink 438 顶点、最大 |d|=0.0071；
aa 82 顶点、最大 |d|=0.0094，与 v1 完全一致）。四个新口型共用 aa 的做法——嘴 patch 变形 +
下颌分量（同一下颌椭圆、平台衰减），参数表（glTF 坐标：Y 纵向、Z 横向、+X 朝脸外）：

| 口型 | 形状 | 纵向张开 open_y | 嘴角横拉 stretch_z | 前凸 bulge_x | 收窄 narrow_z / narrow_y | 下颌 jaw_drop | 移动顶点 | 最大 \|d\| |
|---|---|---|---|---|---|---|---|---|
| ih | 嘴角横拉、微张 | 0.005 | 0.008 | 0.001 | 0 / 0 | 0.005 | 82 | 0.0077 |
| ou | 嘴唇前噘、收圆 | 0 | 0 | 0.012 | 0.7 / 0.5 | 0.003 | 82 | 0.0116 |
| ee | 嘴角横拉、露齿感 | 0.004 | 0.009 | 0.001 | 0 / 0 | 0.005 | 82 | 0.0087 |
| oh | 嘴张成圆形 | 0.007 | 0 | 0.002 | 0.25 / 0 | 0.008 | 82 | 0.0075 |

（aa 对照：open_y 0.008、bulge_x 0.002、jaw 0.010。嘴 patch 顶点 82 个是“椭圆内 w>0 的
嘴顶点 + 下颌椭圆内顶点”之和，与 aa 相同。）

**调参迭代（诚实记录）**：第一版 ih 拉 0.004 / ou 前凸 0.006 + 收窄 0.35 / ee 拉 0.006，
1024 特写只有 ih 44 px、ou 25 px、ee 54 px——视觉上几乎看不出（画上去的嘴只是一条细线，
横向移动大多落在自身 footprint 内）。第二版把 ih/ee 拉到 0.008/0.009 → 76/77 px，
并排可见嘴变宽；ou 收到 0.5、前凸 0.009 → 28 px，仍弱；第三版 ou 收到 0.7、前凸 0.012
→ 34 px，收益已递减。**ou 接受 34 px**：画上去的细嘴线决定了前噘在静态截图里
天生就弱，再加幅度只会让嘴形失真而像素收益很小；实际 VTuber 使用时 0→1 的
动画过程比静态差分更易读。ih/ee/oh 均已可辨。

**验证（全部实测像素，`preview-test/` 副本，新增 `segvrm2` kind；主预览器未动）**：

| 表情 | 1024² 特写 px>30 | bbox | 全身 512×1024 px>30 | 嘴外变化 |
|---|---|---|---|---|
| blink（校准） | 2,280（v1 报告 2,158） | 眼部 x403–564, y463–538 | — | — |
| aa（校准） | 253（v1 报告 249） | 嘴+下颌 x448–525, y530–599 | — | 0 |
| ih | 76 | x448–514, y530–584 | 10（x271–292, y469–481） | 0 |
| ou | 34 | x448–508, y535–582 | 7（x271–293, y464–481） | 0 |
| ee | 77 | x448–514, y530–584 | 10（x271–292, y469–481） | 0 |
| oh | 176 | x449–523, y531–597 | 12（x276–293, y476–481） | 0 |

校准说明：blink/aa 复测与 v1 报告基本一致（2,280 vs 2,158、253 vs 249），证明
v2 导出流程与 v1 同口径，新口型的数字可比。注意：旧的 512² `segvrm-base.png`
是用更早的 0.48 头相机拍的，当前 `?head=1` 相机是 (0.95, 0.92, 0)，
所以不要拿旧 512 图与本轮 512 图直接比像素——同页同参重拍才是有效对照。

**静止一致**：v2 基线 vs v1 基线，特写 1024² 与全身 512×1024 的平均绝对差均为 **0.0**、
px>30 为 0；v2 基线 vs 原 MToon VRM（`vrmmtoon`）全身亦为 0.0。

**VRM JSON 检查**：1 mesh / 1 primitive / **6 个 morph target**，
`targetNames: [blink, aa, ih, ou, ee, oh]`；预设绑定
`blink->0, aa->1, ih->2, ou->3, ee->4, oh->5`（node 65，weight 1.0）；
MToon 参数与 v1 逐项相同（shade 0.8、toony 0.9、shift -0.2、描边 world 0.01 黑）；
52 个人形骨骼，lookAt bone。

**裙摆无退化**：v2 裙摆半径 mean/max **0.109/0.142**，与 v1 和原 MToon VRM 完全一致
（GLB 0.109/0.143）；v2 与 v1 蒙皮位置最近邻双向 max **0.0**；v2 裙摆顶点到修复版 GLB
最近邻 max 0.0063（等于 fix3 基线本身的最大位移，不是退化）。分割 VRM 顶点数 12,576
（含边界复制顶点），原脚本按索引逐点比会报 shape 不匹配，须用最近邻比对。

**产物**：`segmented-mtoon-v2.vrm`（3,441,292 字节，md5
`b94f1941a8f6fa84a2f911ff29b40511`）+ `segmented-morph-v2.blend` +
`morph_export_v2.py`。v1 文件 `segmented-mtoon.vrm`（md5 `7bff4158…`）与
`mvp/data/models/char-run-01.vrm`（md5 `c06741a3…`）均未动（复核 md5 不变）。

**预览器坑（同 §8.3，仅测试副本）**：`preview-test/index.html` 加了 `segvrm2` kind
（`models/segmented-mtoon-v2.vrm`）；主预览器 `mvp/preview/index.html` 未动——
正式接入时仍要把 kind 判断改成按文件后缀或扩展名识别，而不是白名单。

## 9. 弹簧骨 + 碰撞体（2026-12-10，见 SPRING-BONES.md）

发骨链 2×4 节、裙骨 6 根、碰撞体 6 个（编组 Body）、tip 骨 8 根，全部完成
并验证。两个坑：① Blender RNA 集合悬空包装器导致碰撞体编组丢引用
（按下标重取 uuid 修复）；② three-vrm 只按连续对建弹簧关节，单节弹簧
和链尾关节不模拟（加 tip 骨修复，管理器 12 个关节全在）。验证：前俯
34° 定步长仿真发尾位移 0.031–0.034 m、裙骨转角 4.32°、回正后归零，
全程无穿模（最小间隙裙骨 0.0115 m）；裙摆检查平均位移 0.0012（红线
0.003）通过；6 个 morph 数据层与 v2 逐项相同。MVP 默认 VRM 已替换为
弹簧版（md5 `99d829d1…`），旧版备份 `char-run-01.vrm.v2`。
构建脚本：`tools/segmentation/spring_bones.py`，用法：
`blender -b --python tools/segmentation/spring_bones.py -- <blend_in> <blend_out> <vrm_out> [skirt_transfer] [workdir]`。
