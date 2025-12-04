#!/bin/bash
# Vestry Docker 验证脚本

echo "🐳 验证 Vestry Docker 部署..."
echo ""

# 1. 检查容器状态
echo "1️⃣ 检查容器状态..."
docker-compose ps
echo ""

# 2. 测试健康检查端点
echo "2️⃣ 测试健康检查..."
curl -s http://localhost:8000/health | python -m json.tool
echo ""

# 3. 测试 API 文档可访问性
echo "3️⃣ 测试 API 文档..."
STATUS=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/docs)
if [ "$STATUS" -eq 200 ]; then
    echo "✅ API 文档可访问: http://localhost:8000/docs"
else
    echo "❌ API 文档不可访问 (HTTP $STATUS)"
fi
echo ""

# 4. 检查日志中是否有错误
echo "4️⃣ 检查最近的日志..."
docker-compose logs --tail=20 vestry_brain
echo ""

echo "✅ 验证完成！"
echo "📖 访问 API 文档: http://localhost:8000/docs"
echo "📊 访问 ReDoc: http://localhost:8000/redoc"

