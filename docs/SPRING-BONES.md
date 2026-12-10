# 弹簧骨 + 碰撞体（2026-12-10）

run-01（双马尾少女）的弹簧骨与碰撞体已完成并验证，0 Tripo 积分（全本地）。
构建脚本：`spring_bones.py`（输入 `segmented-morph-v2.blend`，输出
`segmented-spring.blend` + `segmented-spring.vrm`）。
MVP 默认 VRM 已替换为弹簧版（旧版备份 `char-run-01.vrm.v2`，md5 `b94f1941…`）；
新版 md5 `99d829d12d7f192ef5a59de5782d36b7`，3.45 MB，87 节点。

## 结构

| 部分 | 内容 |
| --- | --- |
| 发骨链 | 双马尾各 4 节：HairR1–4 / HairL1–4，挂在 Head 下，stiffness 1.0 / gravity 0.2 / drag 0.5 / hitRadius 0.015；权重从原头发权重按链上位置分段线性转移（2,279 顶点） |
| 裙骨 | 6 根：SkirtFront / FrontR / BackR / Back / BackL / FrontL，挂在 Hips 下，stiffness 2.0 / gravity 0.3 / drag 0.5 / hitRadius 0.02；每根裙骨 60% 权重转移到最近的两根裙骨、40% 保留原权重（fix3 的 272 个修正顶点按比例保留） |
| 末端骨 | 8 根 tip 骨：HairR4 / HairL4 + 6 根 Skirt*Tip，无顶点权重，仅作弹簧尾端参考（见下“two-vrm 末关节”） |
| 碰撞体 | 6 个球体：Hips r0.07 / Spine r0.07 / LeftUpLeg r0.055 / RightUpLeg r0.055 / LeftArm r0.045 / RightArm r0.045，编组 “Body”，8 根弹簧全部引用 |

## 两个坑（都已定位根因并修复）

### 1. 碰撞体编组导出只有 2 个——Blender RNA 集合的悬空包装器

现象：脚本里建了 6 个碰撞体、编组引用 6 个，保存后编组只剩 LeftArm / RightArm
两个引用；前四个的 `collider_uuid` 在赋值时就被清空。

根因：Blender 的 `CollectionProperty.add()` 可能重分配底层数组，使之前
`add()` 返回的 Python 包装器悬空；之后再读悬空包装器的属性会读到垃圾
（实测：uuid 前 8 位相同、后半不同；继续读甚至直接段错误崩溃）。
脚本把 6 个碰撞体包装器存在列表里、建完才读 `c.uuid` 赋给引用，读到的
是垃圾 uuid，`collider_uuid` 的 update 回调查不到对应碰撞体就把它清空。

修复（`spring_bones.py`）：绝不在多次 `add()` 之后读旧包装器。
建完后按下标重新取：`[sb.colliders[i].uuid for i in range(len(sb.colliders))]`，
读完立即用（字符串可安全保存）；编组 uuid 也在创建后立即存成字符串。
复现与验证脚本：`/tmp/spring_repro8.py`（6 个引用保存+重开后全部存活）。

### 2. three-vrm 不模拟单节弹簧和链尾关节——必须加 tip 骨

现象：第一版导出后，运动测试里裙骨转角恒为 0.03°（等于没动），发链只有
HairR1/R2 在动；探查 `vrm.springBoneManager.joints` 只有 4 个（应为 12 个）。

根因：three-vrm 3.3.1 的 VRM 1.0 弹簧加载按**连续对**建关节——
`joints[i]` 的骨 + `joints[i+1]` 的骨作它的 child（尾端参考）。
链的最后一节没有“下一个”，不建关节；单节弹簧（裙骨只有 1 节）一个
对子都没有，整根弹簧直接不存在。链尾关节本身不动，靠父关节带动。

修复：每条链末尾加一根 tip 骨（无权重，仅作尾端参考）——发链
HairR4/HairL4（沿末节方向延长 0.04），裙骨各加 `Skirt*Tip`（沿骨方向
向下 0.05）。弹簧关节表随之变为发链 4 节、裙骨 2 节。
修复后管理器里 12 个关节全在（发链各 3 节 + 裙骨各 1 节），骨长合理
（发段 0.08–0.13、裙骨 0.201）。

