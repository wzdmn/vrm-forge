// 生成链路 worker：一次处理一个任务。
//   上传立绘 → tools/vrm_pipeline.py 全自动流水线：
//     Tripo 生成（30 积分）→ 本地 Blender 减面（0）→ 上传小文件 Tripo 绑骨（25）
//     → fix3 → 分割 → morph/MToon → 弹簧骨 → VRM 导出（本地，0）
//   全程每步检查点；失败标 failed 并记录失败步骤与原因。
// 用法：node server/worker.js <taskId>
// 重试可续跑：pipeline-state.json 里已完成的步骤（含已付费的生成/绑骨）
// 不重跑、不重复扣积分。本文件不含任何密钥。
'use strict';
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const lib = require('./lib');

const GEN_COST = 30, RIG_COST = 25;

function logLine(runDir, line) {
  fs.appendFileSync(path.join(runDir, 'worker.log'), line + '\n');
}

function readBalance() {
  return new Promise((resolve) => {
    const child = spawn('python3', [lib.TRIPO_PY, 'balance'], { timeout: 90000 });
    let out = '';
    child.stdout.on('data', (d) => { out += d.toString(); });
    child.on('error', () => resolve(null));
    child.on('close', () => {
      try {
        const j = JSON.parse(out);
        resolve(j && j.data ? Number(j.data.balance) : null);
      } catch { resolve(null); }
    });
  });
}

function runPipeline(task, runDir) {
  return new Promise((resolve) => {
    const args = [
      lib.PIPELINE_PY,
      '--image', task.source_image,
      '--workdir', runDir,
      '--name', task.name,
      '--tripo-bin', lib.TRIPO_BIN,
    ];
    if (!task.rig_requested) args.push('--no-rig');
    const child = spawn('python3', args, { cwd: runDir });
    let out = '', err = '';
    const onData = (d, isErr) => {
      const s = d.toString();
      if (isErr) err += s; else out += s;
      for (const line of s.split('\n')) {
        const t = line.trim();
        if (!t) continue;
        logLine(runDir, `[pipeline] ${t}`);
        const m = t.match(/^PIPELINE_PROGRESS (\{.*\})$/);
        if (m) {
          try {
            const p = JSON.parse(m[1]);
            lib.updateTask(task.id, {
              status: p.status === 'failed' ? 'failed' : p.step,
              progress: p.progress,
              stage: p.stage,
              credits_spent: p.credits_spent ?? task.credits_spent ?? 0,
              pipeline_step: p.step,
            });
          } catch { /* progress line is advisory; state file is truth */ }
        }
      }
    };
    child.stdout.on('data', (d) => onData(d, false));
    child.stderr.on('data', (d) => onData(d, true));
    child.on('error', (e) => resolve({ code: 1, out, err: String(e) }));
    child.on('close', (code) => resolve({ code: code ?? 1, out, err }));
  });
}

function copyOutput(src, dst) {
  if (!src || !fs.existsSync(src)) return null;
  if (path.resolve(src) !== path.resolve(dst)) fs.copyFileSync(src, dst);
  return path.basename(dst);
}

