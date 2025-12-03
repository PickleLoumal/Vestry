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

start_backend() {
    echo -e "${GREEN}[Backend]${NC} Starting FastAPI server on port ${BACKEND_PORT}..."
    cd "$PROJECT_ROOT"
    
    if [ ! -d "venv" ]; then
        echo -e "${RED}Error: Virtual environment not found. Run 'python3 -m venv venv' first.${NC}"
        exit 1
    fi
    
    source venv/bin/activate
    uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port $BACKEND_PORT &
    BACKEND_PID=$!
    echo -e "${GREEN}[Backend]${NC} Started with PID: $BACKEND_PID"
    echo -e "${GREEN}[Backend]${NC} API Docs: http://localhost:${BACKEND_PORT}/docs"
}

start_frontend() {
    echo -e "${YELLOW}[Frontend]${NC} Starting Vite dev server on port ${FRONTEND_PORT}..."
    cd "$PROJECT_ROOT/frontend"
    
    if [ ! -d "node_modules" ]; then
        echo -e "${YELLOW}[Frontend]${NC} Installing dependencies..."
        npm install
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
    lsof -ti:$BACKEND_PORT | xargs kill -9 2>/dev/null || true
    lsof -ti:$FRONTEND_PORT | xargs kill -9 2>/dev/null || true
    
    echo -e "${BLUE}All services stopped.${NC}"
    exit 0
}

# Trap Ctrl+C
trap stop_services SIGINT SIGTERM

print_banner

case "${1:-all}" in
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
        lsof -ti:$BACKEND_PORT | xargs kill -9 2>/dev/null || true
        lsof -ti:$FRONTEND_PORT | xargs kill -9 2>/dev/null || true
        echo -e "${GREEN}Done.${NC}"
        ;;
    *)
        echo "Usage: $0 [backend|frontend|all|stop]"
        echo ""
        echo "Commands:"
        echo "  backend   - Start only the FastAPI backend"
        echo "  frontend  - Start only the Vite frontend"
        echo "  all       - Start both services (default)"
        echo "  stop      - Stop all running services"
        exit 1
        ;;
esac

