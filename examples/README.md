# examples/ — 立绘要求 + 成品种子格式

仓库里不带任何模型文件：模型是用户自己生成的成果，体积大、有版权归属问题，不进仓库。

## 立绘要求（直接影响生成质量）

- 单人、正面、全身，头到脚都在画面里
- 四肢分开，别让手臂贴身体、腿并太紧
- 背景干净，最好纯色
- 建议 png / jpg / webp，15 MB 以内

## 成品种子格式（给 seed.js 用）

想把已经生成好的角色放进角色库，在 `examples/` 下每个角色建一个目录：

```text
examples/demo-twin-tail/
  manifest.json
  source.png        原始立绘
  <减面任务ID>.glb  减面后的 GLB（必需）
  <绑骨任务ID>.glb  绑骨后的 GLB（可选）
  <动画任务ID>-0.glb 待机动画 GLB（可选）
  xxx.vrm           导出的 VRM（可选）
  rendered.webp     渲染图（可选）
```

`manifest.json` 示例：

```json
{
  "id": "demo-twin-tail",
  "name": "示例角色",
  "source": "source.png",
  "files": {
    "glb": "<减面任务ID>.glb",
    "animated_glb": "<动画任务ID>-0.glb",
    "rigged_glb": "<绑骨任务ID>.glb",
    "vrm": "xxx.vrm",
    "rendered": "rendered.webp"
  },
  "tripo_gen_task_id": "<生成任务ID>",
  "tripo_dec_task_id": "<减面任务ID>",
  "tripo_rig_task_id": "<绑骨任务ID>",
  "tripo_anim_task_id": "<动画任务ID>"
}
```

放好后跑 `node server/seed.js` 导入。
