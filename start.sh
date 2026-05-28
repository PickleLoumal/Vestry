#!/bin/bash
# Vestry Development Server Startup Script
# Usage: ./start.sh [backend|frontend|all]

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND_PORT=8000
FRONTEND_PORT=5173

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

print_banner() {
    echo -e "${BLUE}"
    echo "╔═══════════════════════════════════════╗"
    echo "║         Vestry Dev Server             ║"
    echo "╚═══════════════════════════════════════╝"
    echo -e "${NC}"
}

check_docker_status() {
    # ============================================================
    # Docker 守护进程存活检查 (Defensive Programming)
    # 
    # 逻辑：
    # 1. 先检查 Docker 是否可用
    # 2. 如果不可用，给用户明确指示并优雅退出
    # 3. 如果可用，处理容器冲突
    # ============================================================
    
    echo -e "${BLUE}[Docker]${NC} Checking Docker status..."
    
    # 尝试连接 Docker daemon (最多等待 5 秒)
    local docker_ready=false
    for i in {1..5}; do
        if docker info >/dev/null 2>&1; then
            docker_ready=true
            break
        fi
        sleep 1
    done
    
    if [ "$docker_ready" = false ]; then
        echo ""
        echo -e "${RED}════════════════════════════════════════════════════════════${NC}"
        echo -e "${RED}  ⚠️  Docker Desktop 未运行或已崩溃${NC}"
        echo -e "${RED}════════════════════════════════════════════════════════════${NC}"
        echo ""
        echo -e "${YELLOW}请执行以下步骤：${NC}"
        echo -e "  1. 打开 Docker Desktop 应用"
        echo -e "  2. 等待 Docker 图标停止动画（约 60 秒）"
        echo -e "  3. 重新运行此脚本"
        echo ""
        echo -e "${YELLOW}如果 Docker 反复崩溃，尝试：${NC}"
        echo -e "  sudo killall -9 Docker && sleep 5 && open -a Docker"
        echo ""
        echo -e "${RED}脚本终止。${NC}"
        exit 1
    fi
    
    echo -e "${GREEN}[Docker]${NC} Docker daemon is running ✓"
    
    # ============================================================
    # 容器冲突检查
    # ============================================================
    
    # 检查 vestry_brain 是否占用端口 8000
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -q "vestry-brain"; then
        echo -e "${YELLOW}[Docker]${NC} Stopping vestry_brain (port 8000 conflict)..."
        docker stop vestry-brain >/dev/null 2>&1 || true
        sleep 2
        echo -e "${GREEN}[Docker]${NC} vestry_brain stopped ✓"
    fi
    
    # ============================================================
    # 确保 PostgreSQL Ledger 运行 (后端依赖)
    # ============================================================
    if docker ps --format '{{.Names}}' 2>/dev/null | grep -q "vestry-ledger-db"; then
        echo -e "${GREEN}[Docker]${NC} PostgreSQL ledger DB is running ✓"
    else
        echo -e "${YELLOW}[Docker]${NC} Starting PostgreSQL ledger DB..."
        if docker-compose up -d ledger_db >/dev/null 2>&1; then
            echo -e "${YELLOW}[Docker]${NC} Waiting for PostgreSQL to be ready (up to 30s)..."
            for i in {1..30}; do
                if docker exec vestry-ledger-db pg_isready -U vestry -d vestry_ledger >/dev/null 2>&1; then
                    echo -e "${GREEN}[Docker]${NC} PostgreSQL ledger DB is ready ✓"
                    break
                fi
                sleep 1
            done
        else
            echo -e "${RED}[Docker]${NC} Failed to start PostgreSQL ledger DB"
            echo -e "${YELLOW}[Docker]${NC} Backend may fail without DB connectivity"
        fi
    fi
    
    # ============================================================
    # 确保 RAG PostgreSQL (pgvector) 运行 (Memory/RAG 依赖)
    # ============================================================
    local RAG_PORT=5433
    if pg_isready -h localhost -p $RAG_PORT -q 2>/dev/null; then
        echo -e "${GREEN}[RAG DB]${NC} PostgreSQL+pgvector is running on port $RAG_PORT ✓"
    else
        echo -e "${YELLOW}[RAG DB]${NC} Starting PostgreSQL+pgvector..."
        if docker-compose up -d pgvector_db >/dev/null 2>&1; then
            echo -e "${YELLOW}[RAG DB]${NC} Waiting for PostgreSQL+pgvector to be ready (up to 30s)..."
            for i in {1..30}; do
                if docker exec vestry-pgvector pg_isready -U vestry -d vestry_rag >/dev/null 2>&1; then
                    echo -e "${GREEN}[RAG DB]${NC} PostgreSQL+pgvector is ready ✓"
                    break
                fi
                sleep 1
            done
        else
            echo ""
            echo -e "${RED}[RAG DB]${NC} Failed to start PostgreSQL+pgvector"
            echo -e "${YELLOW}[RAG DB]${NC} Session history, CFO knowledge, and success-case learning will be disabled."
            echo -e "${YELLOW}[RAG DB]${NC} To fix manually, run:"
            echo -e "${YELLOW}         ${NC} docker-compose up -d pgvector_db"
            echo ""
        fi
    fi

    echo ""
}

