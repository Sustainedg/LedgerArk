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

---

## 附：Docker 部署（可选形态）

上面那套是**裸机**形态（systemd + nginx）。若你更想用容器，仓库里另有一套：

| 文件 | 作用 |
| --- | --- |
| [Dockerfile](Dockerfile) | 单容器镜像：一个进程同时提供 API 与前端静态资源 |
| [docker-compose.yml](docker-compose.yml) | 起容器 + 两个命名卷（数据 / 配置）+ 健康检查 |
| [entrypoint.sh](entrypoint.sh) | 首次启动生成 config.yaml（含**随机 JWT 密钥**）后 exec uvicorn |
| [../.dockerignore](../.dockerignore) | 构建上下文过滤（挡掉 .git、真实账本、测试、文档） |

### 起法

```bash
# 在**仓库根**执行（构建上下文必须是根：镜像要同时拿 backend/ 与 frontend/）
docker compose -f deploy/docker-compose.yml up -d --build

# 看状态 / 日志
docker compose -f deploy/docker-compose.yml ps
docker compose -f deploy/docker-compose.yml logs -f
```

起来后容器只发布到**宿主机回环** `127.0.0.1:8000`。公网入口仍然要自己加一层
HTTPS 反代 —— 与裸机形态同理（Service Worker 只在安全上下文注册，见本文开头）。
把前面的 nginx 配置对着 `127.0.0.1:8000` 用即可。

想先本机试用，把 compose 里的 ports 改成 `"8000:8000"`（或直接
「docker run -p 8000:8000」），然后访问 `http://127.0.0.1:8000`。

### 四个与裸机不同的点

1. **必须单进程**。定时任务（APScheduler：定期交易 01:00 / 待办扫描 01:30 /
   到期检查每 5 分钟）跑在**进程内**，多 worker / 多副本会各扫一遍
   ⇒ **定期交易被重复记账**。镜像里没有 `--workers`，也**不要**加。
2. **基础镜像不能换 alpine**。本项目带 C 扩展的依赖（cryptography / Pillow /
   SQLAlchemy / psycopg）实测 wheel 都是 `manylinux_2_34`（要 glibc ≥ 2.34），
   musl 装不上，换 alpine 会整批退回源码编译。
3. **时区要显式给**。slim 镜像不带时区库；`TZ=Asia/Shanghai` + 镜像里装的
   `tzdata` 才能让上面的定时任务按本地时间跑，否则静默按 UTC。
