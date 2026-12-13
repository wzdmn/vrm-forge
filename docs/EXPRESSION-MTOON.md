# 表情与 MToon 精细化 — run-01（2026-12-10）

任务 11 的一部分：把 run-01 的 VRM 从标准 PBR 转成 MToon，并界定表情能做到什么程度。
0 Tripo 积分，全部用已有文件做；Blender 4.0.2 + VRM Add-on v4.10.5（本机 VM 重置后
用 apt 重装过 Blender，Add-on 在 `~/.config/blender/4.0/scripts/addons/` 还在）。

## 1. MToon — 成功，已设为 MVP 默认

### 做法

脚本：`mvp/work/mtoon/export_vrm_mtoon.py`（基于已验证的
`test-images/run-01/decimated-rig/export_vrm2.py`，输入是裙摆修复版 GLB
`mvp/data/models/char-run-01-rigged-fixed.glb`）。

- 材质转换必须用属性开关，不能只调转换算子：`bpy.ops.vrm.convert_material_to_mtoon1`
  只换节点树，不置 `mtoon1.enabled`；导出器只在 `enabled` 为真时才写
  `VRMC_materials_mtoon`。第一次导出因此悄悄回落成 PBR（扩展缺失），
  改成 `mat.vrm_addon_extension.mtoon1.enabled = True`（setter 内部会自己调转换）后才正确。
- 参数（v1，最终版）：
  - `shade_color_factor = 0.8` 灰，`shade_multiply_texture = base color 贴图`
    （关键：不设 shade 贴图时，three-vrm 的阴影色是纯色 shadeColor；
    白色默认值会把阴影区洗成白色，所以必须把 base color 贴图同时挂为 shade 贴图）
  - `shading_toony_factor = 0.9`、`shading_shift_factor = -0.2`（默认值）
  - `outline_width_mode = worldCoordinates`、`outline_width_factor = 0.01`、
    `outline_color_factor = 黑`、`outline_lighting_mix_factor = 1.0`
  - 法线贴图、base color 贴图原样保留；ORM 贴图被丢弃（MToon 不用金属/粗糙度）
- 另试过 v2（shade 0.9、shift 0.0，想提亮面部）：与 v1 肉眼无差别，
  面部仍在卡通阴影带里，遂保留默认值 v1。文件在 `work/mtoon/tripo-test-01-mtoon-v2.vrm`，仅作实验记录。
- `lookAt.type = 'bone'`（导出器默认值，本次显式设置）。

### 产物

- `mvp/work/mtoon/tripo-test-01-mtoon.vrm`（1.58 MB，md5 `c06741a3…`）
- `mvp/data/models/char-run-01.vrm` 已替换为 MToon 版（md5 一致，下载端点已验证返回该文件）；
  PBR 修复版备份为 `mvp/data/models/char-run-01.vrm.pbr`（md5 `08699540…`，与原修复版一致）；
  未修复原版仍在 `char-run-01.vrm.unfixed`。
- `characters.json` 里 char-run-01 加了 `"vrm_material": "MToon"`。

### 验证（预览器 three-vrm 3.3.1 + three 0.160.0，headless 截图）

- 导出 JSON 含 `VRMC_materials_mtoon`：shadeColor 0.8、shadeMultiplyTexture=base color、
  outline worldCoordinates 0.01 黑、toony 0.9、shift -0.2；lookAt type bone。
- 渲染：正面（az=270）、背面（az=90）、两侧（az=0/180）均正常——贴图完整、无变黑变白、
  黑色描边清晰、裙摆正常下垂。截图：`mvp/preview/shots/mtoon-front.png`、
  `mtoon-back.png`、`mtoon-az0.png`、`mtoon-az180.png`。
- 与 PBR 修复版同角度对比：轮廓覆盖率 0.069 vs 0.070（剪影不变、无缺失）；
  角色区平均 RGB 169→141（卡通阴影 + 黑描边所致）；近黑像素 0.032→0.186（描边）；
  近白像素 0.078→0.077（无过曝）；全图平均绝对差 3.23，仅 2.5% 像素差 >30。
- 裙摆复查（`work/mtoon/skirt_check_mtoon.py`，与 `skirt_diag3.py` 同款算法，
  含 glTF 列优先 IBM 转置）：MToon VRM 与修复版 VRM 逐项一致——
  裙摆带平均位移 0.0026、最大 0.0063、裙摆半径 0.109/0.142（GLB 0.109/0.143），
  与 fix3 验证值一致。272 个 fix3 修过的顶点在 Blender 重导出后
  零权重关节槽被清理，但有效权重不变，蒙皮结果一致。
