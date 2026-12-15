# ==============================================================
# LedgerArk · 单容器镜像
#
# ⚠️ 这里**刻意不写** `# syntax=docker/dockerfile:1`：那行会让 BuildKit 去
#    docker.io 拉一个 14MB 的“前端镜像”，在受限网络里可能几十 KB/s 地卡住。
#    本文件没有用任何 BuildKit 专属语法（无 heredoc / 无 --mount），去掉它无影响。
# --------------------------------------------------------------
# 形态：**后端 + 前端静态资源在同一个进程里**（`server.serve_static: true`），
#       容器内**不装 nginx** —— 只监听 8000，公网入口交给宿主机反代
#       （HTTPS + HTTP/2；Service Worker 只在安全上下文注册，见 deploy/README.md）。
#
# 为什么是 bookworm-slim 而**不是 alpine**：
#   本项目多数依赖带 C 扩展（cryptography / Pillow / SQLAlchemy / psycopg…），
#   实测它们的 wheel 都是 manylinux_2_34（要求 glibc ≥ 2.34），**musl 装不上** ——
#   换 alpine 会整批退回源码编译，镜像又大又慢。
#
# ⚠️ 构建上下文必须是**仓库根**（要同时拿到 backend/ 与 frontend/）：
#      docker build -f deploy/Dockerfile -t ledgerark .
#    用 docker compose 的话见 deploy/docker-compose.yml。
# ==============================================================
FROM python:3.11-slim-bookworm

# PYTHONUNBUFFERED：日志实时刷。容器里日志被缓冲住 = 出问题时什么都看不到。
# LEDGER_HOST：代码默认绑 127.0.0.1（本机开发口径），容器里必须改 0.0.0.0 才出得来。
# LEDGER_CONFIG_PATH：把「读哪个配置」钉在卷里，与 entrypoint 生成的是同一个路径。
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend \
    LEDGER_HOST=0.0.0.0 \
    LEDGER_CONFIG_PATH=/app/config/config.yaml \
    TZ=Asia/Shanghai

# tzdata：slim 镜像默认**不带时区库**。APScheduler 的定时任务
# （定期交易 01:00 / 待办扫描 01:30 / 到期检查每 5 分钟 / 03:00 清理）
# 按本地时区算，缺它只会拿到 UTC —— 时间对不上，且不报错。
#
# APT_MIRROR 只在国内网络需要（默认走官方 deb.debian.org，保持可移植）：
#   docker compose build --build-arg APT_MIRROR=https://mirrors.aliyun.com
# deb.debian.org 从国内拉那个 8.8MB 的 Packages 索引常常几分钟不动。
ARG APT_MIRROR=
RUN if [ -n "$APT_MIRROR" ]; then \
      set -eux; \
      for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        [ -f "$f" ] && sed -i "s|http://deb.debian.org|$APT_MIRROR|g; s|https://deb.debian.org|$APT_MIRROR|g" "$f"; \
      done; \
    fi; \
    apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ---- 依赖层 ----
# 先只拷 requirements.txt：改代码不会击穿这一层，重建只要几秒。
COPY backend/requirements.txt /app/backend/requirements.txt
# 镜像源可换成国内加速站（默认官方源，保持可移植性）：
#   docker compose build --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
#   或在 compose 的 build.args 里写。国内服务器直连 pypi.org 常被墙，必须换源才能构建。
# PIP_TRUSTED_HOST 只有用 **http** 源时才需要（https 源不用）。
ARG PIP_INDEX_URL=https://pypi.org/simple
ARG PIP_TRUSTED_HOST=
RUN pip install --no-cache-dir \
      --index-url "$PIP_INDEX_URL" \
      $(if [ -n "$PIP_TRUSTED_HOST" ]; then echo "--trusted-host $PIP_TRUSTED_HOST"; fi) \
      -r /app/backend/requirements.txt

# ---- 代码层 ----
# backend/alembic/ 必须进来：启动时 `db/migrations.py` 会自动 upgrade head，缺它服务起不来。
# frontend/ 必须进来：serve_static 时前端由本进程托管。
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
# 设置 → 系统信息 →「系统架构」读取的**同源**文档。只带清单内五份，
# 不把整个 docs/ 打进镜像；`.dockerignore` 里先 `!docs/` + `!docs/架构/`
# 放回父目录，再逐份反选（父目录被排除时反选无效）。
COPY docs/架构/前后端架构图.html /app/docs/架构/前后端架构图.html
COPY docs/架构/前端架构.md /app/docs/架构/前端架构.md
COPY docs/架构/后端架构.md /app/docs/架构/后端架构.md
COPY docs/架构/模块化架构.md /app/docs/架构/模块化架构.md
COPY docs/架构/新增模块清单.md /app/docs/架构/新增模块清单.md
COPY deploy/entrypoint.sh /app/deploy/entrypoint.sh
# 配置模板单独放在 /app（不是 /app/config）—— 后者是卷的挂载点，
# 卷一挂上去镜像里的内容就被盖住了。entrypoint 首次启动时从它生成 config.yaml。
COPY config/config.example.yaml /app/config.example.yaml

# 运行时目录（真正持久化靠 compose 的卷）
#
# ⚠️ `/app/releases` 是**版本目录 + current 软链**的存放处（见 deploy/entrypoint.sh
# 与 backend/app/core/selfupdate.py）：应用内一键更新 = 下载 Release 产物包 →
# 解压成 releases/<版本>/ → 原子切 current → execv 原地重启。
# 它必须是**卷**，否则容器重建后版本目录全丢，更新成果归零。
RUN mkdir -p /app/config /app/data/attachments /app/data/avatars \
             /app/data/attachments-cache /app/data/backups /app/releases \
 && chmod +x /app/deploy/entrypoint.sh \
 && useradd --create-home --uid 10001 --shell /usr/sbin/nologin ledgerark \
 && chown -R ledgerark:ledgerark /app

# 非 root 运行。⚠️ **绑定挂载** 仓库根的 data/（compose 里写 ../data）时，
# 宿主机目录要先 `chown 10001:10001`；
# 用 compose 默认的命名卷则不需要（Docker 会把镜像里的属主一起建出来）。
USER ledgerark

EXPOSE 8000

# 版本目录与 current 指针随卷持久化 —— 容器重建不丢已安装的版本，
# 回滚（切软链）也才有意义。
VOLUME ["/app/releases"]

# 健康检查不依赖 curl（slim 里没有），直接打**公开**的 /api/health
# （它在 auth_guard 的公开白名单里，不需要令牌）。
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python3", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status==200 else 1)"]

ENTRYPOINT ["/app/deploy/entrypoint.sh"]