async function main() {
  const taskId = process.argv[2];
  if (!taskId) { console.error('usage: worker.js <taskId>'); process.exit(2); }
  lib.ensureDirs();
  const task = lib.getTask(taskId);
  if (!task) { console.error('task not found:', taskId); process.exit(2); }
  if (task.status === 'done') { console.log('task already done'); process.exit(0); }

  const runDir = path.join(lib.RUNS_DIR, taskId);
  fs.mkdirSync(runDir, { recursive: true });
  const t0 = Date.now();
  const statePath = path.join(runDir, 'pipeline-state.json');
  const fail = (msg, state) => {
    lib.updateTask(taskId, {
      status: 'failed', error: msg,
      pipeline_step: state?.failed_step || task.pipeline_step || null,
      pipeline_steps: state?.steps || task.pipeline_steps || null,
      credits_spent: state?.credits_spent ?? task.credits_spent ?? 0,
      finished_at: lib.nowIso(),
      elapsed_seconds: Math.round((Date.now() - t0) / 1000),
    });
    logLine(runDir, 'FAILED: ' + msg);
    console.error('FAILED:', msg);
    process.exit(1);
  };

  // 余额预检只拦“还没开始付费”的任务；续跑已付费步骤时不因余额低误拦。
  const prior = lib.readJson(statePath, null);
  const alreadyPaid = prior && ((prior.credits_spent || 0) > 0
    || prior.steps?.generate?.status === 'done');
  const need = task.rig_requested ? GEN_COST + RIG_COST : GEN_COST;
  if (!alreadyPaid) {
    const bal = await readBalance();
    logLine(runDir, `balance before pipeline: ${bal}, need ${need}`);
    if (bal !== null && bal < need) {
      return fail(`余额不足：当前 ${bal} 积分，全自动流水线需要 ${need} 积分`
        + `（生成 ${GEN_COST}${task.rig_requested ? ` + 绑骨 ${RIG_COST}` : ''}，本地减面与 VRM 导出免费）`, prior);
    }
  }

  lib.updateTask(taskId, {
    status: 'generating', progress: 5, stage: '准备生成', error: null,
    started_at: lib.nowIso(),
  });
  logLine(runDir, `worker start task=${taskId} name=${task.name} rig_requested=${task.rig_requested}`);

  const r = await runPipeline(task, runDir);
  const state = lib.readJson(statePath, null);
  if (r.code !== 0 || !state || state.status !== 'done') {
    const reason = state?.error
      || (r.err || '').trim().slice(-600)
      || (r.out || '').trim().slice(-600)
      || `pipeline 退出码 ${r.code}`;
    const step = state?.failed_step ? `（失败步骤：${state.failed_step}）` : '';
    return fail(`流水线失败${step}：${reason}（重试可续跑已完成步骤，不重复扣积分）`, state);
  }

  // ---- 入库成角色：减面 GLB + 绑骨 GLB + 修复版 + VRM ----
  const charId = task.character_id || ('char-' + taskId.replace(/^task-/, ''));
  const outputs = state.outputs || {};
  const decDst = path.join(lib.MODELS_DIR, `${charId}-decimated.glb`);
  const decName = copyOutput(outputs.decimate, decDst);
  const faces = decName ? lib.countGlbFaces(decDst) : null;
  const sourceDst = path.join(lib.MODELS_DIR,
    `${charId}-source${path.extname(task.source_image) || '.png'}`);
  try { fs.copyFileSync(task.source_image, sourceDst); } catch { /* 已在 models 里时忽略 */ }

  const char = {
    id: charId,
    name: task.name,
    status: 'ready',
    source_image: path.basename(sourceDst),
    source_image_url: `/models/${path.basename(sourceDst)}`,
    glb: decName,
    glb_url: decName ? `/models/${decName}` : null,
    glb_size_mb: decName ? lib.fileSizeMB(decDst) : null,
    faces,
    animated_glb: null, animated_glb_url: null,
    rigged_glb: null, rigged_glb_url: null,
    rigged_fixed_glb: null, rigged_fixed_glb_url: null,
    vrm: null, vrm_url: null,
    has_animation: false, has_rig: false, has_vrm: false,
    vrm_known_issue: false,
    tripo_gen_task_id: state.task_ids?.gen || null,
    tripo_dec_task_id: null, // 本地减面，无 Tripo 减面任务
    tripo_rig_task_id: state.task_ids?.rig || null,
    tripo_anim_task_id: null,
    pipeline: {
      credits_spent: state.credits_spent || 0,
      steps: Object.fromEntries(Object.entries(state.steps || {})
        .map(([k, v]) => [k, v.status])),
      auto_vrm: Boolean(outputs.export),
    },
    created_at: lib.nowCst(),
    origin: `任务 ${taskId}（全自动流水线）`,
  };
  if (task.rig_requested) {
    const rigName = copyOutput(outputs.rig,
      path.join(lib.MODELS_DIR, `${charId}-rigged.glb`));
    if (rigName) {
      char.rigged_glb = rigName;
      char.rigged_glb_url = `/models/${rigName}`;
      char.has_rig = true;
    }
    const fixedName = copyOutput(outputs.fix3,
      path.join(lib.MODELS_DIR, `${charId}-rigged-fixed.glb`));
    if (fixedName) {
      char.rigged_fixed_glb = fixedName;
      char.rigged_fixed_glb_url = `/models/${fixedName}`;
    }
    const vrmName = copyOutput(outputs.export,
      path.join(lib.MODELS_DIR, `${charId}.vrm`));
    if (vrmName) {
      char.vrm = vrmName;
      char.vrm_url = `/models/${vrmName}`;
      char.has_vrm = true;
    }
  }
  lib.upsertChar(char);
  lib.updateTask(taskId, {
    status: 'done', progress: 100,
    stage: char.has_vrm ? '完成（VRM 已自动导出）' : '完成',
    character_id: charId,
    faces,
    credits_spent: state.credits_spent || 0,
    tripo_gen_task_id: state.task_ids?.gen || null,
    tripo_dec_task_id: null,
    tripo_rig_task_id: state.task_ids?.rig || null,
    pipeline_step: null,
    pipeline_steps: state.steps || null,
    finished_at: lib.nowIso(),
    elapsed_seconds: Math.round((Date.now() - t0) / 1000),
  });
  logLine(runDir, `done char=${charId} faces=${faces} vrm=${char.vrm || 'none'}`);
  console.log(`done char=${charId} faces=${faces} vrm=${char.vrm || 'none'}`);
  process.exit(0);
}

main().catch((e) => {
  console.error(e);
  try {
    lib.updateTask(process.argv[2], {
      status: 'failed',
      error: String(e && e.message ? e.message : e),
      finished_at: lib.nowIso(),
    });
  } catch {}
  process.exit(1);
});