- 注意：面部在 MToon 下比 PBR 暗一档（卡通硬阴影 + 本预览器灯光角度），
  属于 MToon 风格本身，不是贴图丢失；在 VTuber 应用里灯光不同会有差异。

## 2. 表情 — 诚实界定：真眨眼/口型做不了，头转视线可以

### 硬限制（单网格 Tripo 输出的结构性问题）

- 模型 1 个 mesh、**0 个 morph target**、65 个 Mixamo 骨骼，**没有眼球骨、眉骨、下颌骨**，
  只有 Head/Neck/Spine。
- VRM 里 18 个表情预设（aa/ih/ou/ee/oh、blink/blinkLeft/blinkRight、happy/angry/sad/
  relaxed/surprised、lookUp/Down/Left/Right、neutral）**全部 0 绑定**（无 morph、无材质色绑定）。
- VRM 1.0 的表情只能绑定 morph target、材质颜色或贴图变换，**不能绑定骨骼**。
  所以真正的眨眼和口型（aa/ih/ou/ee/oh）在本模型上做不了，硬凑出来的都是假的。
- 要做真表情必须先做**网格分割**：把眼、眉、口从单网格里分出来（或重建带 morph 的眼/口），
  再做 blink/mouth morph target。见第 4 节。

### 验证过的：表情驱动调用无报错，但零可见变化

- 预览器已接 `vrm.expressionManager.setValue(name, 1.0)`（按钮 + `?expr=` 参数）。
- 截图验证（MToon 版，正面）：happy / blink / surprised / angry / sad / relaxed
  六个与基线对比，**全图平均绝对差 0.000、差 >30 的像素 0**——设值成功但模型纹丝不动，
  与“0 绑定”的文件检查一致。截图：`mvp/preview/shots/expr-{happy,blink,surprised,angry,sad,relaxed}.png`。

### 验证过的：视线（头转 ±10°）可以

- 发现：three-vrm 3.3.1 的 VRM LookAt（bone 型）**只转眼球骨，不转头骨**
  （`VRMLookAtBoneApplier.applyYawPitch` 只处理 leftEye/rightEye），
  且本模型没有眼球骨——所以只用 `vrm.lookAt.target` 时，实测 yaw=14° 已算出，
  但头骨四元数恒为单位值，截图零变化。
- 做法：预览器在 `vrm.update(dt)` 之后直接驱动归一化头骨
  （`applyHeadLook`，欧拉角 YXZ，±10°，与 VRM rangeMap 的 outputScale 10 一致；
  这是 VTuber 应用转头的常规做法，不是 VRM 文件自带的功能）。
- 截图验证（MToon 版，正面，`?look=`）：上/下/左/右四向头部区域变化 16–20% 像素、
  平均绝对差 19–28；发丝质心验证方向正确（左移 2.8px、右移 2.2px、上抬、下俯均符合）。
  截图：`mvp/preview/shots/look2-{center,up,down,left,right}.png`。
- 预览器按钮：视线 上/下/左/右/回正；表情 眨眼/开心/惊讶/生气/难过/放松/复位
  （表情按钮已注明“当前 VRM 无绑定”）。

## 3. 弹簧骨 — 评估后决定不上，先做网格分割

- 机制两侧都具备：Add-on 有 `editor/spring_bone1/`（可导出 VRM springBone），
  three-vrm 的 `VRM.update()` 会调 `springBoneManager.update()`。
- 模型侧不具备：没有发骨/裙骨。加弹簧骨需要新建骨骼链 + 给顶点分权重。
  - 头发：中等风险。双马尾顶点可按位置 + Head 权重识别，但权重转移稍有不慎就会
    改变静止姿态，需要逐顶点验证。
  - 裙摆：**高风险**。fix3 的修复依赖精确的权重分布，把裙摆顶点权重转给新裙骨
    会重新引入位移风险，必须重做 diag3 + 渲染验证；且单网格下裙骨会连带拉动下半身，
    没有碰撞体时头发/裙摆还会穿进身体。
