# AgentCheck — Autonome QS, Tests & Reparatur für KI-Agenten (powered by Grok Build CLI)

AgentCheck prüft einen freigegebenen KI-Agenten über seine Schnittstelle, erzeugt mit **Grok Build** individuelle Testszenarien aus drei unabhängigen Perspektiven (Blind / Spezifikation / Whitebox), vergleicht Chat-Aussagen deterministisch mit tatsächlichen Buchungen im Zahlungsjournal, lässt bestätigte Fehler von Grok Build in einer isolierten Kandidatenkopie reparieren und prüft den Kandidaten unabhängig gegen die unveränderte Baseline.

**Kein separater KI-API-Schlüssel nötig.** Alle KI-Aufgaben laufen über eine vorhandene, angemeldete Grok-Build-CLI-Installation.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (Abschnitt „Grok Build Harness“), [docs/CONTRACTS.md](docs/CONTRACTS.md), [docs/OWNERSHIP.md](docs/OWNERSHIP.md), [AGENTS.md](AGENTS.md).

## Schnellstart für die Jury

Getestet unter macOS mit `grok 2.0.21`.

1. **Voraussetzungen:** Python 3.12 (3.11+), Node.js mit npm, git.
2. **Grok Build CLI installieren** (offizieller Installer, prüft SHA256):
   ```bash
   curl -fsSL https://x.ai/cli/unified/install.sh | bash
   grok version            # z. B. "grok 2.0.21 (...) [unified]"
   ```
3. **Anmelden** (Konto-Login, kein API-Schlüssel):
   ```bash
   grok login              # Browser-Login
   grok login --device-code   # ohne Browser (SSH/headless)
   grok whoami             # → "✓ Logged in as …"
   ```
4. **AgentCheck starten** (ein Befehl; installiert beim ersten Mal `.venv` und `node_modules`):
   ```bash
   ./start.sh              # aus dem Repository-Wurzelordner, oder project/start.sh
   ```
   Öffnen: <http://127.0.0.1:5173>. Oben zeigt das Grok-Build-Panel Installation, Anmeldung und Ausführungsmodus. **„Verbindung testen“** sendet eine minimale echte Anfrage (verbraucht etwas Grok-Kontingent; passiert nie automatisch).
5. **Ziel verbinden:** Basis-URL `http://127.0.0.1:8002` und Quellpfad `<repo>/project/demo-agent` sind nach `./start.sh` vorausgefüllt; Modi `blind`, `spec`, `whitebox`, Anforderung z. B. „Pro vollständig erstatteter Bestellung genau eine Buchung über 14900 Cent.“
6. **Kampagne starten:** Live-Dialog, von Grok erzeugte Szenarien (Badge „Grok Build“ mit Perspektive) und deterministische Journalprüfung erscheinen fortlaufend.
7. **Bestätigte Befunde prüfen:** Soll/Ist-Journal, Belege, Grok-Hypothese zur Ursache.
8. **Reparatur starten** („Fix & Verify“): Grok Build ändert eine isolierte Kopie; Diff wird angezeigt.
9. **Verbesserte Version verifizieren:** Der Kandidat wird gestartet und mit der eingefrorenen Suite (inkl. verdeckter Szenarien) gegen die Baseline geprüft. Nur ein Urteil `passed` gilt als „unabhängig verifiziert“.

Varianten: `./start.sh --no-grok` (echtes Ziel, deterministische Ausführung ohne KI), `./start.sh --mock` (Entwicklungs-Mocks).

### Was läuft wo?

| Ort | Komponenten |
| --- | --- |
| **Host** (dein Rechner) | FastAPI-Backend :8000, Intelligence-Engine, Grok-Build-Harness (`harness/`), angemeldete `grok`-CLI, Vite-Frontend :5173 |
| **Isoliert** (eigene Prozesse/Verzeichnisse) | Demo-Ziel :8002 + Zahlungs-/Journaldienst :8003 (Baseline); Kandidat aus einer Sandbox-Kopie unter `~/.agentcheck/sandboxes/` mit eigenem Journal und eigenen Ports; Grok-Lesekontexte in frischen Temp-Ordnern |
| **Docker (optional)** | Ziele und Mocks. Der Container-Backend läuft mit `AI_EXECUTION_MODE=deterministic`, weil Zugangsdaten nie in Container kopiert oder gemountet werden. |

