#!/usr/bin/env bash
# 环境检查：只检查、不安装、不花钱。
# 用法：bash scripts/check.sh
set -u
ok=0; miss=0
say_ok()   { echo "  [OK] $1"; ok=$((ok+1)); }
say_miss() { echo "  [缺] $1"; echo "       $2"; miss=$((miss+1)); }
say_warn() { echo "  [可选] $1"; echo "       $2"; }

echo "== 必需：运行环境 =="
if command -v node >/dev/null 2>&1; then say_ok "Node.js $(node --version)"; else say_miss "Node.js 未安装" "去 https://nodejs.org 装 LTS 版（建议 18+）"; fi
if command -v python3 >/dev/null 2>&1; then say_ok "Python $(python3 --version 2>&1)"; else say_miss "Python 3 未安装" "去 https://www.python.org 装 3.10+"; fi
if command -v npm >/dev/null 2>&1; then say_ok "npm $(npm --version)"; else say_miss "npm 未安装" "随 Node.js 一起装，装完 Node 再跑一次检查"; fi

echo "== 必需：Blender（VRM 导出用）=="
if command -v blender >/dev/null 2>&1; then say_ok "Blender $(blender --version 2>/dev/null | head -1)"; else say_miss "Blender 未安装" "去 https://www.blender.org 装 4.x；另需在 Blender 里装 VRM Add-on for Blender（v4.x）"; fi

echo "== 可选：ffmpeg（预览截图等）=="
if command -v ffmpeg >/dev/null 2>&1; then say_ok "ffmpeg $(ffmpeg -version 2>/dev/null | head -1)"; else say_warn "ffmpeg 未安装" "去 https://ffmpeg.org 装；没有也能跑主流程"; fi

echo "== 必需：API Key（只检查在不在，不打印值）=="
if [ -n "${TRIPO_API_KEY:-}" ]; then say_ok "TRIPO_API_KEY 已设置"; else say_miss "TRIPO_API_KEY 未设置" "去 https://developers.tripo3d.com 注册并创建 Key，再 export TRIPO_API_KEY=...（不要写进文件）"; fi
if [ -n "${QWEN_API_KEY:-}" ]; then say_ok "QWEN_API_KEY 已设置（Agent 测试用）"; else say_warn "QWEN_API_KEY 未设置" "只跑 Agent 测试时才需要：去 https://bailian.console.aliyun.com 密钥管理里创建"; fi

echo "== 预览依赖 =="
if [ -d "preview/node_modules" ]; then say_ok "preview/node_modules 已装"; else say_miss "preview/node_modules 未装" "跑：cd preview && npm install && cd .."; fi

echo ""
echo "通过 $ok 项，缺失 $miss 项。"
if [ "$miss" -gt 0 ]; then echo "按上面的提示补齐后再启动：node server/server.js"; exit 1; fi
echo "环境就绪，启动：node server/server.js  →  http://127.0.0.1:8932/"