- 结论：**不在 run-01 上硬上**。正确顺序是先做网格分割（头发、裙摆独立成网格并各带骨骼），
  再给发骨/裙骨挂弹簧骨 + 碰撞体（胸/髋球形碰撞），最后逐角色调 stiffness/gravity/drag。
  弹簧骨是任务 11 的后续项，不应在本轮强行交付。

## 4. 下一步（按顺序）—— 2026-12-10 更新：网格分割与 blink/aa 已完成

1. **网格分割（已完成，见第 5 节）**：`segmented.glb`（6 个 primitive），渲染与原模型
   像素完全相同，裙摆无退化。
2. **blink / aa morph（已完成，见第 5 节）**：`segmented-mtoon.vrm` 已导出并在预览器
   实测验证通过（blink 眼部 2,158 px 变化，aa 嘴+下颌 249 px 变化）。
3. 发骨/裙骨弹簧骨 + 碰撞体，调参后验证（评估见第 5 节：本次不做，留到下一步独立任务）。
4. 把分割 + 表情合进 kit（`~/workspace/charakuru-study/kit/`）并推送到 `wzdmn/vrm-forge`；
   考虑把 `segmented-mtoon.vrm` 设为 MVP 默认（静止渲染与现默认像素完全相同，且多了
   blink/aa；需主代理/用户确认后执行）。
5. 其余口型 ih/ou/ee/oh：同 morph_export.py 的方法扩展（嘴 patch 形状不同），
   与弹簧骨一起排期。**（已完成，见第 6 节：ih 76 px、ou 34 px、ee 77 px、oh 176 px，
   产物 `segmented-mtoon-v2.vrm`，6 个 morph。）**

## 5. 网格分割 + 真眨眼/口型 — 完成（2026-12-10，任务二）

第 2 节的硬限制已被网格分割解除。详见
`mvp/work/segmentation/SEGMENTATION.md`（方案、区域定义、验证数字、弹簧骨评估）。

- **分割**：`segmented.glb`（3.64 MB，6 个 primitive：eyeA/eyeB/mouth/hair/skirt/body），
  19,110 个三角形逐三角形一致，位置/权重误差 0.00；正/背/侧/特写渲染与修复版 GLB
  像素完全相同（mean abs diff 0.0）。
- **blink**：`preset.blink -> blink`（index 0），438 个顶点移动，最大 |dy|=0.0071；
  预览器实测眼部 2,158 px 变化，截图可见双眼闭成细缝。
- **aa**：`preset.aa -> aa`（index 1），嘴 patch + 下颌分量，82 个顶点移动，
  最大 |dy|=0.0094；预览器实测嘴+下颌 249 px 变化，截图可见嘴张开。
- **裙摆无退化**：分割 VRM 裙摆半径 0.109/0.142（与 MToon VRM 完全一致）；
  与原 MToon VRM 蒙皮位置最近邻距离双向 max 0.0；静止渲染像素完全相同。
- **弹簧骨本次不做**：裙摆高风险（权重转移会动 fix3 成果且无碰撞体会穿腿）、
  发骨中风险、验证需多帧运动截图；分割已备好前提（独立网格），下一步独立任务做。
- 产物：`mvp/work/segmentation/segmented.glb`、`segmented-mtoon.vrm`（2.23 MB）、
  `segmented-morph.blend`、`morph_export.py`、`split.py`、`verify.py`。
- 任务 11 状态：MToon 完成；blink/aa 完成并验证通过；弹簧骨未做（评估结论见上）。
  任务 11 仍不标 done（弹簧骨 + 其余口型待做）。

## 6. 其余口型 ih/ou/ee/oh — 完成（2026-12-10）

`morph_export_v2.py`（`morph_export.py` 的扩展，blink/aa 参数未动）在
`segmented-mtoon-v2.vrm` 里加了 4 个口型 shape key，与 blink/aa 共 6 个 morph。
详见 `mvp/work/segmentation/SEGMENTATION.md` §8.6（参数表、调参迭代、验证数字）。

- **ih**：嘴角横拉 0.008 + 微张 0.005 + 下颌 0.005，82 顶点，最大 |d|=0.0077；
  预览器实测 1024 特写 **76 px** 变化（嘴区 x448–514, y530–584），嘴外 0。