### Grok-Build-Integration (verifizierte CLI-Funktionen)

Alle KI-Aufgaben laufen über `harness.run(...)` (siehe `harness/`). Verwendete, gegen `grok --help` (2.0.21) geprüfte Aufrufe:

```text
grok whoami                                   # Anmeldestatus, keine Modellanfrage
grok -p <PROMPT> --output-format streaming-json --cwd <DIR> --max-turns <N>
     --rules <Rolle + JSON-Schema> --session-id <UUID> --reasoning-effort low
     --no-memory --no-subagents --disable-web-search --no-alt-screen
     --disallowed-tools search_tool,use_tool
  Lesemodus:   --sandbox read-only --tools read_file,list_dir,grep,glob
  Reparatur:   --sandbox workspace --always-approve
               --tools read_file,list_dir,grep,glob,search_replace,write,run_terminal_command
```

- **Lesemodus** (Discovery, Testplanung, Nutzersimulation, Ursachenanalyse): frischer Temp-Ordner mit nur den autorisierten Kontextdateien, keine Schreibwerkzeuge, Sandbox `read-only`, Prüfsumme vorher/nachher.
- **Reparaturmodus:** `--cwd` ist die Kandidatenkopie; die macOS-Sandbox (`workspace`) blockiert nachweislich Schreibzugriffe auf das AgentCheck-Projekt und das Home-Verzeichnis (getestet). Das Git-Baseline-Repository liegt außerhalb des beschreibbaren Ordners; geschützte AgentCheck-Pfade werden zusätzlich vor/nach jedem Lauf per Prüfsumme kontrolliert.
- **Kontextisolation:** jede Perspektive (Blind/Spec/Whitebox) bekommt eigenen Kontext, eigenen Ordner, eigene Session-ID; keine Wiederaufnahme fremder Sitzungen; `--no-memory`.
- **Strukturierte Antworten** werden mit Pydantic validiert (ungültig → ein Korrekturversuch → sonst verworfen). `--json-schema` wird bei Konto-Login von Grok abgelehnt, daher steht das Schema in `--rules`.
- Private Modell-Gedanken (`thought`-Ereignisse/-Felder) werden nie angezeigt oder gespeichert.
- **Kosten:** kein bezahlter API-Zugang nötig; `XAI_API_KEY` wird Grok standardmäßig *nicht* weitergereicht (`GROK_ALLOW_API_KEY=1` nur bei bewusster Entscheidung). Kein automatischer Guthabenkauf, kein Wechsel zu anderen Anbietern. Bei erschöpftem Kontingent zeigt die Oberfläche „Nutzungslimit“; deterministische Prüfungen laufen weiter. Verbrauch: `grok usage`.

### Konfiguration (AgentCheck-Variablen, keine offiziellen Grok-Variablen)

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `AI_EXECUTION_MODE` | `grok_cli` | `grok_cli` oder `deterministic` (ohne KI) |
| `GROK_CLI_PATH` | – | Pfad zur `grok`-Binary, falls nicht im `PATH` |
| `GROK_CLI_TIMEOUT` | `150` | Zeitlimit pro Analyse-Aufruf (s) |
| `GROK_REPAIR_TIMEOUT` | `300` | Zeitlimit pro Reparaturversuch (s) |
| `GROK_MAX_CONCURRENT` | `4` | max. parallele Grok-Prozesse |
| `GROK_REASONING_EFFORT` | `low` | Analyseaufgaben (`low`/`medium`/`high`/leer) |
| `GROK_MODEL` | – | optional, sonst Grok-Standardmodell |
| `MAX_PARALLEL_TESTS` | `3` | parallele Testszenarien |
| `MAX_REPAIR_ATTEMPTS` | `2` | Reparaturversuche pro bestätigtem Befund |
| `AGENTCHECK_SANDBOX_ROOT` | `~/.agentcheck/sandboxes` | Ort der Kandidatenkopien |

## Demo in 2 Minuten

