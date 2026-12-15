#!/bin/sh
# ==============================================================
# LedgerArk · 容器入口
# --------------------------------------------------------------
# 职责（比旧版多一件）：
#   1) 备好运行时目录（卷是空的 / 属主不对时的第一道防线）；
#   2) 首次启动时从模板生成 config.yaml（**含随机 JWT 密钥**）；
#   3) **准备 releases/ 版本目录**：确保 `current` 指向一个完整可跑的版本；
#   4) 校验配置文件可读，起不来时给出人话原因。
#
# 目录约定（与 app/core/selfupdate.py 的托管模式一致）：
#   /app/releases/<Vx.y>/   各版本目录（backend/ + frontend/ + …）
#   /app/releases/current   软链 → 正在运行的版本目录
#   /app/data               数据目录（账本库 + 附件），独立卷
#   /app/config             配置目录，独立卷
#
# ⚠️ `current` 软链是**应用内一键更新**的地基：更新 = 下载新 Release 产物包
#    → 解压成 releases/<新版本>/ → 原子切软链 → execv 原地重启（同 PID）。
#    没有这个结构，界面里的更新按钮就只能提示「请用 git 更新」。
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
CONFIG="${LEDGER_CONFIG_PATH:-$APP_ROOT/config/config.yaml}"
DATA_DIR="$APP_ROOT/data"
RELEASES="$APP_ROOT/releases"
TEMPLATE="$APP_ROOT/config/config.example.yaml"
REPO_SLUG="${LEDGER_UPDATE_REPO:-Sustainedg/LedgerArk}"

#: 一个版本目录算「完整」的标志文件（与 selfupdate.py 的 PAYLOAD_MARKERS 一致）
PAYLOAD_MARKERS="backend/app/main.py backend/app/core/version.py frontend/index.html"

log() { echo "[entrypoint] $*"; }
die() { echo "[entrypoint] ✗ $*" >&2; exit 1; }

# ---- 1. 运行时目录 ----
# 命名卷首次创建时是空的；绑定挂载则可能是任何属主。这里只补目录，
# 属主问题见 deploy/README.md（非 root 运行，绑定挂载需 chown 10001:10001）。
mkdir -p "$DATA_DIR/attachments" \
         "$DATA_DIR/avatars" \
         "$DATA_DIR/attachments-cache" \
         "$DATA_DIR/backups" \
         "$RELEASES" \
         "$(dirname "$CONFIG")"

# 上次被强杀（EXIT trap 没来得及跑）留下的安装临时目录
rm -rf "$RELEASES"/.install.* "$RELEASES"/.bundled.* 2>/dev/null || true

# ---- 2. 首次启动：从模板生成 config.yaml ----
if [ ! -f "$CONFIG" ]; then
    if [ -f "$TEMPLATE" ]; then
        cp "$TEMPLATE" "$CONFIG"

        # 随机密钥。**只在这一次生成**，之后随卷持久化 ——
        # 每次启动都换会让所有登录令牌失效（用户表现为「总被踢下线」）。
        # 用 python 而不是 openssl：镜像里本来就有 python，少一个依赖。
        SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
        sed -i "s|^\( *secret: *\)change-me-in-production *#*.*$|\1$SECRET|" "$CONFIG"

        log "已由 config.example.yaml 生成 $CONFIG（JWT 密钥随机生成并随卷持久化）"
        log "想用固定密钥 / 改端口 / 换数据库，编辑该文件后重启容器即可。"
    else
        die "模板不存在：$TEMPLATE，且 $CONFIG 也没有。镜像构建异常，请重新构建。"
    fi
fi

if [ ! -r "$CONFIG" ]; then
    die "配置文件不可读：$CONFIG（绑定挂载时注意属主 —— 容器内进程以 uid 10001 运行）"
fi

# ---- 3. 准备 releases/ 的 current 指针 ----

#: 某个版本目录是否完整（标志文件齐全）
payload_complete() {
    dir="$1"
    [ -d "$dir" ] || return 1
    for marker in $PAYLOAD_MARKERS; do
        [ -f "$dir/$marker" ] || return 1
    done
    return 0
}

#: 版本号 → 可比较的定长键（各段补零到 3 位，用 `sort -n` 比）
#: ⚠️ **不能直接比字符串**：`"0.1.9" < "0.1.10"` 在字典序下是**错的**
#:    （比的是字符 '9' 与 '1'）—— 那样会选中 V0.1.9 而不是 V0.1.10。
version_key() {
    v="$(printf '%s' "$1" | sed 's/[^0-9.]//g')"
    printf '%s\n' "$v" | awk -F. '{ printf "%03d%03d%03d\n", $1+0, $2+0, $3+0 }'
}

#: 选出 releases/ 里版本号最高的完整目录
pick_latest_dir() {
    best=""
    best_key=""
    for d in "$RELEASES"/V*; do
        [ -d "$d" ] || continue
        payload_complete "$d" || continue
        key="$(version_key "$(basename "$d")")"
        if [ -z "$best_key" ] || [ "$key" -gt "$best_key" ]; then
            best="$d"; best_key="$key"
        fi
    done
    [ -n "$best" ] && echo "$best"
}