- **ou**：嘴唇前凸 0.012 + 收窄 0.7/0.5 + 下颌 0.003，82 顶点，最大 |d|=0.0116；
  实测 **34 px**（x448–508, y535–582），嘴外 0。**四者中最弱**：画上去的细嘴线
  决定了前噘在静态截图里天生弱，三轮加强（收窄 0.35→0.5→0.7）收益递减
  （25→28→34 px），再加只会失真；已接受，动态 0→1 播放时比静态差分更易读。
- **ee**：嘴角横拉 0.009 + 微张 0.004 + 下颌 0.005，82 顶点，最大 |d|=0.0087；
  实测 **77 px**（x448–514, y530–584），嘴外 0。
- **oh**：张成圆形（纵向 0.007 + 收窄 0.25 + 前凸 0.002 + 下颌 0.008），82 顶点，
  最大 |d|=0.0075；实测 **176 px**（x449–523, y531–597），嘴外 0。
- **校准**：同套流程复测 blink 2,280 px、aa 253 px，与 v1 报告（2,158 / 249）基本一致。
- **静止一致**：v2 基线 vs v1 基线、vs 原 MToon VRM 基线，平均绝对差均为 0.0。
- **裙摆无退化**：半径 0.109/0.142，与 v1 和原 MToon VRM 完全一致。
- **VRM JSON**：6 个 morph target，`blink->0, aa->1, ih->2, ou->3, ee->4, oh->5`
 （node 65，weight 1.0），52 人形骨，lookAt bone，MToon 参数与 v1 逐项相同。
- 产物：`mvp/work/segmentation/segmented-mtoon-v2.vrm`（3.44 MB，
  md5 `b94f1941a8f6fa84a2f911ff29b40511`）、`segmented-morph-v2.blend`、
  `morph_export_v2.py`。v1 文件与 `mvp/data/models/char-run-01.vrm` 均未动。
- 任务 11 状态更新：口型六个预设（blink/aa/ih/ou/ee/oh）已全部完成并验证；
  只剩弹簧骨未做。

## 附：本轮改动的文件

- 新：`mvp/work/mtoon/export_vrm_mtoon.py`、`skirt_check_mtoon.py`、
  `tripo-test-01-mtoon.vrm`、`tripo-test-01-mtoon-v2.vrm`、`mtoon-export.blend`、
  `mtoon-export-v2.blend`、`mvp/EXPRESSION-MTOON.md`（本文）
- 改：`mvp/data/models/char-run-01.vrm`（→MToon，PBR 备份 `.vrm.pbr`）、
  `mvp/data/characters.json`（`vrm_material: MToon`）、
  `mvp/preview/index.html`（新增 `vrmmtoon` 模型、视线/表情按钮与 `?look=`/`?expr=` 参数）、
  `mvp/preview/shots/`（新增 mtoon/look2/expr/pbr 对比截图）
- 新：`mvp/preview/shot-tool/`（puppeteer-core 截图驱动，含 Hatch WebGL 策略文件逻辑；
  之前 /tmp 下的旧版已随 VM 重置丢失，本版放在 workspace 里持久化）
- 未动：修复版 GLB、未修复版 VRM、PBR 修复版 VRM（均有备份）；Tripo 余额未变。

## 7. 表情注册表 26 键 → 31 表情（2026-12-13，P0）

表情从「一 morph 一表情」改为部位键组合：26 个键
（目 12 + 口 9 + 眉 5，`tools/expression_registry.py` 数据层）
组合成 31 个 VRM 表情（13 preset + 18 custom）。情绪 =
目键 + 口键 + 眉键各 1.0；动眼表情 block 眨眼/视线、动口
表情 block 唇同步（override 纪律）。绑定规则：表情所需键
全部有 shape key 才导出，缺键跳过并在日志列出，绝不半绑定
（如 happy 缺笑眼键时不会拿全闭眼凑数）。

本轮落地：blink 拆成 blinkLeft/blinkRight 两个 shape key
（左右按眼中心 glTF Z 相对嘴中心判定，角色左 = -Z，已用
LeftArm 关节位置核实），morph target 6→7。已导出 11 个
表情：blink/blinkLeft/blinkRight/aa/ih/ou/ee/oh +
winkLeft/winkRight/halfBlink。其余 20 个等 P1 补形变键后
自动激活，注册表不用改。预览器加左眨眼/右眨眼按钮。

验证（2026-12-13）：run-01/run-05 重导出，像素差分确认
blinkLeft 落在角色左眼、blinkRight 落在右眼；检查点
morph 门禁更新为 7 target + 8 preset + 3 custom 全绑定。
