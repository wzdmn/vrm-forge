// MVP 服务器：Node 标准库 http，零外部依赖。
// 启动：node server/server.js        访问：http://127.0.0.1:8932/
// 数据：data/tasks.json、data/characters.json（JSON 文件，不用数据库）。
// 路由：
//   GET  /                        主页（角色库 + 任务队列 + 上传）
//   GET  /preview.html?glb=..&vrm=..  在线 3D 预览（复用 mvp/preview 的 three.js）
//   GET  /preview/node_modules/*  three.js / three-vrm（复用 preview 的本地安装）
//   GET  /models/*  /uploads/*    模型与来源图（预览用内联；下载走 /api/download）
//   GET  /api/characters  /api/characters/:id
//   GET  /api/tasks
//   POST /api/tasks               multipart：name + image + rig(可选)
//   POST /api/tasks/:id/retry     失败任务重试（续跑已成功的步骤，不重复扣积分）
//   GET  /api/balance             调 tripo.py balance（不花积分，60 秒缓存）
//   GET  /api/download/:charId/:kind  kind=glb|animated|rigged|vrm（强制下载）
//   GET  /api/health
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');
const crypto = require('crypto');
const { spawn } = require('child_process');
const lib = require('./lib');

const PORT = Number(process.env.MVP_PORT || 8932);
const HOST = '127.0.0.1';
const PUBLIC_DIR = path.join(lib.MVP_ROOT, 'public');
const PREVIEW_DIR = path.join(lib.MVP_ROOT, 'preview');
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;

lib.ensureDirs();

// ---------- worker 监督：一次只跑一个任务，跑完自动接下一个排队的 ----------
let currentWorker = null; // { taskId, child }
function drainQueue() {
  if (currentWorker) return;
  const next = lib.readTasks().find(t => t.status === 'queued');
  if (!next) return;
  const runDir = path.join(lib.RUNS_DIR, next.id);
  fs.mkdirSync(runDir, { recursive: true });
  const logFd = fs.openSync(path.join(runDir, 'worker.log'), 'a');
  const child = spawn('node', [path.join(__dirname, 'worker.js'), next.id], { stdio: ['ignore', logFd, logFd] });
  currentWorker = { taskId: next.id, child };
  console.log(`[server] worker started for ${next.id}`);
  child.on('exit', (code) => {
    console.log(`[server] worker exited for ${next.id} code=${code}`);
    currentWorker = null;
    try { fs.closeSync(logFd); } catch {}
    // 任务可能因失败停在 failed；只自动接下一个 queued，不自动重试失败任务。
    setTimeout(drainQueue, 500);
  });
  child.on('error', (e) => {
    console.error('[server] worker spawn error', e);
    currentWorker = null;
    lib.updateTask(next.id, { status: 'failed', error: 'worker 启动失败：' + String(e && e.message ? e.message : e) });
    setTimeout(drainQueue, 500);
  });
}

// ---------- 余额（60 秒缓存，不花积分）----------
let balanceCache = { at: 0, data: null };
function getBalance() {
  return new Promise((resolve) => {
    if (balanceCache.data && Date.now() - balanceCache.at < 60000) return resolve(balanceCache.data);
    const child = spawn('python3', [lib.TRIPO_PY, 'balance'], { timeout: 90000 });
    let out = '', err = '';
    child.stdout.on('data', (d) => { out += d.toString(); });
    child.stderr.on('data', (d) => { err += d.toString(); });
    child.on('error', () => resolve({ ok: false, error: 'balance helper 启动失败' }));
    child.on('close', () => {
      try {
        const j = JSON.parse(out);
        const data = { ok: true, balance: j.data.balance, currency: j.data.currency, balance_amount: j.data.balance_amount, frozen: j.data.frozen };
        balanceCache = { at: Date.now(), data };
        resolve(data);
      } catch { resolve({ ok: false, error: '余额解析失败：' + (err || out).slice(0, 300) }); }
    });
  });
}

