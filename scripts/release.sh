#!/usr/bin/env bash
# ==============================================================
# LedgerArk · 打包发布
# --------------------------------------------------------------
# 产物名固定 ledgerark.tar.gz，随 Release 附 ledgerark.tar.gz.sha256；
# 「设置 → 系统设置 → 系统信息 → 检查更新」就吃这两个文件。
#
# 用法：
#   bash scripts/release.sh              # 版本号取自 backend/app/core/version.py 的 VERSION
#   bash scripts/release.sh v0.06        # 显式指定 tag（须与 VERSION 一致）
#
# 前置：
#   · 工作区干净（避免把半成品发出去）
#   · 有发布凭据：环境变量 GITHUB_TOKEN（或 GH_TOKEN），公开仓库的**读取**
#     不需要凭据，但**创建 Release 需要**
#
# ⚠️ 为什么不用 gh CLI：本机不保证装了 gh，而这个脚本是发版链路上
#    唯一的一环 —— 多一个外部依赖就多一个「换台机器就发不了」的理由。
#    GitHub REST API 用 curl 就能调，零依赖。
# ==============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ---- 版本号：唯一来源是 backend/app/core/version.py ----
VERSION_FILE="backend/app/core/version.py"
APP_VERSION="$(grep -oP '(?<=^VERSION = ")[^"]+' "$VERSION_FILE" || true)"
if [ -z "$APP_VERSION" ]; then
  echo "✗ 读不到 VERSION（$VERSION_FILE）" >&2
  exit 1
fi
# VERSION 是「0.06」这种不带前缀的写法，tag 用小写 v 前缀（GitHub 惯例）。
TAG="${1:-v${APP_VERSION}}"
if [ "$TAG" != "v${APP_VERSION}" ]; then
  echo "✗ tag $TAG 与 VERSION $APP_VERSION 不一致：先改 $VERSION_FILE 再发版" >&2
  exit 1
fi

# ---- 凭据：创建 Release 必须有（公开仓库读取不需要）----
TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
REPO="${LEDGER_UPDATE_REPO:-Sustainedg/LedgerArk}"
if [ -z "$TOKEN" ]; then
  echo "✗ 没有发布凭据：请设置 GITHUB_TOKEN 环境变量" >&2
  exit 1
fi

# ---- 工作区必须干净（已提交的内容才构成一个版本）----
if [ -n "$(git status --porcelain)" ]; then
  echo "✗ 工作区不干净：先提交再发版" >&2
  git status --short >&2
  exit 1
fi

# ---- tag 必须存在且指向当前 HEAD ----
if ! git rev-parse "$TAG" >/dev/null 2>&1; then
  echo "→ 本地没有 tag $TAG，在 HEAD 上创建"
  git tag "$TAG"
fi
if ! git rev-parse "$TAG" >/dev/null 2>&1; then
  echo "✗ tag 创建失败" >&2
  exit 1
fi

echo "→ 发布 $TAG（对应 VERSION $APP_VERSION，仓库 $REPO）"

# ---- 打包 ----
# ⚠️ **不打 data/ 与 config/ 真实配置**：数据在卷里，配置由 entrypoint 首启生成，
#    打进包里会把某个部署的私人配置散播出去。config/config.example.yaml 是模板，要带。
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
OUT="$STAGE/ledgerark.tar.gz"

echo "→ 打包 → $OUT"
tar -czf "$OUT" \
  --exclude='backend/__pycache__' \
  --exclude='backend/.pytest_cache' \
  --exclude='backend/.venv' \
  --exclude='frontend/node_modules' \
  --exclude='data' \
  --exclude='releases' \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  backend/app backend/requirements.txt backend/alembic.ini backend/alembic backend/run.py \
  frontend \
  config/config.example.yaml \
  docs/架构/前后端架构图.html docs/架构/前端架构.md docs/架构/后端架构.md \
  docs/架构/模块化架构.md docs/架构/新增模块清单.md \
  deploy/entrypoint.sh deploy/Dockerfile deploy/docker-compose.yml

SHA256="$(sha256sum "$OUT" | cut -d' ' -f1)"
echo "$SHA256" > "$OUT.sha256"
echo "→ sha256: $SHA256"

# ---- 创建 / 覆盖 Release ----
# Release 正文里的 sha256 行是更新器的**第二校验来源**（第一是 .sha256 资产）。
NOTES="$(mktemp)"
{
  echo "LedgerArk $APP_VERSION"
  echo ""
  echo "sha256: $SHA256"
  echo ""
  echo "（版本说明见应用内「版本历史」页）"
} > "$NOTES"

API="https://api.github.com/repos/$REPO"
AUTH=(-H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json")
HEAD_SHA="$(git rev-parse HEAD)"

# Release 正文载荷。`target_commitish` 必须显式给 HEAD
# —— 否则「tag 不存在时 GitHub 会按默认分支 HEAD 建 tag」，
# 在分支上发版时会把 release 指到旧提交（代码与产物对不上）。
PAYLOAD="$(python3 - "$TAG" "$APP_VERSION" "$NOTES" "$HEAD_SHA" << 'PY'
import json, sys
tag, version, notes_path, sha = sys.argv[1:5]
print(json.dumps({
    "tag_name": tag,
    "name": f"V{version}",
    "body": open(notes_path, encoding="utf-8").read(),
    "draft": False,
    "prerelease": False,
    "target_commitish": sha,
}, ensure_ascii=False))
PY
)"

echo "→ 上传产物到 Release $TAG"
# 先探测 Release 是否已存在。
# ⚠️ 不能用 `curl --fail` 的输出判断「不存在」：404 的响应体是一段 JSON
#    （`{"message":"Not Found",...}`），它是**非空**的，会骗过 `[ -z ]` 判断。
#    所以看 HTTP 状态码，不看响应体。
HTTP_CODE="$(curl -sS "${AUTH[@]}" -o "$STAGE/release.json" -w '%{http_code}' \
  "$API/releases/tags/$TAG" || true)"

if [ "$HTTP_CODE" = "200" ]; then
  # ⚠️ 更新已有 Release 用 **release id**（`PATCH /releases/{id}`）——
  #    按 tag 的 `/releases/tags/{tag}` 只支持读（GET），PATCH 会 404。
  RELEASE_ID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$STAGE/release.json")"
  echo "→ Release $TAG 已存在（id=$RELEASE_ID），更新说明"
  curl -sS --fail-with-body "${AUTH[@]}" -X PATCH "$API/releases/$RELEASE_ID" \
    -d "$PAYLOAD" -o "$STAGE/release.json"
else
  echo "→ Release $TAG 不存在，创建（target=$HEAD_SHA）"
  curl -sS --fail-with-body "${AUTH[@]}" -X POST "$API/releases" \
    -d "$PAYLOAD" -o "$STAGE/release.json"
fi
RELEASE_JSON="$(cat "$STAGE/release.json")"

UPLOAD_URL="$(printf '%s' "$RELEASE_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["upload_url"])')"
# upload_url 形如 .../repos/{owner}/{repo}/releases/{id}/assets{?name,label}
UPLOAD_BASE="${UPLOAD_URL%%\{*\}}"

