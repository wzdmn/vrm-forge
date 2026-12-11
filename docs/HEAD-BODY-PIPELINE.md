# 头身拼装角色全管线（2026-12-11）

拼装 GLB（见 `ASSEMBLY.md`，2 网格、无蒙皮、2,088,938 面、107 MB）已走完
减面 → 绑骨 → fix3 → 分割 → 表情 → MToon → 弹簧骨 → 导出 VRM，
成品入库 MVP 角色库（`char-assembled`，19,378 面，7.51 MB，
md5 `25501ada343b4ac2a068707400817bf5`）。全程只花 **25 Tripo 积分**
（绑骨），余额 615 → 590，低于原计划 60 积分预算，原因是减面改本地做。

## 1. 减面改本地：上传上行限制

原计划上传拼装 GLB 走 Tripo 减面（35 积分）。Tripo API 的 decimate / rig
`input` 接受 task_id、file_token（先 `POST /v3/files` 上传）或 URL，多网格
本身不是障碍；障碍是网络：实测本机到 Tripo 上行约 38 KB/s，107 MB 文件
传 4–9 分钟被服务器掐断（urllib 三次 SSL EOF、curl 517 s connection reset）。
几何占 102.7 MB、贴图仅约 5 MB，压贴图没用。

改道：**本地 Blender 减面（0 积分）→ 上传减完的小文件 → Tripo 绑骨
（25 积分）**。脚本 `tools/head-body/decimate_local.py`：

- Blender Decimate collapse 逐网格：head ratio 0.0185、body ratio 0.0057；
- 脸部顶点组保护（脸中心半径 r_in 0.035 / r_out 0.07 余弦衰减），
  保住眼睛/嘴的 morph 顶点密度。注意实测 Blender Decimate 顶点组方向：
  weight 1 = 完全减面、weight 0 = 保留，必须 `invert_vertex_group=True`
  才是“保护”（第一版写反，脸部顶点 4,721 → 29 被毁）。
- 结果：head 594,907 → 11,005 面，body 1,494,031 → 8,515 面，
  总 19,520 面、16,203 顶点、5.66 MB，decimate 检查点 3/3 PASS；
  脸部区域保留 2,839 顶点。四面截图贴图完好。

减完的 5.66 MB 上传成功（curl 重试版 384 s），拿到 file_token。

## 2. 绑骨（25 积分）

- 免费 rig-check：任务 `f74b5c89-0399-4c98-8cb8-be19cbeaca6c`，
  riggable=true、rig_type=biped、0 积分。
- 绑骨任务 `0f20ce47-6362-4be6-9869-bade38736a32`，47 s，
  余额 615 → 590。产物 2 网格（body 7,939 顶点 / 8,515 面，
  head 8,264 顶点 / 11,005 面）共用 1 个 skin、65 关节 Mixamo 骨骼，
  坐标帧与 run-01 一致（Y ∈ [0,1]，Hips 0.541、Head 0.842）。
  rig 检查点 PASS。

## 3. 裙摆修复：panel 规则 + 接缝切除

原 fix3（核心权重 ≥0.10 规则）修了 619 个顶点，但 T-pose 下角色右侧
仍拖一条藏青长片：裙侧片 140 个藏青顶点核心权重约 0、手臂/手权重约 1.0，
被 fix3 的 core 规则跳过，T-pose 被手拖走（蒙皮三角形边长达 0.249 m）。
裙摆复查指标只采样 Hips/UpLeg 主导顶点，看不见这片——度量盲区，
与 run-03 外张同类（见 `VRM-SKIRT-FIX.md`）。

新脚本 `tools/skirt_fix_asm.py` = fix3 core 规则 + **panel 规则**
（藏青色、Y 0.36–0.62、X ≥ −0.01、|Z| ≤ 0.13、手臂权重 >0.5、
core <0.10 的顶点，手臂权重转 Hips + 同侧 UpLeg 各半；颜色+区域排除
肤色手/前臂与脑后双马尾）。

但 body 网格在前臂/手贴裙处是**融合网格**：panel 顶点与手顶点共享
三角形，只改权重会把融合三角形拉成翼片（边长达 0.349 m）。最终修法再加
**接缝切除**：删除连接「手臂主导（>0.5）顶点」与「核心主导（>0.5，
含 panel）顶点」的裙带三角形，共切 142 个，面数 19,520 → 19,378；
弹簧裙骨权重转移同时跳过手臂主导顶点（跳过 37、转移 1,650）。
切口在手/裙接触面下，四面截图不可见。

