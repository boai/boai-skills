#!/usr/bin/env bash
# 收集 Git 变更，输出评审所需材料：统计 + 提交 + 文件清单 + 过滤后的 diff
set -euo pipefail

usage() {
  cat <<'EOF'
用法:
  collect_diff.sh [--repo <仓库路径>] [--base <分支>] [--target <分支>] [--max-chars N] [--out <文件>] [--] [路径...]

参数:
  --repo       仓库路径，默认当前目录（可从任意目录运行本脚本）
  --base       基线分支，默认自动探测 origin/HEAD → main → master
  --target     目标分支，默认 HEAD
  --max-chars  diff 最大字符数，默认 60000，超出安全截断
  --out        写入文件，默认输出到 stdout；已存在时需加 --force
  --force      覆盖已存在的 --out 文件
  -h, --help   显示帮助

示例:
  collect_diff.sh --repo /path/to/repo --base main --target feature/login
  collect_diff.sh --repo /path/to/repo --base main --target HEAD -- Sources/
EOF
}

REPO=""
BASE=""
TARGET="HEAD"
MAX_CHARS=60000
OUT=""
FORCE=0
PATHS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) REPO="$2"; shift 2 ;;
    --base) BASE="$2"; shift 2 ;;
    --target) TARGET="$2"; shift 2 ;;
    --max-chars) MAX_CHARS="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; PATHS=("$@"); break ;;
    -*) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    *) PATHS+=("$1"); shift ;;
  esac
done

if [[ -n "$REPO" ]]; then
  if [[ ! -d "$REPO" ]]; then
    echo "错误：仓库路径不存在：$REPO" >&2
    exit 1
  fi
  cd "$REPO"
fi

if [[ -n "$OUT" && -f "$OUT" && $FORCE -eq 0 ]]; then
  echo "错误：输出文件已存在：${OUT}（加 --force 覆盖）" >&2
  exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "错误：当前目录不在 Git 仓库内。请先 cd 到仓库根目录。" >&2
  exit 1
fi

REPO_ROOT=$(git rev-parse --show-toplevel)