## 验证数字（2026-12-10）

### 运动验证：定步长仿真（`preview-test/motion-test.html` + `motion-check.js`）

以 1/60 s 步进 `vrm.update()`、60 Hz 采样 211 点，排除渲染帧率干扰。
动作：root 前俯 0→−0.6 rad（约 34°，0.3 s 平滑）→ 保持 1.2 s → 回正 →
保持到 3.5 s。注：绕 Y 偏航不改变重力在中心骨局部系的方向，弹簧无
响应（实测 lag=0），所以改用前俯。

| 跟踪点 | 发尾/裙骨最大位移（lag） | 最大转角 | 回正后 |
| --- | --- | --- | --- |
| HairR_tip（HairR3） | 0.0309 m | 4.09° | 0°（t=3.5 s） |
| HairL_tip（HairL3） | 0.0337 m | 4.68° | 0° |
| SkirtFront | 头不动（单节骨），转角 4.32° | 4.32° | 0.03° |
| SkirtBack | 同上 | 4.32° | 0.04° |

摆动过程无超调、无持续振荡（drag 0.5 阻尼较强，属预期内），前俯保持
期间维持在新平衡点，回正后回到基线。裙骨摆幅约 4.3°，与刚度/重力比
（2.0/0.3）估算的 ~5° 一致。

穿模检查（跟踪点到最近碰撞球表面的最短距离，全程 211 采样）：
发尾 ≥0.105 m，裙骨 ≥0.0115 m（SkirtFront）/ 0.0189 m（SkirtBack），
全部为正，无穿入。前俯静置截图（`motion_pitch45.png`）目视：马尾
垂直下垂、裙摆自然，无穿模。

### 裙摆检查（最近邻版，`skirt_check_nn.py`）

与 fix3 的 GLB 参考对比（裙带 Y 0.38–0.60、半径 >0.07、598 顶点）：

|  | 平均位移 | 最大位移 | 半径 均值/最大 |
| --- | --- | --- | --- |
| GLB 参考 | — | — | 0.109 / 0.143 |
| 现默认 v2（对照） | 0.0024 | 0.0063 | 0.109 / 0.141 |
| 弹簧版 | **0.0012** | 0.0063 | 0.109 / 0.141 |

红线平均位移 ≤0.003：**通过**（且优于 v2 对照）。Blender 内静姿检查：
max diff 0.000000，0 顶点移动 >1e-4。

### 静止渲染对比（`shot.js` + 前视图）

弹簧版 vs v2：变化像素 10,486（>30），均值绝对差 1.33——全部是弹簧在
重力下静置下垂（马尾由外翘改为下垂、裙摆微沉），脸部（y<300）仅 2 像素
变化；6 s vs 1.5 s 两张截图仅差 445 像素，证明已达稳定平衡、无持续
坍落。静姿本身（Blender 蒙皮）与 v2 逐顶点一致，渲染差异只来自实时的
弹簧下垂，是弹簧骨的预期效果。

### 表情复查（6 个 morph）

数据层：6 个 morph 目标的位置增量与 v2 **逐项相同**（blink 最大增量
0.0071/453 顶点；aa/ih/ou/ee/oh 各 82 顶点，最大增量 0.0075–0.0116）。
像素层（头特写 + 眼/口 ROI，噪声基线眼 0 / 口 16 像素）：
blink 眼区 1,849 像素，ou 口区 114 像素（>10），全部 6 个仍有可见变化。
ou 在上一版测量中曾接近噪声基线（14 像素），本次 114 像素，属测量
帧间抖动；以数据层相同为准，6 个 morph 均保留。

## 文件

- `spring_bones.py`——构建+导出+自检（静姿、弹簧/碰撞体 JSON 摘要）
- `segmented-spring.blend` / `segmented-spring.vrm`——弹簧版 blend 与 VRM
- `preview-test/motion-test.html`——定步长运动验证页（`?pose=pitch45` 前俯截图）
- `preview-test/index.html`——已加 `segspring` 模型入口
- `shot-tool/motion-check.js` / `morph-check.js` / `probe_springs.js`——运动驱动、表情驱动、弹簧管理器探查
- MVP 默认：`mvp/data/models/char-run-01.vrm`（弹簧版），备份 `char-run-01.vrm.v2`
