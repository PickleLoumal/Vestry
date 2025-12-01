# Firefly-Headless 启动说明

本地先跑通 Firefly III (ledger_core + ledger_db)，后续 Python-Brain 与 LLM Family 才能对账本做 API 调用。

## 1. 准备配置

编辑 `config/firefly-headless.env`，至少修改以下项：

- `APP_KEY`：生成一个新的 key，例如 `docker run --rm fireflyiii/core:latest php artisan key:generate --show`
- `SITE_OWNER`：管理员邮箱
- `APP_URL`：如果端口或域名不同，请同步调整
- `DB_PASSWORD`、`STATIC_CRON_TOKEN`：改为你自己的值

## 2. 启动容器

```bash
docker compose up -d ledger_db ledger_core
```

- 首次启动会自动迁移数据库；可用 `docker compose logs -f ledger_core` 观察到 “Application ready!” 后再继续。

## 3. 创建管理员与 API Token

1) 访问 `http://localhost:8080`，按引导创建管理员账号（或用 CLI：`docker compose exec ledger_core php artisan firefly-iii:create-user --email you@example.com`）。  
2) 登录后在 Profile → OAuth → Personal Access Tokens 生成一个 Token，用于后续 API 调用。

## 4. 健康检查

用上一步的 Token 直接打 API：

```bash
curl -H "Authorization: Bearer <PAT>" http://localhost:8080/api/v1/transactions
```

看到 200 响应即可确认 Firefly-Headless 已就绪。