if [[ -z "$BASE" ]]; then
  REMOTE_HEAD=$(git symbolic-ref refs/remotes/origin/HEAD --short 2>/dev/null || true)
  REMOTE_HEAD=${REMOTE_HEAD#origin/}
  for candidate in "$REMOTE_HEAD" main master; do
    [[ -n "$candidate" ]] || continue
    if git rev-parse --verify --quiet "$candidate" >/dev/null; then
      BASE="$candidate"
      break
    fi
  done
fi

if [[ -z "$BASE" ]]; then
  echo "错误：无法自动识别基线分支，请用 --base 指定（例如 --base main）。" >&2
  exit 1
fi

if ! git rev-parse --verify --quiet "$TARGET" >/dev/null; then
  echo "错误：目标分支/提交不存在：$TARGET" >&2
  exit 1
fi

# 噪音过滤：锁文件、依赖目录、构建产物、二进制资源
EXCLUDES=(
  ':(exclude,glob)*.lock'
  ':(exclude,glob)Podfile.lock'
  ':(exclude,glob)package-lock.json'
  ':(exclude,glob)yarn.lock'
  ':(exclude,glob)pnpm-lock.yaml'
  ':(exclude,glob)Cargo.lock'
  ':(exclude,glob)Gemfile.lock'
  ':(exclude,glob)*.pbxproj'
  ':(exclude,glob)*.xcworkspacedata'
  ':(exclude,glob)*.xcuserstate'
  ':(exclude,glob)xcuserdata/**'
  ':(exclude,glob)*.min.js'
  ':(exclude,glob)*.min.css'
  ':(exclude,glob)Pods/**'
  ':(exclude,glob)node_modules/**'
  ':(exclude,glob).build/**'
  ':(exclude,glob)build/**'
  ':(exclude,glob)DerivedData/**'
  ':(exclude,glob)*.svg'
  ':(exclude,glob)*.png'
  ':(exclude,glob)*.jpg'
  ':(exclude,glob)*.jpeg'
  ':(exclude,glob)*.gif'
  ':(exclude,glob)*.ico'
  ':(exclude,glob)*.pdf'
  ':(exclude,glob)*.zip'
  ':(exclude,glob)*.mp3'
  ':(exclude,glob)*.mp4'
  ':(exclude,glob)*.mov'
  ':(exclude,glob)*.ttf'
  ':(exclude,glob)*.otf'
  ':(exclude,glob)*.woff'
  ':(exclude,glob)*.woff2'
)

DIFF_TMP="$(mktemp "${TMPDIR:-/tmp}/collect-diff.XXXXXX")"
IDX_TMP="$(mktemp "${TMPDIR:-/tmp}/collect-diff-idx.XXXXXX")"
trap 'rm -f "$DIFF_TMP" "$IDX_TMP"' EXIT

# 用一次 `git diff --raw --numstat` 同时拿到文件状态与增删行数，
# 从它重建 shortstat / name-status，避免对同一范围重复跑 git diff。
shortstat_of() {
  awk -F'\t' '
    $0 !~ /^:/ {
      files++; if ($1 != "-") ins += $1; if ($2 != "-") del += $2
    }
    END {
      if (files > 0) {
        printf " %d file%s changed", files, (files == 1 ? "" : "s")
        if (ins > 0) printf ", %d insertion%s(+)", ins, (ins == 1 ? "" : "s")
        if (del > 0) printf ", %d deletion%s(-)", del, (del == 1 ? "" : "s")
        if (ins == 0 && del == 0) printf ", 0 insertions(+), 0 deletions(-)"
        printf "\n"
      }
    }' "$1"
}
name_status_of() {
  awk -F'\t' -v OFS='\t' '/^:/ { n = split($1, a, " "); $1 = a[n]; print }' "$1"
}

EMIT() {
  git diff --raw --numstat "$BASE...$TARGET" -- ${PATHS[@]+"${PATHS[@]}"} "${EXCLUDES[@]}" > "$IDX_TMP" 2>/dev/null || true
  echo "== 仓库 =="
  echo "$REPO_ROOT"
  echo
  echo "== 范围 =="
  echo "$BASE...$TARGET"
  echo
  echo "== 变更统计 =="
  shortstat_of "$IDX_TMP"
  echo
  echo "== 提交列表 =="
  git log --no-merges --pretty=format:'%h | %an | %ad | %s' --date=short "$BASE..$TARGET" -- ${PATHS[@]+"${PATHS[@]}"} 2>/dev/null | head -200 || true
  echo
  echo
  echo "== 变更文件 =="
  name_status_of "$IDX_TMP"
  echo
  echo "== Diff =="

  # 流式写入临时文件，避免把整个 diff 读进 shell 变量（大仓库会耗尽内存）
  if ! git diff "$BASE...$TARGET" -- ${PATHS[@]+"${PATHS[@]}"} "${EXCLUDES[@]}" > "$DIFF_TMP" 2>/dev/null; then
    echo "（git diff 执行失败，请检查分支范围）"
    return 0
  fi

  if ! grep -q '[^[:space:]]' "$DIFF_TMP"; then
    echo "（空 diff：该范围没有可评审的改动，或全部被过滤）"
    return 0
  fi

  DIFF_BYTES=$(wc -c < "$DIFF_TMP" | tr -d ' ')
  if (( DIFF_BYTES > MAX_CHARS )); then
    echo "> ⚠️ 完整 diff 共 ${DIFF_BYTES} 字节，以下为前 ${MAX_CHARS} 字符；报告需注明未覆盖部分。"
    python3 - "$DIFF_TMP" "$MAX_CHARS" <<'PY'
import sys
path, limit = sys.argv[1], int(sys.argv[2])
with open(path, "rb") as fh:
    data = fh.read(limit * 4)  # UTF-8 单字符最多 4 字节，控制内存上限
sys.stdout.write(data.decode("utf-8", errors="ignore")[:limit])
PY
    echo
    echo "...（已截断）"
  else
    cat "$DIFF_TMP"
  fi
}

if [[ -n "$OUT" ]]; then
  EMIT > "$OUT"
  echo "已写入: $OUT" >&2
else
  EMIT
fi