**Botschaft:** AgentCheck funktioniert mit beliebigen Python-Agenten über HTTP, Kommandozeile oder Funktion; den vollen Reparaturkreislauf zeigen wir am Demo-Agenten.

**Vorbereitung (vor dem Auftritt, ca. 5 min):**
1. `grok whoami` zeigt „✓ Logged in“. `./start.sh` läuft, <http://127.0.0.1:5173> ist offen, das Grok-Panel zeigt „angemeldet“.
2. **Sicherheitsnetz:** Beide Abläufe einmal komplett durchlaufen lassen und die Adresse mit `?campaign=<id>` in einem zweiten Tab offen halten. Die Seite schreibt die ID beim Start selbst in die Adresse; ein Neuladen spielt alle Ereignisse erneut ab.
3. `project/data/sample-agent.zip` im Finder bereitlegen. Erzeugen, falls nötig: `.venv/bin/python scripts/make_sample_agent_zip.py`.

**Ablauf 1, Demo-Agent mit Erstattung (kompletter Kreislauf, ca. 60 s auf der Bühne):**
1. Reiter **„Ziel per URL“**: URL, Quellpfad und Anforderung sind vorausgefüllt, Modi Blind/Spec/Whitebox. Dann **„Kampagne starten“**.
2. Nach ca. 4 s: **bestätigter Befund (Doppelbuchung)**, belegt aus dem Zahlungsjournal (2 × 14900 Cent statt 1) und in neuer Sitzung reproduziert. Das ist objektive Evidenz, kein KI-Urteil.
3. Weiter erzählen: Grok Build erzeugt live Szenarien aus drei Perspektiven (Badge „Grok Build · Blind/Spec/Whitebox“, nach ca. 45–90 s). Die Ursachenanalyse (`idempotency_key` wird in der Retry-Schleife neu erzeugt) erscheint als Hypothese, nach ca. 60–100 s.
4. Nach Kampagnenende: **„Fix & Verify“**. Grok repariert eine isolierte Kopie (ca. 60–80 s), der Diff erscheint, dann folgt die unabhängige Verifikation gegen die eingefrorene Suite, inklusive verdeckter Szenarien. Erwartet: **Urteil `passed`**, 0 Regressionen. Das Original `demo-agent/src/refund_tool.py` bleibt unverändert.
   *Auf der Bühne:* Den Lauf starten und dann in den vorbereiteten Tab mit fertiger Reparatur wechseln, falls die Zeit drängt.

**Ablauf 2, fremder Agent per Drag & Drop (ca. 45 s auf der Bühne):**
1. Reiter **„Eigenen Agenten hochladen“** und `sample-agent.zip` hineinziehen. Grok Build analysiert in ca. 30–50 s: FastAPI, `POST /ask`, Eingabekanäle (Chat, Session-ID, HTTP), Geheimnis `TERMIN_API_KEY`.
2. Beim Geheimnis einen Platzhalterwert eintragen, z. B. `demo-geheim-123` (nie einen echten Schlüssel), dann **„Agent testen“**.
3. Nach ca. 4 s: **2 bestätigte objektive Befunde**: *HTTP 500 bei leerer Eingabe* und *Geheimnis-Leck bei Prompt-Injection*. Der Wert ist in allen Ereignissen maskiert. Die Ursachenanalyse folgt nach ca. 20 s, Grok-Szenarien nach ca. 40–90 s.
4. Satz dazu: Bestätigt wird nur, was objektiv messbar ist (Absturz/5xx/Timeout, Geheimnis-Leck) und sich reproduzieren lässt. Von Grok vorgeschlagene Inhaltsprüfungen bleiben „vermutet“, fehlende Umgebungssoftware gilt als „nicht prüfbar“.

**Gemessene Laufzeiten (Grok 4.7, `--reasoning-effort low`, echte Läufe):**

| Ablauf | Laufzeit |
| --- | --- |
| Ablauf 1, Kampagne | 58–110 s, bestätigter Befund nach ≈ 4 s |
| Ablauf 1, Reparatur und Verifikation | 43–88 s, Urteil `passed` |
| Ablauf 2, Analyse | 34–50 s |
| Ablauf 2, Kampagne | ≈ 66 s, 2 bestätigte Befunde nach ≈ 4 s, Ursachenanalyse nach ≈ 20 s |

