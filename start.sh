#!/usr/bin/env bash
# ============================================================================
# AutoPaper Hunter — 一键启动脚本
# 自动创建 venv、安装依赖、初始化数据文件、启动后端和前端
# ============================================================================

set -euo pipefail

# ---- 颜色定义 ----
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# ---- 工具函数 ----
info()    { echo -e "${BLUE}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*"; }

# ---- 项目根目录（脚本所在目录） ----
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 子进程 PID
BACKEND_PID=""
FRONTEND_PID=""

# ---- 清理函数：捕获退出信号，停止后端和前端 ----
cleanup() {
    echo ""
    info "正在停止服务..."
    if [ -n "$BACKEND_PID" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null || true
        wait "$BACKEND_PID" 2>/dev/null || true
        success "后端已停止"
    fi
    if [ -n "$FRONTEND_PID" ] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
        kill "$FRONTEND_PID" 2>/dev/null || true
        wait "$FRONTEND_PID" 2>/dev/null || true
        success "前端已停止"
    fi
    success "所有服务已停止，再见！"
    exit 0
}

trap cleanup SIGINT SIGTERM EXIT

# ============================================================================
# 1. Python 虚拟环境
# ============================================================================
echo ""
echo -e "${CYAN}========================================${NC}"
echo -e "${CYAN}  AutoPaper Hunter — 启动中...${NC}"
echo -e "${CYAN}========================================${NC}"
echo ""

VENV_DIR="$PROJECT_ROOT/venv"

if [ ! -d "$VENV_DIR" ]; then
    info "创建 Python 虚拟环境..."
    python3 -m venv "$VENV_DIR"
    success "虚拟环境已创建: $VENV_DIR"
else
    success "虚拟环境已存在: $VENV_DIR"
fi

info "激活虚拟环境..."
source "$VENV_DIR/bin/activate"
success "虚拟环境已激活 (Python: $(python --version))"

# ============================================================================
# 2. 安装 Python 依赖
# ============================================================================
info "安装 Python 依赖..."
pip install -q -r "$PROJECT_ROOT/backend/requirements.txt"
success "Python 依赖安装完成"

# ============================================================================
# 3. 安装前端依赖
# ============================================================================
info "安装前端 npm 依赖..."
npm install --prefix "$PROJECT_ROOT/frontend" --silent
success "前端依赖安装完成"

# ============================================================================
# 4. 初始化数据文件
# ============================================================================
DATA_DIR="$PROJECT_ROOT/backend/data"
PAPERS_DIR="$PROJECT_ROOT/papers"

info "初始化数据目录和文件..."

mkdir -p "$DATA_DIR"
mkdir -p "$PAPERS_DIR"

# 辅助函数：仅在文件不存在时创建
init_json() {
    local filepath="$1"
    local content="$2"
    if [ ! -f "$filepath" ]; then
        echo "$content" > "$filepath"
        success "已创建: $filepath"
    fi
}

init_json "$DATA_DIR/metadata.json"         '[]'
init_json "$DATA_DIR/dedup.json"            '{"downloaded_dois": [], "last_updated": null}'
init_json "$DATA_DIR/failed_downloads.json" '[]'
init_json "$DATA_DIR/subscriptions.json"    '[]'
init_json "$DATA_DIR/tasks.json"            '[]'
init_json "$DATA_DIR/update_log.json"       '[]'

success "数据文件初始化完成"

# ============================================================================
# 5. 启动后端 (uvicorn)
# ============================================================================
echo ""
info "启动后端服务 (uvicorn :8000)..."
cd "$PROJECT_ROOT"
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!
success "后端已启动 (PID: $BACKEND_PID)"

# ============================================================================
# 6. 启动前端 (vite dev)
# ============================================================================
info "启动前端服务 (vite :5173)..."
cd "$PROJECT_ROOT/frontend"
npm run dev &
FRONTEND_PID=$!
cd "$PROJECT_ROOT"
success "前端已启动 (PID: $FRONTEND_PID)"

# ============================================================================
# 7. 就绪提示
# ============================================================================
echo ""
echo -e "${CYAN}========================================${NC}"
echo -e "${GREEN}  AutoPaper Hunter 已就绪！${NC}"
echo -e "${CYAN}========================================${NC}"
echo ""
echo -e "  ${BLUE}后端 API:${NC}  http://localhost:8000"
echo -e "  ${BLUE}API 文档:${NC}  http://localhost:8000/docs"
echo -e "  ${BLUE}前端界面:${NC}  http://localhost:5173"
echo ""
echo -e "  按 ${YELLOW}Ctrl+C${NC} 停止所有服务"
echo ""

# 等待子进程（阻塞直到收到信号）
wait
