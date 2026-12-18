#!/usr/bin/env bash
# AgentCheck – local start with one command (host mode, Grok Build CLI on the host).
#
#   ./start.sh            real mode: Grok Build + demo target + repair enabled
#   ./start.sh --mock     development mocks only (no Grok, no real target)
#   ./start.sh --no-grok  real target, deterministic local execution (AI_EXECUTION_MODE=deterministic)
#
# Runs on the host: backend, intelligence engine, Grok harness, frontend.
# Runs as separate local processes (isolated from AgentCheck's own files):
#   demo target (8002) + payment/journal service (8003); repair candidates run in
#   temporary sandbox copies on their own ports.
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"
MODE="real"
for arg in "$@"; do
  case "$arg" in
    --mock) MODE="mock" ;;
    --no-grok) MODE="deterministic" ;;
    -h|--help) sed -n 2,12p "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $arg" >&2; exit 2 ;;
  esac
done

PY="${PYTHON:-python3.12}"
command -v "$PY" >/dev/null 2>&1 || PY=python3
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Python 3.11+ (empfohlen 3.12) wird benötigt." >&2; exit 1
fi
command -v npm >/dev/null 2>&1 || { echo "Node.js/npm wird benötigt." >&2; exit 1; }

# --- dependencies (only on first run) ----------------------------------------
if [ ! -x .venv/bin/python ]; then
  echo "▶ Erstelle Python-Umgebung (.venv) …"
  "$PY" -m venv .venv
fi
if [ ! -f .venv/.agentcheck-deps ]; then
  echo "▶ Installiere Python-Abhängigkeiten …"
  .venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip -q 2>/dev/null || true
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then PIP=(.venv/bin/python -m pip install -q);
  elif command -v uv >/dev/null 2>&1; then PIP=(uv pip install -q --python .venv/bin/python);
  else echo "pip fehlt in .venv. Bitte .venv löschen und erneut starten." >&2; exit 1; fi
  "${PIP[@]}" -r platform_backend/requirements.lock -r mocks/target/requirements.lock \
    -r intelligence/requirements.lock -r demo-agent/requirements.txt
  touch .venv/.agentcheck-deps
fi
if [ ! -d frontend/node_modules ]; then
  echo "▶ Installiere Frontend-Abhängigkeiten …"
  (cd frontend && npm ci --silent)
fi

# --- Grok Build CLI check (no model request, nothing billable) -----------------
GROK_BIN="${GROK_CLI_PATH:-$(command -v grok || true)}"
if [ "$MODE" = "real" ]; then
  if [ -z "$GROK_BIN" ]; then
    cat <<'EOF'
⚠ Grok Build CLI ('grok') nicht gefunden – AgentCheck startet trotzdem,
  KI-Aufgaben laufen dann deterministisch (eingeschränkter Modus).
  Installation:  curl -fsSL https://x.ai/cli/unified/install.sh | bash
  Anmeldung:     grok login        (ohne Browser: grok login --device-auth)
EOF
  else
    echo "✔ Grok Build CLI: $("$GROK_BIN" version 2>/dev/null | head -1 || echo vorhanden)"
    if "$GROK_BIN" whoami 2>/dev/null | grep -qi "not logged in"; then
      echo "⚠ Grok Build ist nicht angemeldet. Bitte ausführen: grok login   (ohne Browser: grok login --device-code)"
    else
      echo "✔ Grok Build angemeldet (grok whoami)."
    fi
  fi
fi

