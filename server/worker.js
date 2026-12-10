// 生成链路 worker：一次处理一个任务。
//   上传 → tripo_gen_decimate.py（生成+减面，65 积分）→ tripo_rig.py --do-rig（绑骨，25 积分）
// 用法：node server/worker.js <taskId>
// 每步写回任务状态和 Tripo task_id；失败标 failed 并保留错误信息，可重试。
// 重试可续跑：已成功的步骤不重跑、不重复扣积分（见 resume 逻辑）。
// 本文件不含任何密钥；Tripo 调用走 tripo/ 下的脚本，Key 从环境变量 TRIPO_API_KEY 读取（不要写进文件）。
'use strict';
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const lib = require('./lib');

const GEN_COST = 65, RIG_COST = 25;

function logLine(runDir, line) {
  fs.appendFileSync(path.join(runDir, 'worker.log'), line + '\n');
}

// 跑一个 python helper，实时把 stdout 行交给 onLine（用于判断生成/减面阶段）。
function runHelper(pyFile, args, runDir, onLine) {
  return new Promise((resolve) => {
    const child = spawn('python3', [pyFile, ...args], { cwd: runDir });
    let out = '', err = '';
    child.stdout.on('data', (d) => {
      const s = d.toString();
      out += s;
      for (const line of s.split('\n')) {
        const t = line.trim();
        if (!t) continue;
        logLine(runDir, `[${path.basename(pyFile)}] ${t}`);
        if (onLine) onLine(t);
      }
    });
    child.stderr.on('data', (d) => { err += d.toString(); });
    child.on('error', (e) => resolve({ code: 1, out, err: String(e) }));
    child.on('close', (code) => resolve({ code: code ?? 1, out, err }));
  });
}