#: 从镜像自带代码装一个兜底版本（网络不可达 / 没有 Release 时）
#: 镜像里代码烤在 /app（Dockerfile COPY 的位置）⇒ 把它复制进 releases/<版本>/。
install_bundled() {
    version="V$(grep -oE '[0-9]+(\.[0-9]+)*' "$APP_ROOT/backend/app/core/version.py" 2>/dev/null | head -1 || echo '0.0')"
    stage="$RELEASES/.bundled.$$"
    mkdir -p "$stage"
    # 复制镜像里烤进去的代码（APP_ROOT 就是镜像的 /app）
    for item in backend frontend deploy; do
        [ -e "$APP_ROOT/$item" ] && cp -a "$APP_ROOT/$item" "$stage/"
    done
    [ -f "$APP_ROOT/config.example.yaml" ] && cp -a "$APP_ROOT/config.example.yaml" "$stage/"
    if ! payload_complete "$stage"; then
        rm -rf "$stage"
        die "$1，且镜像没有完整的自带代码兜底。离线部署请先手动把版本目录放进 $RELEASES 再启动。"
    fi
    rm -rf "$RELEASES/$version"
    mv "$stage" "$RELEASES/$version"
    ln -sfn "$RELEASES/$version" "$RELEASES/current"
    log "已用镜像自带代码建立兜底版本 $version"
}

#: 安全解压：约束与 app/core/selfupdate.py::_safe_extract 同一套基线。
#: 拒绝绝对路径 / 父级穿越 / 符号链接 / 设备文件，限制文件数与解压体积。
#: 退出码：0 成功；65 包内容不安全；66 不是有效 tar.gz；67 超出数量 / 体积上限。
safe_extract() {
    archive="$1"; dest="$2"
    python3 -I - "$archive" "$dest" <<'PY'
import os
import sys
import tarfile

UNSAFE, BAD, TOO_MANY = 65, 66, 67
MAX_FILES = 20_000
MAX_BYTES = 512 * 1024 * 1024

archive, dest = sys.argv[1], sys.argv[2]
root = os.path.realpath(dest)
count = 0
total = 0

try:
    tf = tarfile.open(archive, mode="r:gz")
except (tarfile.TarError, OSError):
    print("下载到的不是有效的 tar.gz 更新包", file=sys.stderr)
    sys.exit(BAD)

with tf:
    for member in tf.getmembers():
        parts = [p for p in member.name.replace("\\", "/").split("/") if p not in ("", ".")]
        if not parts or ".." in parts or member.name.startswith(("/", "\\")):
            print(f"更新包内路径不安全：{member.name}", file=sys.stderr)
            sys.exit(UNSAFE)
        if member.issym() or member.islnk():
            print(f"更新包内含符号链接：{member.name}", file=sys.stderr)
            sys.exit(UNSAFE)
        if not (member.isfile() or member.isdir()):
            print(f"更新包内含不支持的条目：{member.name}", file=sys.stderr)
            sys.exit(UNSAFE)
        target = os.path.realpath(os.path.join(root, *parts))
        if target != root and not target.startswith(root + os.sep):
            print(f"更新包内路径不安全：{member.name}", file=sys.stderr)
            sys.exit(UNSAFE)
        if member.isdir():
            os.makedirs(target, exist_ok=True)
            continue
        count += 1
        total += member.size
        if count > MAX_FILES:
            print("更新包内文件过多，已拒绝安装", file=sys.stderr)
            sys.exit(TOO_MANY)
        if total > MAX_BYTES:
            print("更新包解压后体积过大，已拒绝安装", file=sys.stderr)
            sys.exit(TOO_MANY)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        source = tf.extractfile(member)
        if source is None:
            print(f"更新包内条目无法读取：{member.name}", file=sys.stderr)
            sys.exit(BAD)
        with source, open(target, "wb") as out:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
PY
}

#: 取产物包的 SHA256（与 selfupdate 的「双来源」同口径）：
#: 先看 `.sha256` 资产，没有再解析 Release 正文的 `sha256: <hex>` 行。
#: 取不到时输出空串 —— 调用方据此跳过校验（与 selfupdate 的「无校验值则跳过」一致）。
expected_sha256() {
    meta="$1"; asset_url="$2"; tmp="$3"
    if curl $curl_args --max-time 60 --output "$tmp/ledgerark.tar.gz.sha256" "${asset_url}.sha256" 2>/dev/null; then
        sha="$(grep -oE '[0-9a-fA-F]{64}' "$tmp/ledgerark.tar.gz.sha256" | head -1 || true)"
        if [ -n "$sha" ]; then printf '%s' "$sha" | tr 'A-F' 'a-f'; return 0; fi
    fi
    printf '%s' "$meta" | grep -oE 'sha256[[:space:]]*[:：][[:space:]]*[0-9a-fA-F]{64}' | head -1 | grep -oE '[0-9a-fA-F]{64}' | tr 'A-F' 'a-f' || true
}

