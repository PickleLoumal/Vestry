#!/bin/bash
# Vestry Docker 快速启动脚本
# 用途：启动已构建的服务（不重新构建）

set -e

# 颜色定义
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m'

print_step() {
    echo -e "${BLUE}==>${NC} $1"
}

print_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

# 检查是否在项目根目录
if [ ! -f "docker-compose.yml" ]; then
    echo "❌ 错误：请在项目根目录运行此脚本"
    exit 1
fi

echo ""
echo "╔════════════════════════════════════════════════════════════╗"
echo "║              Vestry Docker 快速启动                        ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""

print_step "启动所有服务..."
docker-compose up -d

echo ""
print_step "等待服务就绪（10 秒）..."
sleep 10

echo ""
print_step "服务状态："
docker-compose ps

echo ""
print_success "启动完成！"
echo ""
echo "📊 访问地址："
echo "   • API 文档: http://localhost:8000/docs"
echo "   • 健康检查: http://localhost:8000/health"
echo ""