fix3 检查点同步校准并注释：改动带改回脚本记录的 0.36–0.62
（8 个裙腰顶点 Y 0.6139–0.6199、核心权重 0.89–0.95 是合法修正，
旧门禁带 0.38–0.60 是按 run-01 观测校准的窄带）；改动顶点须
core ≥0.10 **或** panel（手臂权重 >0.5）；面数允许接缝切除减少 ≤300。
最新 fix3 门禁 7/7 PASS（changed=759=619 core+140 panel，cut=142，
裙半径 mean 0.105 / max 0.136，位置未动）。

## 4. 分割 / 表情 / MToon（2 网格适配）

- `tools/segmentation/split_asm.py`：逐网格用各自材质贴图分类，同一套
  规则每网格跑；眼/嘴只在 head 网格选（body 网格颈前会误入嘴椭圆）。
  eyeA 858 三角形、eyeB 34（左脸顶点约 7 倍稀疏，须更宽椭圆）、
  mouth 69（下巴/嘴权重主导骨是 Spine2 不是 Head——单独生成头部的
  后果，mouth 规则须允许 dom ∈ {Head, Neck, Spine2}）、
  hair 10,537（双马尾在 body 网格）、skirt 约 1,4xx。split 检查点 6/6 PASS。
  参数示例见 `tools/head-body/params/split_params.json`。
- `tools/segmentation/morph_export_asm.py`：Blender 里 body/head 两对象
  各加 Basis + blink/aa/ih/ou/ee/oh 六 shape key（body 对象下巴/颈顶点
  也要随 jaw 动，否则头身接缝张开）；MToon 两材质都转；−90° 手臂修正
  遍历全部网格对象 + shape key。morph 检查点 9/9 PASS
  （VRM 1.0、52 人形骨、targets/prim [6,6]、双臂 cos 1.0、
  肘 ±0.179 m、裙摆复查 mean 0.002）。
- 裙摆复查朝向检测修复：旧检测靠 Head 骨 +Y 倾斜，本角色头骨竖直时
  失效误报（mean 0.0313，实际约 0.001）。新检测用肩线轴判帧
  （肩沿 X = VRM 帧面朝 ±Z，沿 Z = GLB 帧面朝 +X）、脚趾方向判朝向
  符号，再转回 GLB 帧比较。

## 5. 弹簧骨 + 碰撞体

`tools/segmentation/spring_bones_asm.py`：双马尾在 body 网格 hair 部件，
用 `part_hair` 直选分割顶点（藏青/发色颜色选择器在本角色不可靠）；
HairL 1,164 + HairR 1,157 顶点全部分配；裙 1,650 顶点转移到 6 根裙骨；
静止姿态 max diff 0.000000。8 弹簧（双马尾各 4 节、6 裙骨各 2 节）、
6 碰撞体。spring / export 检查点均 11/11 PASS
（裙摆复查 mean 0.0014 ≤ 0.003、max 0.0252、半径 0.105/0.136）。
参数示例见 `tools/head-body/params/spring_params.json`。

## 6. 最终验证

- 四面截图：手臂 T-pose 正确，藏青刀片/翼片消失，接缝切除无可见破洞，
  裙摆正常。
- morph 脸特写像素差（裁剪区、阈值 >12，含约 3,700 px 弹簧沉降基线）：
  blink 4,981 / aa 13,730 / ih 12,830 / ou 10,653 / ee 12,985 /
  oh 13,353，六表情远超基线。
- 弹簧运动（借 run-01 idle/run 剪辑，同骨架，fade 0.3 s）：
  idle 发尾 lag 0.0130/0.0128 m、转角 2.40°/2.42°；
  run×2 发尾 lag 0.0182/0.0177 m、转角 3.40°/3.47°、
  裙骨转角 3.35°/3.29°；无穿模（发尾最小间隙 idle 0.1104 m、
  run 0.0701 m），无启动甩飞。
- 入库 MVP 角色库 `char-assembled`；已有 4 个测试角色 VRM 未动。

## 已知小瑕疵

背面脖子双份衣领各露小块黑、马尾尖端毛糙、左脸顶点稀疏、
下巴权重在 Spine2、手/裙接触处接缝切除小孔（接触面下不可见）。
