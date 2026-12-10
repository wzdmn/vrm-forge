# preview/ — 在线 3D 预览依赖

预览用 three.js + @pixiv/three-vrm，在浏览器里渲染 GLB / VRM 和动画。

```bash
cd preview && npm install && cd ..
```

- 依赖版本锁在 `package.json`（three 0.160.0、@pixiv/three-vrm 3.3.1，都是验证过的版本）。
- `node_modules/` 不进仓库，每个人自己装。
- 服务启动后通过 `/preview/node_modules/*` 提供这些文件，不需要另外起静态服务器。