4. **权限**。容器以 uid **10001** 非 root 运行。compose 用的两个**命名卷**由 Docker
   按镜像内属主创建，不用管；若你改成**绑定挂载**（如 `../data:/app/data` ——
   相对路径基准是**本目录 deploy/**，`../data` 才是仓库根的 `data/`），
   要先在宿主机 `sudo chown -R 10001:10001 ./data ./config`，否则启动即
   `Permission denied`（entrypoint 会明确报出来，不会闷着）。

### 数据放在哪

只持久化两个卷，删容器不丢数据：

* `ledger-data` → 容器的 `/app/data`（ledger.db + 附件 + 头像 + 附件缓存 + 备份）
* `ledger-config` → 容器的 `/app/config`（首次启动由模板生成，JWT 密钥随机生成并**随卷持久化**）

⚠️ 想看 / 改配置：

```bash
docker compose -f deploy/docker-compose.yml exec ledgerark cat /app/config/config.yaml
```

**别把它改成每次启动都重新生成** —— 密钥一变，所有登录令牌立即失效（表现为「总被踢下线」）。

### 更新机制

应用里的「**设置 → 系统设置 → 系统信息 → 检查更新 / 一键更新 / 回滚**」走
**GitHub Release**（`backend/app/core/selfupdate*.py`）：查最新 Release →
下载产物包 → 校验 SHA256 → 解压成 `releases/<版本>/` → 原子切 `current` 指针 →
`os.execv` 原地重启（**同 PID**，容器不退出）。

**判据是 Release，不是 main 分支** —— 只有真正发布出去的版本才算更新，
main 上的日常提交不触发（旧口径「落后 N 个提交」会把每个开发中的提交都当成新版本）。

> 📌 完整机制、字段口径、安全约束与故障排查见
> [`docs/核心/系统更新机制.md`](../docs/核心/系统更新机制.md)。

#### 目录布局

```
/app/
├── releases/          ← 版本目录 + current 软链（**命名卷**，容器重建不丢）
│   ├── V0.1.5/  V0.1.6/
│   └── current -> V0.1.6
├── data/              ← 命名卷
└── config/            ← 命名卷
```

**更新不是覆盖文件，是「解压成新目录 + 切指针」。** 所以：

- **回滚 = 切软链**回旧版本目录 —— 瞬时、原子、离线可用（旧版本原封不动还在）；
- 更新失败时**当前版本不受影响**（新版本装在独立目录，全部成功才切指针）；
- `releases/` 最多留 **3 个版本**（含当前运行的那个），超出清理。

#### 启动时的版本准备

`deploy/entrypoint.sh` 按这个顺序决定跑哪份代码：

```
current 指向的版本完整        → 直接用
current 指向的版本不完整      → 重新选 releases/ 里版本号最高的完整目录
releases/ 里有完整版本        → 选最高的，建 current 软链
releases/ 是空的              → 从 GitHub 下载最新 Release 装进去
                              └─ 装不上（离线 / 没有 Release）→ 用镜像自带代码兜底
```

**镜像自带的代码只是兜底**，运行主体是 `releases/current`。
所以 `releases/` **必须是卷**（compose 里已配 `ledger-releases`），
否则容器重建后版本目录全丢，更新成果归零。

#### 凭据：默认不需要

公开仓库**匿名可读** ⇒ 不配任何 token 也能检测与下载。

| 变量 | 何时需要 | 作用 |
|---|---|---|
| `LEDGER_UPDATE_REPO` | 用自己的 fork 时 | 更新源仓库（`owner/repo`） |
| `LEDGER_UPDATE_TOKEN` | 要提高额度 / 用私有仓库 | GitHub token（匿名 60 次/小时；带 token 5000 次/小时） |
| `HTTP_PROXY` / `HTTPS_PROXY` | 容器内访问 GitHub 不通时 | httpx 默认采信这两个环境变量 |

> ⚠️ 旧的 `GIT_TOKEN` + credential helper 那套**整套删掉了** —— 现在不依赖 git，
> 那套配置是为了绕开「容器里没有 .git」而堆出来的，没有存在理由。

#### 两条更新路径

| 路径 | 管什么 | 怎么触发 |
|---|---|---|
| **应用内按钮** | 代码 + Python 依赖 | 网页「设置 → 系统设置 → 系统信息」 |
| **宿主机 `docker compose up -d --build`** | 一切（含系统包 / Python 版本 / Dockerfile） | SSH 命令行 |

按钮搞不定的（系统包、Python 版本、Dockerfile 本身）仍需重建镜像。

### 关于本套配置的验证程度（如实标注）

本机**没有 docker**，所以 `Dockerfile` / `compose` **未经真实构建验证**。
已验证的是**等价的宿主机推演**：按镜像布局（`/app/{backend,frontend,config,data}`、
去掉 `tests/` 与 `__pycache__`）真起了一次服务 —— 能建库并迁移到 `schema=0037`、
`/` 与 `/sw.js` 返回 200、`/api/mcp` 无令牌返回 401、重启后密钥与账本库都还在。
构建镜像时若遇到问题，优先怀疑：基础镜像 tag、pip 源可达性、卷属主。

## 系统架构只读页与 `docs/架构/` 打包（NIH-219 / NIH-225）

- **为什么五份必须进镜像**：设置 → 系统信息 →「系统架构」的正文来自
  `docs/架构/` 的当前文件（`PROJECT_DIR / "docs" / "架构"`）。生产环境如果没有
  这五份文件，页面五份全部显示「暂缺」——本地测试通过、线上 100% 不可用。
- **为什么其余 `docs/` 不进镜像**：运行时只读固定清单内的五份；把整个目录打进去
  既增大镜像，也会扩大敏感文档面。`.dockerignore` 的写法是
  `docs/**` → `!docs/` → `!docs/架构/` → 逐份 `!docs/架构/<文件名>`；
  父目录被排除时，直接反选子文件**不生效**。
- **更新方式**：`docs/架构/` 五份随发布包（`ledgerark.tar.gz`）一起打包，
  因此应用内一键更新会刷新它们 —— 改完 `docs/架构/` 重新发版即可。
  仅当改动的是 Dockerfile / 基础镜像 / 系统包时，才需要重新构建镜像
  （`docker compose -f deploy/docker-compose.yml up -d --build`）。
- **验证**：构建后 `docker run --rm ledgerark:latest ls /app/docs/架构` 应恰好是
  五份文件；登录后请求 `GET /api/meta/architecture`，五份 `status` 均为
  `available`。

---

## 附：设计稿演示站（`demo-station.py`）

`docs/待开发/` 里的**未实施设计稿**（当前：AI 记账搭子 20 款移动端主界面）
需要一个独立于线上账本的静态站点来展示与选型，用的就是这个包装器。

| 项 | 值 |
| --- | --- |
| 脚本 | [`deploy/demo-station.py`](demo-station.py)（**零第三方依赖**，只用标准库） |
| 静态根 | `docs/待开发/ai-assistant` |
| 端口 | `8100`（避开 `8000/8002/8003/8004` 等业务端口） |
| pypanel 服务名 | `LedgerArk-AI记账搭子20款`（分组「LedgerArk」，随面板自启） |
| 访问 | `http://<服务器内网 IP>:8100/` |

```bash
# 手动起（仓库根执行）
python3 deploy/demo-station.py --root docs/待开发/ai-assistant --port 8100 --host 0.0.0.0
```

为什么要自己包一层而不是 `python3 -m http.server`：

1. **可选 Basic Auth**：设计稿是**未选定的方案**，默认免认证仅限局域网；
   设 `DEMO_PASSWORD=xxx` 即开启（`127.0.0.1` 仍免认证，方便自查）。
2. **MIME 正确**：`.js` / `.css` / `.svg` 的 Content-Type 不对时浏览器会拒绝加载。
3. **防路径穿越**：解析后的路径必须仍在 root 内，并阻断 `.git` 等内部目录。
4. **适配 pypanel**：日志走标准 logging（stdout），收到 `SIGTERM` 优雅退出
   （`server.shutdown()` 必须在**另一个线程**调用，否则与 `serve_forever()` 死锁）。

> 这套东西**不参与线上账本**：不读数据库、不碰 `/api/**`、不写 `localStorage`；
> 演示页里的金额全是浏览器内存里的假数据。
