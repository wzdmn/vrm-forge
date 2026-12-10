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

## 4. 下一步（按顺序）

1. **网格分割**（前置，解开真表情 + 弹簧骨）：眼/眉/口、头发、裙摆从单网格分离；
   方案可选：Blender 里按 UV/顶点组手工分 + 补权重，或换用带分割能力的生成管线。
   成本：0 Tripo 积分（本地 Blender 工作），但工作量大、需逐角色验证裙摆权重。
2. 在分割后的网格上做 blink morph（眼睑缩放/闭合）与口型 morph（aa/ih/ou/ee/oh），
   再导出 VRM 验证表情驱动。
3. 发骨/裙骨弹簧骨 + 碰撞体，调参后验证。
4. 把表情/弹簧骨做进 MVP 流水线：rigged GLB → skirt_fix3 → 分割 → VRM 导出
   （MToon + 表情 + 弹簧骨）→ 预览器验证。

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