// 读余额（不花积分）。返回数字或 null。
function readBalance(runDir) {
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
  const fail = (msg) => {
    lib.updateTask(taskId, {
      status: 'failed', error: msg,
      finished_at: lib.nowIso(), elapsed_seconds: Math.round((Date.now() - t0) / 1000),
    });
    logLine(runDir, 'FAILED: ' + msg);
    console.error('FAILED:', msg);
    process.exit(1);
  };

  lib.updateTask(taskId, { status: 'generating', progress: 10, stage: '准备生成', error: null, started_at: lib.nowIso() });
  logLine(runDir, `worker start task=${taskId} name=${task.name} rig_requested=${task.rig_requested}`);

  // ---- 读已有的 result.json，判断哪些步骤已完成（重试续跑）----
  const resultPath = path.join(runDir, 'result.json');
  let result = lib.readJson(resultPath, null);
  const genDone = !!(result && result.dec_status === 'success' && result.dec_glb && fs.existsSync(result.dec_glb));
  const decTaskId = result ? result.dec_task_id : null;

  // ---- 第 1 步：生成 + 减面（65 积分）----
  if (!genDone) {
    const bal = await readBalance(runDir);
    logLine(runDir, `balance before gen: ${bal}`);
    if (bal !== null && bal < GEN_COST) return fail(`余额不足：当前 ${bal} 积分，生成+减面需要 ${GEN_COST} 积分`);
    lib.updateTask(taskId, { status: 'generating', progress: 25, stage: '生成中（Tripo v3.1）' });
    const r = await runHelper(lib.GEN_DECIMATE_PY, [task.source_image, runDir], runDir, (line) => {
      if (/^gen poll/i.test(line)) lib.updateTask(taskId, { status: 'generating', progress: 30, stage: '生成中（Tripo v3.1）' });
      else if (/^decimate poll/i.test(line)) lib.updateTask(taskId, { status: 'decimating', progress: 65, stage: '减面中（v3.0，目标 20000 面）' });
      else if (/^downloaded dec/i.test(line)) lib.updateTask(taskId, { status: 'decimating', progress: 90, stage: '减面完成，下载中' });
    });
    result = lib.readJson(resultPath, null);
    if (r.code !== 0 || !result || result.dec_status !== 'success') {
      const detail = result
        ? `生成状态=${result.gen_status || '?'}，减面状态=${result.dec_status || '?'}`
        : `helper 退出码 ${r.code}，无 result.json`;
      const tail = (r.err || '').trim().slice(-500) || (r.out || '').trim().slice(-500);
      return fail(`生成/减面失败：${detail}${tail ? '；' + tail : ''}`);
    }
    lib.updateTask(taskId, {
      status: 'decimating', progress: 90, stage: '减面完成',
      tripo_gen_task_id: result.gen_task_id || null,
      tripo_dec_task_id: result.dec_task_id || null,
      credits_spent: GEN_COST,
      balance_after_gen: result.balance_after?.data?.balance ?? null,
    });
    logLine(runDir, `gen+decimate ok gen=${result.gen_task_id} dec=${result.dec_task_id} elapsed=${result.total_elapsed_seconds}s`);
  } else {
    logLine(runDir, `resume: gen+decimate already done, reusing ${result.dec_task_id}`);
    lib.updateTask(taskId, {
      status: 'decimating', progress: 90, stage: '减面已完成（续跑）',
      tripo_gen_task_id: result.gen_task_id || null,
      tripo_dec_task_id: result.dec_task_id || null,
      credits_spent: GEN_COST,
    });
  }

  // ---- 第 2 步：绑骨（25 积分，仅 rig_requested 时）----
  const rigResultPath = path.join(runDir, 'rig-result.json');
  let rigResult = lib.readJson(rigResultPath, null);
  const rigDone = !!(rigResult && rigResult.rig_task_id && rigResult.downloaded_glb && fs.existsSync(rigResult.downloaded_glb));
  let rigTaskId = rigResult ? rigResult.rig_task_id : null;
  if (task.rig_requested) {
    if (!rigDone) {
      const bal = await readBalance(runDir);
      logLine(runDir, `balance before rig: ${bal}`);
      if (bal !== null && bal < RIG_COST) return fail(`余额不足：当前 ${bal} 积分，绑骨需要 ${RIG_COST} 积分（生成+减面已完成，重试可只跑绑骨）`);
      lib.updateTask(taskId, { status: 'rigging', progress: 92, stage: '绑骨中（Mixamo，65 骨）' });
      const modelTaskId = decTaskId || result.dec_task_id;
      const r = await runHelper(lib.RIG_PY, [modelTaskId, runDir, '--do-rig'], runDir, null);
      rigResult = lib.readJson(rigResultPath, null);
      if (r.code !== 0 || !rigResult || !rigResult.rig_task_id) {
        const tail = (r.err || '').trim().slice(-500) || (r.out || '').trim().slice(-500);
        return fail(`绑骨失败（生成+减面已完成，重试只跑绑骨）：${tail}`);
      }
      rigTaskId = rigResult.rig_task_id;
      lib.updateTask(taskId, {
        tripo_rig_task_id: rigTaskId,
        credits_spent: GEN_COST + RIG_COST,
        balance_after_rig: rigResult.balance_after?.data?.balance ?? null,
      });
      logLine(runDir, `rig ok rig=${rigTaskId}`);
    } else {
      logLine(runDir, `resume: rig already done, reusing ${rigTaskId}`);
      lib.updateTask(taskId, { tripo_rig_task_id: rigTaskId, credits_spent: GEN_COST + RIG_COST });
    }
  } else {
    logLine(runDir, 'rig skipped (rig_requested=false)');
  }

  // ---- 第 3 步：入库成角色（0 积分）----
  const charId = task.character_id || ('char-' + taskId.replace(/^task-/, ''));
  const decGlbSrc = result.dec_glb;
  const decGlbDst = path.join(lib.MODELS_DIR, `${charId}-decimated.glb`);
  fs.copyFileSync(decGlbSrc, decGlbDst);
  const faces = lib.countGlbFaces(decGlbDst);
  const sourceDst = path.join(lib.MODELS_DIR, `${charId}-source${path.extname(task.source_image) || '.png'}`);
  try { fs.copyFileSync(task.source_image, sourceDst); } catch { /* 来源图已在 models 里时忽略 */ }

  const char = {
    id: charId,
    name: task.name,
    status: 'ready',
    source_image: path.basename(sourceDst),
    source_image_url: `/models/${path.basename(sourceDst)}`,
    glb: path.basename(decGlbDst),
    glb_url: `/models/${path.basename(decGlbDst)}`,
    glb_size_mb: lib.fileSizeMB(decGlbDst),
    faces: faces,
    animated_glb: null, animated_glb_url: null,
    rigged_glb: null, rigged_glb_url: null,
    vrm: null, vrm_url: null,
    has_animation: false, has_rig: false, has_vrm: false,
    vrm_known_issue: false,
    tripo_gen_task_id: result.gen_task_id || null,
    tripo_dec_task_id: result.dec_task_id || null,
    tripo_rig_task_id: rigTaskId,
    tripo_anim_task_id: null,
    created_at: lib.nowCst(),
    origin: `任务 ${taskId}`,
  };
  if (rigDone || (rigResult && rigResult.downloaded_glb && fs.existsSync(rigResult.downloaded_glb))) {
    const rigDst = path.join(lib.MODELS_DIR, `${charId}-rigged.glb`);
    fs.copyFileSync(rigResult.downloaded_glb, rigDst);
    char.rigged_glb = path.basename(rigDst);
    char.rigged_glb_url = `/models/${path.basename(rigDst)}`;
    char.has_rig = true;
  }
  lib.upsertChar(char);
  lib.updateTask(taskId, {
    status: 'done', progress: 100, stage: '完成',
    character_id: charId,
    faces: faces,
    finished_at: lib.nowIso(),
    elapsed_seconds: Math.round((Date.now() - t0) / 1000),
  });
  logLine(runDir, `done char=${charId} faces=${faces}`);
  console.log(`done char=${charId} faces=${faces}`);
  process.exit(0);
}

main().catch((e) => {
  console.error(e);
  try {
    lib.updateTask(process.argv[2], { status: 'failed', error: String(e && e.message ? e.message : e), finished_at: lib.nowIso() });
  } catch {}
  process.exit(1);
});
