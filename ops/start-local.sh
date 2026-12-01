#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"

instance=${1:-fintech-showcase-mfund-2026:us-east1:mfund-instance}
proxy_port=${2:-5434}
if [[ ! $proxy_port =~ ^[0-9]{1,5}$ ]] || (( 10#$proxy_port < 1024 || 10#$proxy_port > 65535 )); then
    echo 'Usage: ./ops/start-local.sh [PROJECT:REGION:INSTANCE] [PROXY_PORT]' >&2
    exit 2
fi

for command in cloud-sql-proxy npm nc curl; do
    command -v "$command" >/dev/null || { echo "Missing command: $command" >&2; exit 1; }
done
if [[ ! -x .venv/bin/python || ! -f .env ]]; then
    echo 'Set up .venv and the repository .env first. See docs/LOCAL_SETUP.md.' >&2
    exit 1
fi
for port in "$proxy_port" 8000 5173; do
    if nc -z 127.0.0.1 "$port"; then
        echo "Port $port is already in use. Stop the existing listener before starting the demo." >&2
        exit 1
    fi
done

if [[ ! -x frontend/node_modules/.bin/vite ]]; then
    npm --prefix frontend ci
fi

pids=()
cleanup() {
    if (( ${#pids[@]} )); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_ready() {
    local service=$1 pid=$2 attempt
    shift 2
    for ((attempt=0; attempt<30; attempt++)); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$service exited during startup. See the logs above." >&2
            return 1
        fi
        if "$@" >/dev/null 2>&1; then
            return
        fi
        sleep 1
    done
    echo "$service did not become ready. See the logs above." >&2
    return 1
}

cloud-sql-proxy --address 127.0.0.1 --port "$proxy_port" "$instance" &
pids+=("$!")
wait_ready 'Cloud SQL proxy' "$!" nc -z 127.0.0.1 "$proxy_port"

.venv/bin/python -m uvicorn api:app --app-dir python-brain --host 127.0.0.1 --port 8000 &
pids+=("$!")
wait_ready 'Monroe API' "$!" curl -fsS --max-time 1 http://127.0.0.1:8000/health

(cd frontend && exec ./node_modules/.bin/vite --host 127.0.0.1 --port 5173 --strictPort) &
pids+=("$!")
wait_ready 'Vite' "$!" curl -fsS --max-time 1 http://127.0.0.1:5173/

echo 'Open http://127.0.0.1:5173. Press Ctrl+C to stop all three services.'
while true; do
    for pid in "${pids[@]}"; do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo 'A service exited. See the logs above.' >&2
            exit 1
        fi
    done
    sleep 1
done