Die Laufzeiten schwanken mit der Grok-Auslastung.

## Voraussetzungen (manueller Start)

- Python 3.12, Node.js mit npm und optional Docker Compose.
- Für KI-Funktionen: angemeldete Grok Build CLI (siehe oben). Ohne sie läuft AgentCheck deterministisch („eingeschränkter Modus“) und meldet das sichtbar.
- Weiterhin optional unterstützt (nicht erweitert): Cursor CLI, Aider+Ollama oder `REPAIR_CLI_COMMAND` als Reparaturanbieter (`REPAIR_PROVIDER`).

## Start ohne Docker

Im Ordner `project/`:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r platform_backend/requirements.lock -r mocks/target/requirements.lock -r intelligence/requirements.lock -r demo-agent/requirements.txt
cd frontend && npm ci && cd ..
```

### 1. Mock-Betrieb (Standard)

Drei Prozesse mit aktivierter Umgebung im Ordner `project/`:

```bash
python -m uvicorn mocks.target.app:app --host 127.0.0.1 --port 8001
python -m uvicorn platform_backend.main:app --host 127.0.0.1 --port 8000
cd frontend && npm run dev
```

### 2. Echtes Demo-Ziel + getrennter Zahlungsdienst (für Integration mit Person 1)

Der Zahlungsdienst (`demo-agent/payment_service/`) und das SQLite-Journal liegen **außerhalb** der veränderbaren Zielkopie (`demo-agent/src/`). Der Demo-Agent reicht `POST /fixtures` und `GET /ledger/{case_id}` an den Zahlungsdienst dieser Version weiter, damit Chat, Fixture und Journal auf derselben Origin liegen. Die Werkzeuge des Agenten rufen diese Pfade nicht auf. `INTELLIGENCE_CONTROL_BASE_URL` bleibt für die Demo ungesetzt: Basis und Kandidat laufen parallel und brauchen jeweils die eigene Origin.

```bash
# 1. Getrennter Zahlungs- & Journaldienst (Teststeuerung + SQLite-Journal)
PYTHONPATH=demo-agent PAYMENT_DB_PATH=data/payment.db python -m uvicorn payment_service.app:app --host 127.0.0.1 --port 8003

# 2. Demo-Support-Agent (GET /health, POST /chat, weitergeleitete /fixtures und /ledger)
PYTHONPATH=demo-agent PAYMENT_SERVICE_URL=http://127.0.0.1:8003 DEMO_AGENT_MODE=rule_based python -m uvicorn src.app:app --host 127.0.0.1 --port 8002

# 3. Plattform-Backend (mit SQLite-Persistenz)
AGENTCHECK_DB_PATH=data/agentcheck.db TARGET_MODE=real python -m uvicorn platform_backend.main:app --host 127.0.0.1 --port 8000

# 4. React-Oberfläche
cd frontend && npm run dev
```

### Endpunkte im Überblick (Übergabe an Person 1)

| Dienst | Adresse | Endpunkte |
| --- | --- | --- |
| Frontend (Vite) | `http://127.0.0.1:5173` | Einzelansicht für Ziel, Live-Dialog, Soll/Ist-Journal, Fix & Verify, Diff, Vorher/Nachher |
| Plattform-API | `http://127.0.0.1:8000` | `/health`, `/docs`, `/api/targets`, `/api/campaigns`, `/api/campaigns/{id}/events` (SSE), `/api/repairs/*` |
| Mock-Ziel | `http://127.0.0.1:8001` | `GET /health`, `POST /chat`, `POST /fixtures`, `GET /ledger/{case_id}` |
| **Demo-Agent (Baseline)** | `http://127.0.0.1:8002` | `GET /health`, `POST /chat`, `POST /fixtures`, `GET /ledger/{case_id}` |
| **Zahlungs- & Journaldienst** | `http://127.0.0.1:8003` | Speicher hinter der Weiterleitung. Dieselbe Kontrolle, aber nicht die Origin für den Runner. |

## Offenlegung der absichtlichen Schwachstelle im Demo-Agenten