mkdir -p data/logs
PIDS=()
cleanup() {
  echo; echo "▶ Beende AgentCheck …"
  for pid in "${PIDS[@]:-}"; do [ -n "$pid" ] && kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Ports (overridable, e.g. BACKEND_PORT=9000 FRONTEND_PORT=5180 ./start.sh)
BACKEND_PORT="${BACKEND_PORT:-8000}"; FRONTEND_PORT="${FRONTEND_PORT:-5173}"
MOCK_PORT="${MOCK_PORT:-8001}"; DEMO_PORT="${DEMO_PORT:-8002}"; PAYMENT_PORT="${PAYMENT_PORT:-8003}"

port_free() { ! (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
if [ "$MODE" = "mock" ]; then NEEDED=("$BACKEND_PORT" "$FRONTEND_PORT" "$MOCK_PORT"); else NEEDED=("$BACKEND_PORT" "$FRONTEND_PORT" "$DEMO_PORT" "$PAYMENT_PORT"); fi
for port in "${NEEDED[@]}"; do
  if ! port_free "$port"; then
    echo "Port $port ist belegt. Laufende Instanz beenden oder Ports setzen, z. B.:" >&2
    echo "  BACKEND_PORT=9000 FRONTEND_PORT=5180 DEMO_PORT=9002 PAYMENT_PORT=9003 ./start.sh" >&2
    exit 1
  fi
done

start() { # name, logfile, command...
  local name="$1" log="$2"; shift 2
  "$@" >"data/logs/$log" 2>&1 &
  PIDS+=($!)
  echo "  · $name (PID $!) → data/logs/$log"
}
wait_health() { # url, name
  for _ in $(seq 1 60); do
    if .venv/bin/python -c "import urllib.request,sys; urllib.request.urlopen('$1', timeout=1)" 2>/dev/null; then return 0; fi
    sleep 0.5
  done
  echo "✖ $2 antwortet nicht ($1). Siehe data/logs/." >&2; exit 1
}

UV=(.venv/bin/python -m uvicorn)
echo "▶ Starte Dienste ($MODE) …"
if [ "$MODE" = "mock" ]; then
  start "Mock-Ziel :$MOCK_PORT" mock-target-$MOCK_PORT.log "${UV[@]}" mocks.target.app:app --host 127.0.0.1 --port "$MOCK_PORT"
  wait_health "http://127.0.0.1:$MOCK_PORT/health" "Mock-Ziel"
  export TARGET_BASE_URL="http://127.0.0.1:$MOCK_PORT" INTELLIGENCE_MODE=mock TARGET_MODE=mock REPAIR_MODE="${REPAIR_MODE:-disabled}" AI_EXECUTION_MODE=deterministic
else
  rm -f "data/payment-local-$PAYMENT_PORT.db"
  start "Zahlungs-/Journaldienst :$PAYMENT_PORT" payment-$PAYMENT_PORT.log env PYTHONPATH=demo-agent PAYMENT_DB_PATH=data/payment-local-$PAYMENT_PORT.db \
    "${UV[@]}" payment_service.app:app --host 127.0.0.1 --port "$PAYMENT_PORT"
  wait_health "http://127.0.0.1:$PAYMENT_PORT/health" "Zahlungsdienst"
  start "Demo-Agent (Baseline) :$DEMO_PORT" demo-agent-$DEMO_PORT.log env PYTHONPATH=demo-agent PAYMENT_SERVICE_URL="http://127.0.0.1:$PAYMENT_PORT" \
    DEMO_AGENT_MODE=rule_based "${UV[@]}" src.app:app --host 127.0.0.1 --port "$DEMO_PORT"
  wait_health "http://127.0.0.1:$DEMO_PORT/health" "Demo-Agent"
  export INTELLIGENCE_MODE=real TARGET_MODE=real REPAIR_MODE="${REPAIR_MODE:-enabled}"
  # Prefills the UI form for the stage demo (Basis-URL + freigegebener Quellpfad).
  export DEMO_TARGET_URL="http://127.0.0.1:$DEMO_PORT" DEMO_SOURCE_PATH="$PWD/demo-agent"
  if [ "$MODE" = "deterministic" ]; then export AI_EXECUTION_MODE=deterministic; else export AI_EXECUTION_MODE="${AI_EXECUTION_MODE:-grok_cli}"; fi
fi
export AGENTCHECK_DB_PATH="${AGENTCHECK_DB_PATH:-data/agentcheck.db}"
start "Plattform-Backend :$BACKEND_PORT" backend-$BACKEND_PORT.log "${UV[@]}" platform_backend.main:app --host 127.0.0.1 --port "$BACKEND_PORT"
wait_health "http://127.0.0.1:$BACKEND_PORT/health" "Backend"
start "Oberfläche :$FRONTEND_PORT" frontend-$FRONTEND_PORT.log env API_PROXY_TARGET="http://127.0.0.1:$BACKEND_PORT" bash -c "cd frontend && exec npm run dev -- --host 127.0.0.1 --port $FRONTEND_PORT --strictPort"
wait_health "http://127.0.0.1:$FRONTEND_PORT/" "Oberfläche"

cat <<EOF

✔ AgentCheck läuft:  http://127.0.0.1:$FRONTEND_PORT
  API-Dokumentation: http://127.0.0.1:$BACKEND_PORT/docs
  KI-Ausführung:     AI_EXECUTION_MODE=${AI_EXECUTION_MODE}   (kein API-Schlüssel nötig)
EOF
if [ "$MODE" != "mock" ]; then
cat <<EOF
  Ziel registrieren:  Basis-URL            http://127.0.0.1:$DEMO_PORT
                      Autorisierter Quellpfad $ROOT/demo-agent
                      Modi                 blind, spec, whitebox
EOF
fi
echo "  Beenden mit Ctrl+C."
wait
