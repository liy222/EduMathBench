#!/usr/bin/env bash
set -euo pipefail

repo="$(cd -- "$(dirname -- "$0")/.." && pwd)"
if [ -x "$repo/.venv/bin/python" ]; then
    python="$repo/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    python=python3
else
    echo '找不到 Python。请安装 Python 3.12 后重新打开终端。' >&2
    exit 1
fi
export PYTHONUTF8=1
exec "$python" "$repo/scripts/local_teammate_run.py" "$@"
