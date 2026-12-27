#!/usr/bin/env bash
set -eu
export OMP_NUM_THREADS=1
: "${MOOCCUBEX_DATABASE_URL:?Set the Supabase session pooler URL before deploying}"
export MOOCCUBEX_API_URL=http://127.0.0.1:8000
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
api=$!
ui=""
trap 'kill "$api" $ui 2>/dev/null || true' EXIT
for attempt in {1..90}; do
    kill -0 "$api"
    if curl -fsS "$MOOCCUBEX_API_URL/health" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
curl -fsS "$MOOCCUBEX_API_URL/health"
python -m streamlit run frontend/streamlit_app.py --server.address 0.0.0.0 --server.port "$PORT" --server.headless true --server.fileWatcherType none --browser.gatherUsageStats false &
ui=$!
wait -n
exit 1
