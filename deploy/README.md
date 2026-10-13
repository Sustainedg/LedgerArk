# 部署到云服务器

单进程形态：**nginx（HTTPS + HTTP/2）→ uvicorn（仅 127.0.0.1）**。
后端既托管 API 也托管前端静态资源（`config.yaml` 的 `serve_static: true`），
所以只有一个上游。

## 为什么必须有 nginx 这一层

| 事项 | 只跑 uvicorn 会怎样|
|---|---|
| **HTTPS** | Service Worker **完全不注册**（非安全上下文），离线外壳功能消失。`frontend/js/core/pwa.js` 里`if (!('serviceWorker' in navigator)) return;` |
| **HTTP/2** | 首屏 64 个 ES 模块受 HTTP/1.1 的 6 连接上限约束，依赖图 5 层，只能分批并发 |
| **gzip** | 后端已有 `GZipMiddleware`，直连也有效；但静态资源在 nginx 压更省后端 CPU |
| **上传** | 无nginx 时用应用自己的上传端点，没有 1m 限制（该限制只来自 nginx） |

## 步骤

### 1. 后端只监听本机

`config/config.yaml`：

```yaml
server:
  host: 127.0.0.1        # ⚠️ 不要改成 0.0.0.0
  port: 8000
  serve_static: true
```

`host` 保持 `127.0.0.1`，公网入口**只**由 nginx 承担。
改成 `0.0.0.0` 等于把一个没配HTTPS、没有限流、没有安全头的服务直接暴露。

### 2. CORS 收紧（公网部署必做）

同源部署下**根本不需要 CORS**。`config/config.yaml` 里默认是：

```yaml
  cors_origins:
    - "*"
```

上云前把它改成实际域名，或留空数组（同源，最安全）：

```yaml
  cors_origins: []       # 同源部署：nginx 与前端同域，不需要 CORS
```

⚠️ 为什么必须改：`backend/app/main.py` 里是
`allow_origins=settings.cors_origins` + `allow_credentials=True`。
`"*"` 配`allow_credentials` 等于**允许任意站点发带凭证的跨域请求**。
本机开发无所谓，一旦挂到公网域名下就成了可被利用的入口。

### 3. JWT 密钥必须改

`config/config.yaml` 的 `auth.secret` 默认值是 `change-me-in-production`。
公网部署不改等于**任何人都能伪造任意用户的令牌**。改成随机长串：

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 4. nginx

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/ledger
sudo ln -s /etc/nginx/sites-available/ledger /etc/nginx/sites-enabled/
# 改掉里面的 server_name 与两行证书路径
sudo nginx -t          # 必须通过
sudo systemctl reload nginx
```

证书（Let's Encrypt）：

```bash
sudo certbot certonly --nginx -d ledger.example.com
sudo systemctl reload nginx
```

### 5. 进程守护

`run_server.sh` 是本机开发脚本（含 macOS 绝对路径，已 gitignore），**不要**直接拿去用。
用 systemd：

```ini
[Unit]
Description=LedgerArk
After=network.target

[Service]
WorkingDirectory=/srv/ledgerark/backend
ExecStart=/srv/ledgerark/.venv/bin/python run.py
Restart=always
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

systemd 同样建议清掉代理环境变量（理由见 `run_server.sh` 的注释：
桌面/沙箱常把 `HTTP_PROXY` 设成回环短命代理，会把AI 面板的出网请求一起带偏）。

## 验证清单

```bash
# ① 必须 2xx，且有 content-encoding（说明后端 gzip 生效）
curl -sI -H "Accept-Encoding: gzip" https://ledger.example.com/js/app.js | grep -iE "HTTP/|content-encoding|cache-control"

# ② HTTP/2 生效（HTTP/2.0）
curl -sI --http2 https://ledger.example.com/ | grep -iE "HTTP/"

# ③ /api 不被缓存
curl -sI https://ledger.example.com/api/state | grep -i cache-control

# ③b 附件预览**被**缓存（2026-10-12 P0 起的唯一例外，需带头登录）
#     期望：cache-control: private, max-age=31536000, immutable + etag: "sha256-..."
curl -sI -H "Authorization: Bearer <token>" \
  https://ledger.example.com/api/attachments/<附件id>/view | grep -iE "cache-control|etag"
#     再带 If-None-Match 打一次，期望 304：
curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer <token>" \
  -H 'If-None-Match: "sha256-..."' \
  https://ledger.example.com/api/attachments/<附件id>/view

# ③c 后端磁盘读缓存（2026-10-13 P1）：预览两次后后端缓存目录应多出文件
ls -la <部署目录>/data/attachments-cache/ | head
#     期望：形如 <sha256>.jpg 的缓存文件（第一次预览回源时落盘）。
#     再预览同一附件应显著变快（慢挂载上 11.4s → 18ms 级）。
#     缓存目录是纯派生数据：整个删掉不影响账目，只是下次预览重新回源。
#     ⚠️ 需后端进程对该目录可写（懒创建）；不可写只降级为「每次都回源」，不报错。

# ④ Service Worker 能注册：浏览器 DevTools → Application → Service Workers 应为 activated
#    控制台执行 navigator.serviceWorker.controller !== null 应为 true
```

## 容易踩的三个坑

1. **HTTP 访问 → SW 不注册。** 用 `http://` 打开公网域名时，
   `navigator.serviceWorker` 是 `undefined`，`pwa.js` 静默 return，
   **控制台一行错都没有**，只是离线能力不见了。

2. **证书没自动续期 + HSTS 已开 → 站点彻底打不开。** 上面配置里 HSTS 先给
   `max-age=300`，确认 certbot 定时续期正常后再调到两年。

3. **别给 `/js/` 加 `immutable`。** 这个项目没有构建步骤，
   `js/` 下子模块的 URL 恒定（只有 `js/app.js?v=N` 一个缓存闸），
   挂上 `immutable` 会让改完的代码永远推不到用户那里。
   需要长缓存的第三方库已经在 `frontend/vendor/`，由后端单独发 `immutable`。
