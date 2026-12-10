#!/usr/bin/env bash
# Usage: bash serving_ab.sh /path/to/GLM-4.7-Flash /path/to/results [baseline|candidate ...]
set -euo pipefail
model=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
here=$(cd "$(dirname "$0")" && pwd)
shift 2
if [[ $# == 0 ]]; then set -- baseline candidate; fi
port=${KDA_MLA_PORT:-30000}
pid=""
stop_server() {
    if [[ -n "$pid" ]]; then
        kill -TERM -- "-$pid" 2>/dev/null || true
        for ((t=0; t<20; t++)); do
            if ! kill -0 -- "-$pid" 2>/dev/null; then break; fi
            sleep 1
        done
        kill -KILL -- "-$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        pid=""
    fi
}
trap stop_server EXIT
for arm in "$@"; do
    case "$arm" in baseline|candidate) ;; *) exit 2 ;; esac
    setsid env PYTHONPATH="$here/server_hook${PYTHONPATH:+:$PYTHONPATH}" KDA_MLA_ARM="$arm" \
        python -m sglang.launch_server --model-path "$model" --tp-size 1 \
        --attention-backend triton --mem-fraction-static 0.62 --disable-radix-cache \
        --cuda-graph-bs-decode 1 2 4 8 16 --max-running-requests 16 --context-length 4096 \
        --host 127.0.0.1 --port "$port" >"$out/server-$arm.log" 2>&1 &
    pid=$!
    for ((t=0; t<600; t++)); do
        if ! kill -0 "$pid" 2>/dev/null; then tail -60 "$out/server-$arm.log"; exit 1; fi
        if curl -fsS --max-time 2 "http://127.0.0.1:$port/health" >/dev/null 2>&1; then break; fi
        sleep 2
    done
    python "$here/serving.py" "$out/$arm.json" --base-url "http://127.0.0.1:$port"
    grep -oE "KDA_MLA arm=$arm eligible=True q=\([0-9, ]+\)" "$out/server-$arm.log" > "$out/dispatch-$arm.txt"
    stop_server
done
