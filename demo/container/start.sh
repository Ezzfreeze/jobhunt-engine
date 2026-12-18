#!/bin/sh
# Container entrypoint: fresh fictional demo data, dashboard on loopback, read-only guard on :8080.
set -eu

export HOME=/home/demo
export PATH=/usr/local/bin:/usr/bin:/bin
export LEGWORK_HOME=/tmp/legwork-demo
APP_PORT=8090
GUARD_PORT=8080

# Start clean on every container start. LEGWORK_HOME is a fixed, dedicated demo path and
# `legwork demo` seeds it with made-up data only.
rm -rf -- "$LEGWORK_HOME"
mkdir -p -- "$LEGWORK_HOME"

# env -i: an explicit allowlist, so no secret, API key or platform variable can reach the app
# (no AI provider can switch on, whatever the host environment holds).
run_app() {
    env -i HOME="$HOME" PATH="$PATH" LEGWORK_HOME="$LEGWORK_HOME" PYTHONUNBUFFERED=1 \
        LANG=C.UTF-8 LC_ALL=C.UTF-8 LEGWORK_AUTO_PREP=0 "$@"
}

run_app legwork demo --no-serve --no-browser --home "$LEGWORK_HOME"

# --no-dispatch: read-only dashboard, no task hand-off, no IMAP poller, no AI sweeps.
# --no-chat:     no Ask AI panel. Bound to 127.0.0.1 only; the guard is the public surface.
run_app legwork serve --host 127.0.0.1 --port "$APP_PORT" --no-browser --no-dispatch --no-chat \
    >/tmp/legwork-app.log 2>&1 &
app_pid=$!
cleanup() {
    kill "$app_pid" 2>/dev/null || true
    wait "$app_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

attempt=0
until python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$APP_PORT/favicon.svg', timeout=1).close()" 2>/dev/null; do
    attempt=$((attempt + 1))
    if ! kill -0 "$app_pid" 2>/dev/null || [ "$attempt" -ge 120 ]; then
        echo "ERROR: Legwork dashboard did not start on 127.0.0.1:$APP_PORT." >&2
        tail -n 50 /tmp/legwork-app.log >&2 2>/dev/null || true
        exit 1
    fi
    sleep 0.5
done

echo "Legwork dashboard ready; starting the read-only guard on :$GUARD_PORT."
# Not exec: keep this shell as PID 1's parent so the trap stops the dashboard too.
env -i HOME="$HOME" PATH="$PATH" PYTHONUNBUFFERED=1 \
    python /app/guard.py --host 0.0.0.0 --port "$GUARD_PORT" --upstream-host 127.0.0.1 --upstream-port "$APP_PORT" &
guard_pid=$!
trap 'kill "$guard_pid" 2>/dev/null; cleanup' EXIT INT TERM
# If either process dies, exit so the platform restarts the container.
while kill -0 "$app_pid" 2>/dev/null && kill -0 "$guard_pid" 2>/dev/null; do
    sleep 2
done
echo "A demo process exited; stopping the container." >&2
exit 1