// ---------- 小工具 ----------
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
  '.webp': 'image/webp', '.glb': 'model/gltf-binary', '.vrm': 'model/gltf-binary',
};
function sendJson(res, code, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(body);
}
function sendFile(res, file, opts = {}) {
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); res.end('not found'); return; }
  const ext = path.extname(file).toLowerCase();
  const headers = { 'Content-Type': MIME[ext] || 'application/octet-stream' };
  if (opts.download) headers['Content-Disposition'] = `attachment; filename="${opts.download}"`;
  res.writeHead(200, headers);
  fs.createReadStream(file).pipe(res);
}
function safeJoin(root, sub) {
  const p = path.normalize(path.join(root, sub));
  return p.startsWith(root) ? p : null;
}
function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > limit) { req.destroy(); reject(new Error('body too large')); return; }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

// 极简 multipart 解析（只要 name / rig 两个文本字段 + image 一个文件字段）。
function parseMultipart(body, boundary) {
  const fields = {};
  let file = null;
  const sep = Buffer.from('--' + boundary);
  let start = body.indexOf(sep);
  while (start !== -1) {
    let end = body.indexOf(sep, start + sep.length);
    if (end === -1) end = body.length;
    const part = body.subarray(start + sep.length, end);
    const headerEnd = part.indexOf(Buffer.from('\r\n\r\n'));
    if (headerEnd !== -1) {
      const headers = part.subarray(0, headerEnd).toString('utf8');
      let content = part.subarray(headerEnd + 4);
      if (content.length >= 2 && content[content.length - 2] === 13 && content[content.length - 1] === 10) {
        content = content.subarray(0, content.length - 2);
      }
      const nameMatch = headers.match(/name="([^"]+)"/);
      const fileMatch = headers.match(/filename="([^"]*)"/);
      if (nameMatch && fileMatch && fileMatch[1]) {
        file = { field: nameMatch[1], filename: fileMatch[1], contentType: (headers.match(/Content-Type:\s*([^\r\n]+)/i) || [])[1] || 'application/octet-stream', data: content };
      } else if (nameMatch) {
        fields[nameMatch[1]] = content.toString('utf8');
      }
    }
    start = body.indexOf(sep, end);
    if (start !== -1 && body.subarray(start + sep.length, start + sep.length + 2).toString() === '--') break;
  }
  return { fields, file };
}