for FILE in "$OUT" "$OUT.sha256"; do
  NAME="$(basename "$FILE")"
  # 同名资产要先删（GitHub 不允许重名），再传
  ASSET_ID="$(printf '%s' "$RELEASE_JSON" | python3 -c "
import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    sys.exit(0)
for a in d.get('assets',[]):
    if a.get('name')==sys.argv[1]:
        print(a['id']); break
" "$NAME")"
  if [ -n "$ASSET_ID" ]; then
    echo "  → 删除同名旧资产 $NAME"
    # ⚠️ 删除资产走 api.github.com 的 /releases/assets/{id}，
    #    不是 upload_url 那个 uploads.github.com 域名（在那边 DELETE 会 404）。
    curl -sS --fail-with-body "${AUTH[@]}" -X DELETE "$API/releases/assets/$ASSET_ID" >/dev/null
  fi
  echo "  → 上传 $NAME"
  curl -sS --fail-with-body "${AUTH[@]}" \
    -X POST "$UPLOAD_BASE?name=$NAME" \
    -H "Content-Type: application/octet-stream" \
    --data-binary "@$FILE" >/dev/null
done

echo "✓ 发布完成：$TAG"
echo "  部署端在「设置 → 系统设置 → 系统信息 → 检查更新」即可看到并一键更新。"