#: 从 GitHub 下载最新 Release 装进 releases/
install_latest_release() {
    log "从 GitHub 下载最新 Release（$REPO_SLUG）"
    api="https://api.github.com/repos/$REPO_SLUG/releases/latest"
    # 代理：容器内访问 GitHub 常需要。优先显式 HTTP(S)_PROXY，其次 CODA 风格的安装期代理。
    proxy="${HTTPS_PROXY:-${HTTP_PROXY:-}}"
    curl_args="--silent --show-error --fail --location --max-time 60"
    [ -n "$proxy" ] && curl_args="$curl_args --proxy $proxy"

    meta="$(curl $curl_args -H 'Accept: application/vnd.github+json' "$api" 2>/dev/null)" \
        || { install_bundled "GitHub 不可达（$api）"; return; }
    tag="$(printf '%s' "$meta" | grep -oE '"tag_name": *"[^"]+"' | head -1 | cut -d'"' -f4)"
    asset_url="$(printf '%s' "$meta" | grep -oE '"browser_download_url": *"[^"]*ledgerark\.tar\.gz"' | head -1 | cut -d'"' -f4)"
    if [ -z "$tag" ] || [ -z "$asset_url" ]; then
        install_bundled "最新 Release（${tag:-未知版本}）没有 ledgerark.tar.gz 产物"
        return
    fi
    version="V${tag#v}"; version="V${version#V}"

    tmp="$(mktemp -d)"
    if ! curl $curl_args --max-time 600 --output "$tmp/ledgerark.tar.gz" "$asset_url"; then
        rm -rf "$tmp"
        install_bundled "下载产物包失败"
        return
    fi

    # SHA256 校验：有校验值就必须匹配；校验失败是安全信号 ——
    # 宁可起不来，也不拿一个来路不明的包装上去。
    expected="$(expected_sha256 "$meta" "$asset_url" "$tmp")"
    if [ -n "$expected" ]; then
        actual="$(sha256sum "$tmp/ledgerark.tar.gz" | cut -d' ' -f1)"
        if [ "$actual" != "$expected" ]; then
            rm -rf "$tmp"
            die "产物包 sha256 校验失败（期望 $(printf %.12s "$expected")…，实际 $(printf %.12s "$actual")…），拒绝安装"
        fi
        log "sha256 校验通过"
    else
        log "⚠ 未取到 .sha256 校验值，跳过校验"
    fi

    stage="$RELEASES/.install.$$"
    mkdir -p "$stage"
    rc=0
    safe_extract "$tmp/ledgerark.tar.gz" "$stage" || rc=$?
    case "$rc" in
        0) ;;
        65|67) rm -rf "$tmp" "$stage"; die "产物包未通过安全校验（见上一行），拒绝安装" ;;
        *) rm -rf "$tmp" "$stage"; install_bundled "产物包解压失败"; return ;;
    esac
    rm -rf "$tmp"
    if ! payload_complete "$stage"; then
        rm -rf "$stage"
        install_bundled "产物包内容不完整"
        return
    fi
    rm -rf "$RELEASES/$version"
    mv "$stage" "$RELEASES/$version"
    ln -sfn "$RELEASES/$version" "$RELEASES/current"
    log "已安装 $version → current"
}

# current 指向的版本必须完整（半截解包 / 文件被删时重新选择）
if [ -e "$RELEASES/current" ] && ! payload_complete "$RELEASES/current"; then
    log "current 指向的版本不完整，重新选择"
    rm -f "$RELEASES/current"
fi

if [ ! -e "$RELEASES/current" ] || [ ! -d "$RELEASES/current/" ]; then
    if TARGET="$(pick_latest_dir)"; then
        ln -sfn "$TARGET" "$RELEASES/current"
        log "current → $(basename "$TARGET")"
    else
        # releases/ 是空的：优先从 GitHub 装最新版本，装不上才用镜像自带代码兜底
        install_latest_release
    fi
fi

# ---- 4. 交棒 ----
# `LEDGER_APP_ROOT`：配置里相对路径（`../data/ledger.db` 等）的解析基准。
# 托管模式下代码在 `releases/<版本>/backend`，没有它会解析到**版本目录里**的
# `data/`（一个空库）—— 现有账本会「消失」且不报错。见 core/config.py::relative_base()。
export LEDGER_APP_ROOT="$APP_ROOT"

# 从 current（= 版本目录）启动，代码与 updates 机制看到的是同一份。
RUN_DIR="$RELEASES/current"
[ -d "$RUN_DIR" ] || RUN_DIR="$APP_ROOT"

# 显式 --host 0.0.0.0：模板里写的是 127.0.0.1（本机开发口径），
# 容器里必须绑 0.0.0.0 才出得来。环境变量 LEDGER_HOST 也能覆盖，
# 但写在命令行上更不会被人顺手删掉。
cd "$RUN_DIR/backend"
exec python3 "$RUN_DIR/backend/run.py" --host 0.0.0.0 "$@"