// ---------- 路由 ----------
const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://${req.headers.host || '127.0.0.1'}`);
    const p = decodeURIComponent(url.pathname);

    if (req.method === 'GET' && p === '/') return sendFile(res, path.join(PUBLIC_DIR, 'index.html'));
    if (req.method === 'GET' && p === '/preview.html') return sendFile(res, path.join(PUBLIC_DIR, 'preview.html'));
    if (req.method === 'GET' && p === '/api/health') return sendJson(res, 200, { ok: true, time: lib.nowCst(), worker: currentWorker ? currentWorker.taskId : null });
    if (req.method === 'GET' && p === '/api/balance') return sendJson(res, 200, await getBalance());

    if (req.method === 'GET' && p === '/api/characters') {
      return sendJson(res, 200, { characters: lib.readChars() });
    }
    if (req.method === 'GET' && p.startsWith('/api/characters/')) {
      const c = lib.getChar(p.slice('/api/characters/'.length));
      return c ? sendJson(res, 200, { character: c }) : sendJson(res, 404, { error: 'character not found' });
    }
    if (req.method === 'GET' && p === '/api/tasks') {
      const tasks = lib.readTasks().slice().sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
      return sendJson(res, 200, { tasks });
    }

    if (req.method === 'GET' && p.startsWith('/api/download/')) {
      const [, , , charId, kind] = p.split('/');
      const c = lib.getChar(charId);
      if (!c) return sendJson(res, 404, { error: 'character not found' });
      const map = { glb: c.glb, animated: c.animated_glb, rigged: c.rigged_glb, rigged_fixed: c.rigged_fixed_glb, vrm: c.vrm };
      const fname = map[kind];
      if (!fname) return sendJson(res, 404, { error: `该角色没有 ${kind} 文件` });
      const file = safeJoin(lib.MODELS_DIR, fname);
      if (!file) return sendJson(res, 404, { error: 'bad path' });
      return sendFile(res, file, { download: `${c.id}-${kind}${path.extname(fname)}` });
    }

    if (req.method === 'GET' && p.startsWith('/preview/node_modules/')) {
      const file = safeJoin(path.join(PREVIEW_DIR, 'node_modules'), p.slice('/preview/node_modules/'.length));
      if (!file) { res.writeHead(400); return res.end('bad path'); }
      return sendFile(res, file);
    }
    if (req.method === 'GET' && p.startsWith('/models/')) {
      const file = safeJoin(lib.MODELS_DIR, p.slice('/models/'.length));
      if (!file) { res.writeHead(400); return res.end('bad path'); }
      return sendFile(res, file);
    }
    if (req.method === 'GET' && p.startsWith('/uploads/')) {
      const file = safeJoin(lib.UPLOADS_DIR, p.slice('/uploads/'.length));
      if (!file) { res.writeHead(400); return res.end('bad path'); }
      return sendFile(res, file);
    }

    if (req.method === 'POST' && p === '/api/tasks') {
      const ct = req.headers['content-type'] || '';
      const m = ct.match(/multipart\/form-data;\s*boundary=(.+)/);
      if (!m) return sendJson(res, 400, { error: '需要 multipart/form-data（name + image）' });
      const body = await readBody(req, MAX_UPLOAD_BYTES);
      const { fields, file } = parseMultipart(body, m[1].trim());
      if (!file || !file.data || file.data.length === 0) return sendJson(res, 400, { error: '请上传一张全身立绘图片' });
      const ext = (path.extname(file.filename) || '.png').toLowerCase();
      if (!['.png', '.jpg', '.jpeg', '.webp'].includes(ext)) return sendJson(res, 400, { error: '只支持 png / jpg / webp 图片' });
      const name = (fields.name || '').trim().slice(0, 60) || '未命名角色';
      const rigRequested = fields.rig !== 'false' && fields.rig !== '0' && fields.rig !== 'off';
      const id = 'task-' + Date.now().toString(36) + '-' + crypto.randomBytes(3).toString('hex');
      const storedName = `${id}${ext}`;
      const storedPath = path.join(lib.UPLOADS_DIR, storedName);
      fs.writeFileSync(storedPath, file.data);
      const task = {
        id, name, status: 'queued', progress: 0, stage: '排队中',
        rig_requested: rigRequested,
        source_image: storedPath, source_image_url: `/uploads/${storedName}`,
        tripo_gen_task_id: null, tripo_dec_task_id: null, tripo_rig_task_id: null,
        credits_spent: 0, character_id: null, faces: null, error: null,
        pipeline_step: null, pipeline_steps: null,
        created_at: lib.nowIso(), created_at_cst: lib.nowCst(), updated_at: lib.nowIso(),
        started_at: null, finished_at: null, elapsed_seconds: null,
      };
      const tasks = lib.readTasks();
      tasks.push(task);
      lib.writeTasks(tasks);
      drainQueue();
      return sendJson(res, 201, { task });
    }

    if (req.method === 'POST' && /^\/api\/tasks\/[^/]+\/retry$/.test(p)) {
      const id = p.split('/')[3];
      const task = lib.getTask(id);
      if (!task) return sendJson(res, 404, { error: 'task not found' });
      if (task.status !== 'failed') return sendJson(res, 400, { error: `只有失败的任务可以重试，当前状态：${task.status}` });
      lib.updateTask(id, { status: 'queued', progress: 0, stage: '排队中（重试）', error: null, finished_at: null });
      drainQueue();
      return sendJson(res, 200, { task: lib.getTask(id) });
    }

    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('not found');
  } catch (e) {
    console.error('[server] error', e);
    sendJson(res, 500, { error: String(e && e.message ? e.message : e) });
  }
});

server.listen(PORT, HOST, () => {
  console.log(`[server] MVP listening on http://${HOST}:${PORT}/`);
  console.log(`[server] data dir: ${lib.DATA_DIR}`);
  drainQueue(); // 启动时接上次未跑完的排队任务
});
