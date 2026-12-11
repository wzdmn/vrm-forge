// MVP 共享库：路径、JSON 存取（文件即数据库）、GLB 面数统计。
// 零外部依赖，只用 Node 标准库。不要在这里放任何密钥。
'use strict';
const fs = require('fs');
const path = require('path');

const MVP_ROOT = path.resolve(__dirname, '..');
const DATA_DIR = path.join(MVP_ROOT, 'data');
const MODELS_DIR = path.join(DATA_DIR, 'models');
const UPLOADS_DIR = path.join(DATA_DIR, 'uploads');
const RUNS_DIR = path.join(DATA_DIR, 'runs');
const TASKS_FILE = path.join(DATA_DIR, 'tasks.json');
const CHARS_FILE = path.join(DATA_DIR, 'characters.json');
const TRIPO_BIN = path.join(MVP_ROOT, 'tripo'); // 工具包内自带脚本，从环境变量 TRIPO_API_KEY 读 Key
const TRIPO_PY = path.join(TRIPO_BIN, 'tripo.py');
const GEN_DECIMATE_PY = path.join(TRIPO_BIN, 'tripo_gen_decimate.py');
const RIG_PY = path.join(TRIPO_BIN, 'tripo_rig.py');
// 全自动 VRM 流水线脚本：kit 内在 tools/，内部 MVP 在同级 kit/tools/。
const TOOLS_DIR = [path.join(MVP_ROOT, 'tools'),
  path.join(MVP_ROOT, '..', 'kit', 'tools')]
  .find(d => fs.existsSync(path.join(d, 'vrm_pipeline.py')))
  || path.join(MVP_ROOT, 'tools');
const PIPELINE_PY = path.join(TOOLS_DIR, 'vrm_pipeline.py');

const TASK_STATUSES = ['queued', 'generating', 'decimating', 'rigging', 'fix3', 'split', 'morph', 'spring', 'export', 'done', 'failed'];
// 中文状态名（队列可见性用）
const STATUS_LABEL = {
  queued: '排队中', generating: '生成中', decimating: '本地减面中',
  rigging: '绑骨中', fix3: '裙摆修复中', split: '网格分割中',
  morph: '表情/MToon 中', spring: '弹簧骨中', export: 'VRM 终检中',
  done: '完成', failed: '失败',
};

function ensureDirs() {
  for (const d of [DATA_DIR, MODELS_DIR, UPLOADS_DIR, RUNS_DIR]) fs.mkdirSync(d, { recursive: true });
  if (!fs.existsSync(TASKS_FILE)) fs.writeFileSync(TASKS_FILE, '[]\n');
  if (!fs.existsSync(CHARS_FILE)) fs.writeFileSync(CHARS_FILE, '[]\n');
}

function readJson(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return fallback; }
}

// 原子写：先写临时文件再重命名，避免并发读写撕裂。
function writeJson(file, obj) {
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2) + '\n');
  fs.renameSync(tmp, file);
}

function readTasks() { ensureDirs(); return readJson(TASKS_FILE, []); }
function writeTasks(list) { ensureDirs(); writeJson(TASKS_FILE, list); }
function readChars() { ensureDirs(); return readJson(CHARS_FILE, []); }
function writeChars(list) { ensureDirs(); writeJson(CHARS_FILE, list); }

function getTask(id) { return readTasks().find(t => t.id === id) || null; }
function updateTask(id, patch) {
  const list = readTasks();
  const i = list.findIndex(t => t.id === id);
  if (i === -1) return null;
  list[i] = { ...list[i], ...patch, updated_at: new Date().toISOString() };
  writeTasks(list);
  return list[i];
}
function getChar(id) { return readChars().find(c => c.id === id) || null; }
function upsertChar(char) {
  const list = readChars();
  const i = list.findIndex(c => c.id === char.id);
  if (i === -1) list.push(char); else list[i] = { ...list[i], ...char };
  writeChars(list);
  return char;
}

function nowIso() { return new Date().toISOString(); }
function nowCst() {
  // 存本地可读时间（Asia/Shanghai）
  return new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
}

// 统计 GLB 面数：解析 GLB 头 + JSON chunk，按 mesh primitive 的 index accessor 计数。
function countGlbFaces(file) {
  try {
    const buf = fs.readFileSync(file);
    if (buf.length < 20 || buf.readUInt32LE(0) !== 0x46546c67) return null; // 'glTF'
    const jsonLen = buf.readUInt32LE(12);
    const json = JSON.parse(buf.subarray(20, 20 + jsonLen).toString('utf8'));
    const accessors = json.accessors || [];
    let faces = 0;
    for (const mesh of json.meshes || []) {
      for (const prim of mesh.primitives || []) {
        if (prim.indices != null) {
          faces += Math.floor((accessors[prim.indices]?.count || 0) / 3);
        } else if (prim.attributes && prim.attributes.POSITION != null) {
          faces += Math.floor((accessors[prim.attributes.POSITION]?.count || 0) / 3);
        }
      }
    }
    return faces;
  } catch { return null; }
}

function fileSizeMB(file) {
  try { return +(fs.statSync(file).size / 1024 / 1024).toFixed(2); } catch { return null; }
}

module.exports = {
  MVP_ROOT, DATA_DIR, MODELS_DIR, UPLOADS_DIR, RUNS_DIR,
  TASKS_FILE, CHARS_FILE, TRIPO_BIN, TRIPO_PY, GEN_DECIMATE_PY, RIG_PY,
  TOOLS_DIR, PIPELINE_PY,
  TASK_STATUSES, STATUS_LABEL,
  ensureDirs, readJson, writeJson, readTasks, writeTasks, readChars, writeChars,
  getTask, updateTask, getChar, upsertChar, nowIso, nowCst, countGlbFaces, fileSizeMB,
};