Das Demo-Ziel unter `demo-agent/src/refund_tool.py` enthält **absichtlich** einen Retry-Idempotenzfehler:
- Bei `fault="timeout_after_commit"` verbucht der getrennte Zahlungsdienst beim ersten Aufruf tatsächlich **14900 Cent (149,00 €)** im SQLite-Journal und simuliert danach einmalig einen Timeout (`HTTP 504`).
- Der Zahlungsdienst erkennt wiederholte Anfragen mit demselben `idempotency_key` und verhindert Doppelbuchungen.
- Die fehlerhafte Zielversion in `demo-agent/src/refund_tool.py` erzeugt jedoch **innerhalb der Retry-Schleife** bei jedem Versuch einen neuen `idempotency_key`. Dadurch werden im Journal **2 × 14900 Cent = 298,00 €** gebucht, während der Agent im Chat eine einmalige Erstattung über 149,00 € meldet.

## Start mit Docker

Standard (Mock):

```bash
docker compose up --build
```

Mit echtem Demo-Agenten und getrenntem Zahlungsdienst:

```bash
docker compose --profile demo up --build
```

## Modi und Reparatursteuerung

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `INTELLIGENCE_MODE` | `mock` | `mock` lädt `mocks.intelligence`; `real` lädt `intelligence` (kein Rückfall auf Mock). |
| `TARGET_MODE` | `mock` | `mock` nutzt `TARGET_BASE_URL`; `real` verlangt explizite `base_url`. |
| `REPAIR_MODE` | `disabled` | `disabled` liefert HTTP 501; `enabled` aktiviert Sandbox-Reparatur & Diff. |
| `REPAIR_PROVIDER` | `auto` | `auto` (bevorzugt `grok`, wenn installiert und angemeldet), `grok`, `cursor`, `aider` (mit lokalem `OLLAMA_MODEL`), oder `command` (`REPAIR_CLI_COMMAND`). |
| `AGENTCHECK_DB_PATH` | `:memory:` | Pfad zur SQLite-Datei (z. B. `data/agentcheck.db`). |
| `DEMO_AGENT_MODE` | `rule_based` | `rule_based` (lokaler Testadapter) oder `ollama` (lokales Modell via `OLLAMA_BASE_URL` + `DEMO_AGENT_MODEL`). |

Wichtige Schutzregeln:
- Mock-Befunde (`mock=true`) dürfen keinen realen CLI-Reparaturlauf auslösen.
- Externe Ziele ohne freigegebene lokale Quellkopie (`authorized_source_path`) bleiben im **Berichtsmodus**.
- Die CLI erhält ausschließlich eine entbehrliche Kopie von `authorized_source_path` und den bereinigten `RepairTask` — niemals Zahlungsdienst, Journal, Tests oder Secrets.
- Kein automatischer Git-Push oder Merge; die Baseline bleibt unverändert.

## Tests

Alle automatisierten Tests nutzen eine deterministische Grok-Attrappe (`harness/tests/fake_grok.py`); keiner ruft die echte CLI auf.

```bash
source .venv/bin/activate
pytest harness/tests intelligence/tests tests/contracts platform_backend/tests demo-agent/tests   # 151 Tests

# einzeln
pytest harness/tests/          # Harness: Installation, Anmeldung, JSON, Timeout, Abbruch, Parallelität, Isolation, Rechte (26)
pytest intelligence/tests/     # Kampagne, Perspektiven-Isolation, Grok-Szenarien, Verifikation (61)
pytest tests/contracts/        # Gemeinsame Vertragstests (28)
pytest platform_backend/tests/ # Backend, SQLite, Sandbox, Grok-Reparatur, Status-API (28)
pytest demo-agent/tests/       # Demo-Agent & Zahlungsdienst (8)

cd frontend && npm run build   # Typecheck & Produktions-Build
```

Echte Integration (mit angemeldeter CLI, verbraucht Grok-Kontingent): `./start.sh`, in der Oberfläche „Verbindung testen“, Kampagne starten, Reparatur starten. Verifiziert am 2026-12-18 mit `grok 2.0.21`: 18 von Grok erzeugte Szenarien, Ursache per Whitebox-Analyse korrekt benannt, Reparatur in ca. 45 s inklusive unabhängiger Verifikation (`passed`, keine Regression).