load_frontend_supabase_env() {
    local frontend_env="$PROJECT_ROOT/frontend/.env.local"

    if [ -n "${SUPABASE_URL:-}" ] || [ ! -f "$frontend_env" ]; then
        return 0
    fi

    local vite_supabase_url
    vite_supabase_url=$(grep -E '^VITE_SUPABASE_URL=' "$frontend_env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r')
    vite_supabase_url="${vite_supabase_url%\"}"
    vite_supabase_url="${vite_supabase_url#\"}"

    if [ -n "$vite_supabase_url" ]; then
        export SUPABASE_URL="$vite_supabase_url"
        echo -e "${GREEN}[Backend]${NC} Using Supabase auth URL from frontend/.env.local ✓"
    fi
}

run_backend_migrations() {
    echo -e "${GREEN}[Backend]${NC} Applying database migrations..."
    alembic upgrade head
    echo -e "${GREEN}[Backend]${NC} Database migrations applied ✓"
}

start_backend() {
    cd "$PROJECT_ROOT"
    
    # 检查后端是否已经在运行
    if lsof -nP -iTCP:${BACKEND_PORT} -sTCP:LISTEN >/dev/null 2>&1; then
        local existing_pid=$(lsof -tiTCP:${BACKEND_PORT} -sTCP:LISTEN 2>/dev/null | head -1)
        if [ "${FORCE_RESTART:-}" = "1" ]; then
            echo -e "${YELLOW}[Backend]${NC} Killing existing process on port ${BACKEND_PORT} (PID: $existing_pid)..."
            kill $existing_pid 2>/dev/null || true
            sleep 2
        else
            echo -e "${GREEN}[Backend]${NC} Already running on port ${BACKEND_PORT} (PID: $existing_pid) ✓"
            echo -e "${GREEN}[Backend]${NC} API Docs: http://localhost:${BACKEND_PORT}/docs"
            BACKEND_PID=$existing_pid
            return 0
        fi
    fi
    
    echo -e "${GREEN}[Backend]${NC} Starting FastAPI server on port ${BACKEND_PORT}..."
    
    # Check Docker status and handle conflicts
    check_docker_status
    
    if [ ! -d "venv" ]; then
        echo -e "${RED}Error: Virtual environment not found. Run 'python3 -m venv venv' first.${NC}"
        exit 1
    fi
    
    source venv/bin/activate
    load_frontend_supabase_env
    run_backend_migrations
    uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port $BACKEND_PORT &
    BACKEND_PID=$!
    echo -e "${GREEN}[Backend]${NC} Started with PID: $BACKEND_PID"
    echo -e "${GREEN}[Backend]${NC} API Docs: http://localhost:${BACKEND_PORT}/docs"
}

start_frontend() {
    cd "$PROJECT_ROOT/frontend"
    
    # 检查前端是否已经在运行 (检查 5173, 5174, 5175)
    local running_port=""
    for port in 5173 5174 5175; do
        if lsof -nP -iTCP:${port} -sTCP:LISTEN >/dev/null 2>&1; then
            running_port=$port
            break
        fi
    done
    
    if [ -n "$running_port" ]; then
        local existing_pid=$(lsof -tiTCP:${running_port} -sTCP:LISTEN 2>/dev/null | head -1)
        if [ "${FORCE_RESTART:-}" = "1" ]; then
            echo -e "${YELLOW}[Frontend]${NC} Killing existing process on port ${running_port} (PID: $existing_pid)..."
            kill $existing_pid 2>/dev/null || true
            sleep 2
        else
            echo -e "${YELLOW}[Frontend]${NC} Already running on port ${running_port} (PID: $existing_pid) ✓"
            echo -e "${YELLOW}[Frontend]${NC} URL: http://localhost:${running_port}"
            FRONTEND_PID=$existing_pid
            FRONTEND_PORT=$running_port
            return 0
        fi
    fi
    
    echo -e "${YELLOW}[Frontend]${NC} Starting Vite dev server on port ${FRONTEND_PORT}..."
    
    if [ ! -d "node_modules" ]; then
        echo -e "${YELLOW}[Frontend]${NC} Installing dependencies..."
        npm ci --legacy-peer-deps
    fi
    
    # ============================================================
    # OpenAPI Codegen - 自动同步后端类型到前端
    # ============================================================
    echo -e "${YELLOW}[Codegen]${NC} Waiting for backend OpenAPI spec..."
    
    local codegen_success=false
    for i in {1..15}; do
        if curl -s --max-time 2 http://localhost:${BACKEND_PORT}/openapi.json > /dev/null 2>&1; then
            echo -e "${YELLOW}[Codegen]${NC} Backend ready, generating TypeScript types..."
            if npm run codegen 2>/dev/null; then
                echo -e "${GREEN}[Codegen]${NC} Types synced: frontend/src/shared/api/schema.ts ✓"
                codegen_success=true
            else
                echo -e "${RED}[Codegen]${NC} Generation failed (check npm run codegen manually)"
            fi
            break
        fi
        echo -ne "\r${YELLOW}[Codegen]${NC} Waiting for backend... ${i}/15s"
        sleep 1
    done
    echo ""
    
    if [ "$codegen_success" = false ]; then
        echo -e "${YELLOW}[Codegen]${NC} Skipped - backend not ready. Run manually: cd frontend && npm run codegen"
    fi
    
    npm run dev &
    FRONTEND_PID=$!
    echo -e "${YELLOW}[Frontend]${NC} Started with PID: $FRONTEND_PID"
    echo -e "${YELLOW}[Frontend]${NC} URL: http://localhost:${FRONTEND_PORT}"
}

stop_services() {
    echo -e "\n${RED}Stopping services...${NC}"
    
    # Kill backend
    if [ ! -z "$BACKEND_PID" ]; then
        kill $BACKEND_PID 2>/dev/null || true
        echo -e "${GREEN}[Backend]${NC} Stopped"
    fi
    
    # Kill frontend
    if [ ! -z "$FRONTEND_PID" ]; then
        kill $FRONTEND_PID 2>/dev/null || true
        echo -e "${YELLOW}[Frontend]${NC} Stopped"
    fi
    
    # Also kill any remaining processes on our ports
    lsof -tiTCP:$BACKEND_PORT -sTCP:LISTEN | xargs kill -9 2>/dev/null || true
    lsof -tiTCP:$FRONTEND_PORT -sTCP:LISTEN | xargs kill -9 2>/dev/null || true
    
    echo -e "${BLUE}All services stopped.${NC}"
    exit 0
}

# Trap Ctrl+C
trap stop_services SIGINT SIGTERM

print_banner

case "${1:-all}" in
    restart)
        FORCE_RESTART=1
        start_backend
        sleep 2
        start_frontend
        echo -e "\n${BLUE}═══════════════════════════════════════${NC}"
        echo -e "${BLUE}All services restarted!${NC}"
        echo -e "${GREEN}Backend:${NC}  http://localhost:${BACKEND_PORT}"
        echo -e "${GREEN}API Docs:${NC} http://localhost:${BACKEND_PORT}/docs"
        echo -e "${YELLOW}Frontend:${NC} http://localhost:${FRONTEND_PORT}"
        echo -e "${BLUE}═══════════════════════════════════════${NC}"
        echo -e "\n${BLUE}Press Ctrl+C to stop all services${NC}"
        wait
        ;;
    backend)
        start_backend
        echo -e "\n${BLUE}Press Ctrl+C to stop${NC}"
        wait $BACKEND_PID
        ;;
    frontend)
        start_frontend
        echo -e "\n${BLUE}Press Ctrl+C to stop${NC}"
        wait $FRONTEND_PID
        ;;
    all)
        start_backend
        sleep 2
        start_frontend
        echo -e "\n${BLUE}═══════════════════════════════════════${NC}"
        echo -e "${BLUE}All services started!${NC}"
        echo -e "${GREEN}Backend:${NC}  http://localhost:${BACKEND_PORT}"
        echo -e "${GREEN}API Docs:${NC} http://localhost:${BACKEND_PORT}/docs"
        echo -e "${YELLOW}Frontend:${NC} http://localhost:${FRONTEND_PORT}"
        echo -e "${BLUE}═══════════════════════════════════════${NC}"
        echo -e "\n${BLUE}Press Ctrl+C to stop all services${NC}"
        wait
        ;;
    stop)
        echo -e "${RED}Stopping any running Vestry services...${NC}"
        lsof -tiTCP:$BACKEND_PORT -sTCP:LISTEN | xargs kill -9 2>/dev/null || true
        lsof -tiTCP:$FRONTEND_PORT -sTCP:LISTEN | xargs kill -9 2>/dev/null || true
        echo -e "${GREEN}Done.${NC}"
        ;;
    codegen)
        echo -e "${YELLOW}[Codegen]${NC} Generating TypeScript types from OpenAPI spec..."
        
        # Check if backend is running
        if ! curl -s --max-time 2 http://localhost:${BACKEND_PORT}/openapi.json > /dev/null 2>&1; then
            echo -e "${RED}[Codegen]${NC} Backend not running on port ${BACKEND_PORT}"
            echo -e "${YELLOW}[Codegen]${NC} Start backend first: ./start.sh backend"
            exit 1
        fi
        
        cd "$PROJECT_ROOT/frontend"
        if npm run codegen; then
            echo -e "${GREEN}[Codegen]${NC} Success! Types updated in:"
            echo -e "${GREEN}         ${NC} frontend/src/shared/api/schema.ts"
            echo -e "${GREEN}         ${NC} Re-export from: frontend/src/shared/api/types.ts"
        else
            echo -e "${RED}[Codegen]${NC} Failed. Check npm run codegen output."
            exit 1
        fi
        ;;
    *)
        echo "Usage: $0 [backend|frontend|all|restart|stop|codegen]"
        echo ""
        echo "Commands:"
        echo "  backend   - Start only the FastAPI backend"
        echo "  frontend  - Start only the Vite frontend"
        echo "  all       - Start both services (default, skips if already running)"
        echo "  restart   - Kill existing + restart both (ensures fresh HMR)"
        echo "  stop      - Stop all running services"
        echo "  codegen   - Regenerate TypeScript types from backend OpenAPI"
        exit 1
        ;;
esac
