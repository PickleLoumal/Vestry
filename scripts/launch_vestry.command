#!/bin/bash
# Vestry 一键启动器
# 双击此文件即可启动后端 + 前端 + 浏览器
# 不需要打开 Cursor

set -e

PROJECT_ROOT="/Volumes/Pickle Samsung SSD/on-going Projects/006_Vestry"
FRONTEND_URL="http://localhost:5173"

cd "$PROJECT_ROOT"

# 1. 确保 Docker Desktop 在运行（start.sh 会检查 daemon，但 Docker.app 没开时它会退出）
if ! docker info >/dev/null 2>&1; then
    echo "→ Starting Docker Desktop..."
    open -a Docker
    echo "→ Waiting for Docker daemon (up to 60s)..."
    for i in {1..60}; do
        if docker info >/dev/null 2>&1; then
            echo "✓ Docker is ready"
            break
        fi
        sleep 1
    done
fi

# 2. 后台拉起后端 + 前端（start.sh 会自己处理「已经在跑」的情况）
./start.sh all &
START_PID=$!

# 3. 等前端端口起来再开浏览器
echo "→ Waiting for frontend on $FRONTEND_URL..."
for i in {1..30}; do
    if curl -s --max-time 1 "$FRONTEND_URL" >/dev/null 2>&1; then
        open "$FRONTEND_URL"
        echo "✓ Vestry is up at $FRONTEND_URL"
        break
    fi
    sleep 1
done

# 让窗口保持打开，方便看日志 / Ctrl+C 停止
wait $START_PID
