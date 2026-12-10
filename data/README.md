# data/ — 运行时数据（本地生成，不进仓库）

服务第一次启动时自动创建这些文件和目录：

```text
data/
  tasks.json       任务队列（上传、生成、绑骨的状态）
  characters.json  角色库
  models/          生成的模型文件（GLB / VRM）和来源图
  uploads/         用户上传的立绘原图
  runs/            每个任务的 worker.log（排错用）
```

- 生成的模型文件都比较大（单个 GLB 约 2.7 MB，原始高模 45 MB），不要提交到仓库。
- 删掉 `tasks.json` / `characters.json` 会清空任务队列和角色库，模型文件本身还在 `models/` 里，可以用 `node server/seed.js` 从 `examples/` 重新导入。
- 备份角色库时只备份 `characters.json` 和 `models/` 即可。
