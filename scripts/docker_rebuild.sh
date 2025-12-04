#!/bin/bash
# Vestry Docker 完整重建与启动脚本
# 用途：清理旧容器、重新构建镜像、启动所有服务

set -e  # 遇到错误立即退出

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 打印带颜色的消息
print_step() {
    echo -e "${BLUE}==>${NC} $1"
}

print_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠️  $1${NC}"
}

print_error() {
    echo -e "${RED}❌ $1${NC}"
}

# 检查是否在项目根目录
if [ ! -f "docker-compose.yml" ]; then
    print_error "错误：请在项目根目录运行此脚本"
    exit 1
fi

echo ""
echo "╔════════════════════════════════════════════════════════════╗"
echo "║         Vestry Docker 完整重建与启动流程                  ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""

# ============================================================
# 第 1 步：停止并清理现有容器
# ============================================================
print_step "第 1 步：停止并清理现有容器..."
if docker-compose ps | grep -q "Up"; then
    print_warning "发现运行中的容器，正在停止..."
    docker-compose down
    print_success "容器已停止"
else
    print_success "没有运行中的容器"
fi
echo ""

# ============================================================
# 第 2 步：清理旧镜像（可选）
# ============================================================
print_step "第 2 步：清理旧的 vestry_brain 镜像..."
OLD_IMAGE=$(docker images -q 006_vestry-vestry_brain 2>/dev/null)
if [ -n "$OLD_IMAGE" ]; then
    print_warning "发现旧镜像 $OLD_IMAGE，正在删除..."
    docker rmi -f $OLD_IMAGE 2>/dev/null || true
    print_success "旧镜像已删除"
else
    print_success "没有旧镜像需要清理"
fi
echo ""

# ============================================================
# 第 3 步：检查环境配置
# ============================================================
print_step "第 3 步：检查环境配置..."
if [ ! -f "config/.env.local" ]; then
    print_error "错误：config/.env.local 文件不存在"
    print_warning "请先创建配置文件"
    exit 1
fi
print_success "环境配置文件存在"
echo ""

# ============================================================
# 第 4 步：重新构建镜像
# ============================================================
print_step "第 4 步：重新构建 vestry_brain 镜像..."
echo "这可能需要几分钟时间..."
if docker-compose build --no-cache vestry_brain; then
    print_success "镜像构建成功"
else
    print_error "镜像构建失败"
    exit 1
fi
echo ""

# ============================================================
# 第 5 步：启动所有服务
# ============================================================
print_step "第 5 步：启动所有服务..."
if docker-compose up -d; then
    print_success "服务启动成功"
else
    print_error "服务启动失败"
    exit 1
fi
echo ""

# ============================================================
# 第 6 步：等待服务就绪
# ============================================================
print_step "第 6 步：等待服务就绪..."
echo "等待 15 秒让服务完全启动..."
for i in {15..1}; do
    echo -ne "\r剩余 $i 秒...  "
    sleep 1
done
echo -e "\r${GREEN}✅ 等待完成${NC}          "
echo ""

# ============================================================
# 第 7 步：验证服务状态
# ============================================================
print_step "第 7 步：验证服务状态..."
echo ""
docker-compose ps
echo ""

# ============================================================
# 第 8 步：健康检查
# ============================================================
print_step "第 8 步：执行健康检查..."

# 检查数据库
if docker-compose ps ledger_db | grep -q "Up"; then
    print_success "数据库服务运行正常"
else
    print_error "数据库服务未运行"
fi

# 检查 Firefly
if docker-compose ps ledger_core | grep -q "Up"; then
    print_success "Firefly 服务运行正常"
else
    print_error "Firefly 服务未运行"
fi

# 检查 Vestry Brain
if docker-compose ps vestry_brain | grep -q "Up"; then
    print_success "Vestry Brain 服务运行正常"
else
    print_error "Vestry Brain 服务未运行"
fi

echo ""

# ============================================================
# 第 9 步：API 端点测试
# ============================================================
print_step "第 9 步：测试 API 端点..."

# 测试健康检查端点
echo -n "测试 /health 端点... "
if curl -s -f http://localhost:8000/health > /dev/null 2>&1; then
    print_success "健康检查通过"
else
    print_warning "健康检查失败（服务可能还在启动中）"
fi

# 测试 API 文档
echo -n "测试 /docs 端点... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/docs 2>/dev/null)
if [ "$STATUS" -eq 200 ]; then
    print_success "API 文档可访问"
else
    print_warning "API 文档不可访问 (HTTP $STATUS)"
fi

echo ""

# ============================================================
# 第 10 步：显示日志摘要
# ============================================================
print_step "第 10 步：最近的日志..."
echo ""
echo "--- Vestry Brain 日志（最后 15 行）---"
docker-compose logs --tail=15 vestry_brain
echo ""

# ============================================================
# 完成
# ============================================================
echo "╔════════════════════════════════════════════════════════════╗"
echo "║                   🎉 部署完成！                            ║"
echo "╚════════════════════════════════════════════════════════════╝"
echo ""
echo "📊 服务访问地址："
echo "   • API 文档:    http://localhost:8000/docs"
echo "   • ReDoc:       http://localhost:8000/redoc"
echo "   • 健康检查:    http://localhost:8000/health"
echo "   • Firefly UI:  http://localhost:8080"
echo ""
echo "🔧 常用命令："
echo "   • 查看日志:    docker-compose logs -f vestry_brain"
echo "   • 查看状态:    docker-compose ps"
echo "   • 停止服务:    docker-compose down"
echo "   • 重启服务:    docker-compose restart vestry_brain"
echo ""
echo "💡 提示："
echo "   • 如果 API 不可访问，请等待几秒后重试"
echo "   • 使用 'docker-compose logs -f' 查看实时日志"
echo ""

