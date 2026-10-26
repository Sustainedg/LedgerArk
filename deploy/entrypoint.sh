#!/bin/sh
# ==============================================================
# LedgerArk · 容器入口
# --------------------------------------------------------------
# 只做三件「必须在起服务之前」的事，然后 exec 交棒给 run.py：
#   1) 备好运行时目录（卷是空的 / 属主不对时的第一道防线）；
#   2) 首次启动时从模板生成 config.yaml（**含随机 JWT 密钥**）；
#   3) 校验配置文件可读，起不来时给出人话原因。
#
# ⚠️ 必须用 exec：run.py 起的是 uvicorn，它得是 **PID 1** 才收得到
#     docker stop 的 SIGTERM。隔一层 shell 的话停止会退化成等超时被 SIGKILL，
#     SQLite 的 WAL 来不及收尾（正常情况下 WAL 能自恢复，但没必要冒这个险）。
# ==============================================================
set -eu

# 按脚本自身位置推应用根目录（镜像里是 /app，本地跑就是本仓库根）——
# 这样同一份脚本既能进镜像，也能在宿主机上直接验证，不写死绝对路径。
APP_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

# 容器里由 Dockerfile 的 ENV 给值；在宿主机上验证时手动 export 即可。
CONFIG="${LEDGER_CONFIG_PATH:-/app/config/config.yaml}"
DATA_DIR="$APP_ROOT/data"
TEMPLATE="$APP_ROOT/config.example.yaml"
RUN_PY="$APP_ROOT/backend/run.py"

# ---- 1. 运行时目录 ----
# 命名卷首次创建时是空的；绑定挂载则可能是任何属主。这里只补目录，
# 属主问题见 deploy/README.md（非 root 运行，绑定挂载需 chown 10001:10001）。
mkdir -p "$DATA_DIR/attachments" \
         "$DATA_DIR/avatars" \
         "$DATA_DIR/attachments-cache" \
         "$DATA_DIR/backups" \
         "$(dirname "$CONFIG")"

# ---- 2. 首次启动：从模板生成 config.yaml ----
if [ ! -f "$CONFIG" ]; then
    if [ -f "$TEMPLATE" ]; then
        cp "$TEMPLATE" "$CONFIG"

        # 随机密钥。**只在这一次生成**，之后随卷持久化 ——
        # 每次启动都换会让所有登录令牌失效（用户表现为「总被踢下线」）。
        # 用 python 而不是 openssl：镜像里本来就有 python，少一个依赖。
        SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
        sed -i "s|^\( *secret: *\)change-me-in-production *#*.*$|\1$SECRET|" "$CONFIG"

        echo "[entrypoint] 已由 config.example.yaml 生成 $CONFIG（JWT 密钥随机生成并随卷持久化）"
        echo "[entrypoint] 想用固定密钥 / 改端口 / 换数据库，编辑该文件后重启容器即可。"
    else
        echo "[entrypoint] ✗ 模板不存在：$TEMPLATE，且 $CONFIG 也没有。" >&2
        echo "[entrypoint]   镜像构建异常，请重新构建。" >&2
        exit 1
    fi
fi

if [ ! -r "$CONFIG" ]; then
    echo "[entrypoint] ✗ 配置文件不可读：$CONFIG" >&2
    echo "[entrypoint]   绑定挂载时注意属主 —— 容器内进程以 uid 10001 运行。" >&2
    exit 1
fi

# ---- 3. 交棒 ----
# 显式 --host 0.0.0.0：模板里写的是 127.0.0.1（本机开发口径），
# 容器里必须绑 0.0.0.0 才出得来。环境变量 LEDGER_HOST 也能覆盖，
# 但写在命令行上更不会被人顺手删掉。
exec python3 "$RUN_PY" --host 0.0.0.0 "$@"
