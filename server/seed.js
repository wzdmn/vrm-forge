// 种子导入（0 积分）：把 examples/ 里已有的成品角色导入角色库。
// 用法：node server/seed.js [--force]   （已有角色库时默认跳过，--force 重建）
// examples/ 里每个角色一个目录，含 manifest.json，例如：
//   examples/demo-twin-tail/
//     manifest.json   { "id", "name", "files": { "glb", "animated_glb", "rigged_glb", "vrm", "rendered" }, "tripo_gen_task_id", ... }
//     source.png      原始全身立绘
//     <task-id>.glb   减面后的 GLB（必需）
//     ...             其余文件按 manifest 所列
// 仓库里不带任何模型文件：模型是用户自己生成的成果，见 examples/README.md。
// 本文件是 MVP 版 seed.js 的工具包改写：去掉了写死的绝对路径，种子来源改为相对的 examples/。
'use strict';
const fs = require('fs');
const path = require('path');
const lib = require('./lib');

const EXAMPLES_DIR = path.join(lib.MVP_ROOT, 'examples');
const FORCE = process.argv.includes('--force');

function copy(src, dstName) {
  const dst = path.join(lib.MODELS_DIR, dstName);
  fs.copyFileSync(src, dst);
  return dstName;
}

function main() {
  lib.ensureDirs();
  const existing = lib.readChars();
  if (existing.length > 0 && !FORCE) {
    console.log(`角色库已有 ${existing.length} 个角色，跳过种子导入（用 --force 重建）。`);
    return;
  }
  if (!fs.existsSync(EXAMPLES_DIR)) {
    console.log('没有 examples/ 目录，角色库保持为空：先上传立绘生成角色，或按 examples/README.md 放入成品。');
    return;
  }
  const dirs = fs.readdirSync(EXAMPLES_DIR, { withFileTypes: true })
    .filter(d => d.isDirectory())
    .map(d => path.join(EXAMPLES_DIR, d.name));
  const chars = [];
  for (const dir of dirs) {
    const manifestPath = path.join(dir, 'manifest.json');
    if (!fs.existsSync(manifestPath)) {
      console.log(`跳过 ${dir}：没有 manifest.json。`);
      continue;
    }
    const m = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    const need = [m.files && m.files.glb, m.source].filter(Boolean);
    for (const f of need) {
      if (!fs.existsSync(path.join(dir, f))) throw new Error(`种子文件缺失：${path.join(dir, f)}`);
    }
    const sourceName = copy(path.join(dir, m.source), `${m.id}-source${path.extname(m.source)}`);
    const glbName = copy(path.join(dir, m.files.glb), `${m.id}-decimated.glb`);
    const glbPath = path.join(lib.MODELS_DIR, glbName);
    const faces = lib.countGlbFaces(glbPath);
    const char = {
      id: m.id, name: m.name, status: 'ready',
      source_image: sourceName, source_image_url: `/models/${sourceName}`,
      glb: glbName, glb_url: `/models/${glbName}`,
      glb_size_mb: lib.fileSizeMB(glbPath),
      faces,
      animated_glb: null, animated_glb_url: null,
      rigged_glb: null, rigged_glb_url: null,
      vrm: null, vrm_url: null,
      has_animation: false, has_rig: false, has_vrm: false,
      vrm_known_issue: false,
      tripo_gen_task_id: m.tripo_gen_task_id || null,
      tripo_dec_task_id: m.tripo_dec_task_id || null,
      tripo_rig_task_id: m.tripo_rig_task_id || null,
      tripo_anim_task_id: m.tripo_anim_task_id || null,
      created_at: m.created_at || lib.nowCst(), origin: m.origin || `种子 ${m.id}`,
    };
    if (m.files.animated_glb) {
      const n = copy(path.join(dir, m.files.animated_glb), `${m.id}-animated.glb`);
      char.animated_glb = n; char.animated_glb_url = `/models/${n}`; char.has_animation = true;
    }
    if (m.files.rigged_glb) {
      const n = copy(path.join(dir, m.files.rigged_glb), `${m.id}-rigged.glb`);
      char.rigged_glb = n; char.rigged_glb_url = `/models/${n}`; char.has_rig = true;
    }
    if (m.files.vrm) {
      const n = copy(path.join(dir, m.files.vrm), `${m.id}.vrm`);
      char.vrm = n; char.vrm_url = `/models/${n}`; char.has_vrm = true;
    }
    if (m.files.rendered) copy(path.join(dir, m.files.rendered), `${m.id}-rendered.webp`);
    chars.push(char);
    console.log(`seed ${m.id}: faces=${faces} glb=${glbName} anim=${char.has_animation} vrm=${char.has_vrm}`);
  }
  lib.writeChars(chars);
  console.log(`种子导入完成：${chars.length} 个角色 → data/characters.json`);
}

main();
