# 部署到云服务器

单进程形态：**nginx（HTTPS + HTTP/2）→ uvicorn（仅 127.0.0.1）**。
后端既托管 API 也托管前端静态资源（`config.yaml` 的 `serve_static: true`），
所以只有一个上游。

## 为什么必须有 nginx 这一层

| 事项 | 只跑 uvicorn 会怎样|
|---|---|
| **HTTPS** | Service Worker **完全不注册**（非安全上下文），离线外壳功能消失。`frontend/js/core/pwa.js` 里`if (!('serviceWorker' in navigator)) return;` |
| **HTTP/2** | 首屏要拉 **76 个 ES 模块**（口径：从 `js/app.js` 出发、沿**静态** `import` / `export … from` 相对路径可达的 `.js` 文件数，**不含 `app.js` 自身** —— 2026-10-20 复算 76，含 `app.js` 是 77；`registry.js` 里按变量路径懒加载的视图**不在首屏内**，只有点开对应菜单才拉，全量拉满才到 116 个。📌 旧注写的「含 `import()` 动态引入的视图……只算静态 import 是 27 个」与本次复算对不上，**那个 27 待复核**，故此处只保留可复现的 76）受 HTTP/1.1 的 6 连接上限约束，依赖图 5 层（口径：分层依赖栈 `app → registry/actions → views → forms → ui → core` 共 6 级 = 5 次跳转；**不是** import 链长度 —— 按文件算最长 7 跳，含 `import()` 是 10 跳），只能分批并发 |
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

### 2. CORS 收紧（**前后端分离部署**才需要）

同源部署下**根本不需要 CORS**，而 `config/config.yaml`（模板 `config.example.yaml` 同）
**现在的默认值已经就是空数组**：

```yaml
  cors_origins: []       # 同源部署：nginx 与前端同域，不需要 CORS
```

同源部署（本仓库的默认形态）**这一步不用做**。只有前端被放到另一个域名下时，
才把实际来源逐个列出：

```yaml
  cors_origins:
    - https://app.example.com
```

⚠️ 为什么**不要**写 `"*"`：`backend/app/main.py` 里是
`allow_origins=settings.cors_origins` + `allow_credentials=True`。
`"*"` 配`allow_credentials` 等于**允许任意站点发带凭证的跨域请求**。
本机开发无所谓，一旦挂到公网域名下就成了可被利用的入口 ——
所以后端在启动时也会就 `cors_origins` 含 `"*"` 打一条告警
（`backend/app/main.py` 的 `origins` 检查）。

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

`run_server.sh` 是本机开发脚本（含 macOS 绝对路径，已 gitignore、**不在仓库里**），
**不要**直接拿去用。用 systemd：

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

systemd 同样建议清掉代理环境变量（桌面/沙箱常把 `HTTP_PROXY` 设成回环短命代理，
而 `httpx` 默认会把环境代理应用到**包括回环 / 内网**在内的所有请求上 ——
WebDAV 指向内网地址时尤其容易踩）。
📌 **历史注：代码侧那层防护已随 2026-10-20「去 AI 化」一并移除。**
原先是 `modules/reports/services/llm.py::trust_env_for()`（对本机与内网端点一律直连，
要强制采信环境代理时置 `LEDGER_LLM_TRUST_ENV=1`）—— **该文件与那个环境变量都已删除**，
所以「清掉代理环境变量」现在没有代码兜底，只能在外层做
（本地启动脚本 `run_server.sh` 里的 `unset`）。
**该脚本不在仓库里**，所以理由在这里写全，不必去翻它的注释。

### 6. 远程 MCP 客户端（可选）

在另一台机器上用 Cursor / Claude Code 等连本服务的 `/api/mcp` 时，多一层要留意：
`GET /api/mcp` 是**长连 SSE 流**，而 nginx 默认 `proxy_buffering on` 会把流攒在缓冲里
（症状：直连正常、经反代卡到超时，而服务端日志什么都看不到）。

* 应用侧**已经**对 `/api/mcp` 的每条响应发 `X-Accel-Buffering: no`（nginx 认它、按**这一条
  响应**关缓冲）⇒ 多数情况下不用改本文件。
* 但本文件里的 `proxy_read_timeout 180s` 仍会掐断长连，需要时自行加一条
  `location = /api/mcp { ... }`；完整片段、`location` 精确匹配与 `add_header` 继承的两条
  注意事项、以及「**本机无 nginx、未做 `nginx -t` 校验**」的如实标注，见
  [docs/核心/MCP 接入.md](<../docs/核心/MCP 接入.md>) 的「经反向代理部署」一节。

> 📌 `deploy/nginx.conf` **有意没动**：它是一份无法在本机校验的部署配置，
> 改动请在你的环境里 `nginx -t` 通过后再 reload。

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
