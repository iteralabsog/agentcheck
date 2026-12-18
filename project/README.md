# AgentCheck Basis

Gemeinsamer Startpunkt für zwei Arbeitszweige. Person 1 übernimmt danach die Testintelligenz, Person 2 Plattform, Oberfläche, Demo-Agent und Reparatur. Diese Basis enthält den Vertrag, ein lokales Mock-Ziel, eine gekennzeichnete Simulierung der Kampagne und eine kleine Oberfläche. Sie führt keine echte Modellprüfung und keine Reparatur aus.

Details stehen in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/CONTRACTS.md](docs/CONTRACTS.md), [docs/OWNERSHIP.md](docs/OWNERSHIP.md) und [AGENTS.md](AGENTS.md).

## Voraussetzungen

Python 3.12, Node.js mit npm und optional Docker Compose. Es werden keine API-Schlüssel gebraucht.

## Start ohne Docker

Im Ordner `project/`:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r platform_backend/requirements.lock -r mocks/target/requirements.lock -r intelligence/requirements.lock
cd frontend && npm ci && cd ..
```

Drei Prozesse, jeweils mit aktivierter Umgebung und Arbeitsverzeichnis `project/`:

```bash
python -m uvicorn mocks.target.app:app --host 127.0.0.1 --port 8001
python -m uvicorn platform_backend.main:app --host 127.0.0.1 --port 8000
cd frontend && npm run dev
```

Ohne `.env` gelten die Standardwerte aus `.env.example`: Intelligence und Ziel im Mock, Reparatur aus, höchstens drei parallele Tests. Eine Kopie `.env` wird nur gelesen, vorhandene Umgebungsvariablen bleiben.

- Oberfläche: http://127.0.0.1:5173
- API und OpenAPI: http://127.0.0.1:8000/health und http://127.0.0.1:8000/docs
- Mock-Ziel: http://127.0.0.1:8001/health

Die Oberfläche ruft `/health` und `/api` über den Vite-Proxy auf. Der Proxy zeigt lokal auf `http://127.0.0.1:8000`.

## Start mit Docker

```bash
docker compose up --build
```

Die Ports bleiben auf dem Loopback. Im Container spricht das Backend das Ziel als `http://mock-target:8001` an, und Vite spricht die API als `http://backend:8000` an. Der Browser bleibt bei den Adressen auf `127.0.0.1`.

## Tests

```bash
pytest
cd frontend && npm run build
```

Die Vertragstests prüfen Modelle, Signaturen, Ereignisnamen, den Mock-Dialog, beide Journalfälle, getrennte Sitzungen, den Kampagnenabschluss einschließlich SSE-Wiederholung, den Abbruch und die drei Verifikationsurteile.

## Mock und Echtbetrieb

| Variable | Mock | Echtbetrieb |
| --- | --- | --- |
| `INTELLIGENCE_MODE` | `mock` nutzt `mocks.intelligence` | `real` nutzt `intelligence` und erhält `NotImplementedError` |
| `TARGET_MODE` | `mock`, Standard-URL `TARGET_BASE_URL` | `real`, `base_url` ist Pflicht |
| `REPAIR_MODE` | `disabled`, Reparaturrouten antworten 501 | ebenfalls 501, bis Person 2 eine isolierte Reparatur anschließt |

Ein fehlender Dienst, ein unbekannter Modus oder ein Fehler unter `real` startet keine Simulation. Die Oberfläche zeigt den Modus aus `GET /health` und kennzeichnet einen Mock-Lauf. Der Startknopf öffnet den SSE-Strom. Abbruch ist über die API und den Knopf möglich. Eine erfolgreiche Reparatur wird nicht angezeigt.

Für einen lokalen Wechsel setzt ihr die Variablen in `.env` oder in der Umgebung des Backend-Prozesses und startet ihn neu. Beim Compose-Start stehen die Mock-Vorgaben im `backend.environment`-Abschnitt von `docker-compose.yml`. Ein Wechsel des Zielmodus auf `real` erfordert ein explizit registriertes Ziel.

Schlüssel `XAI_API_KEY`, `MAZED_API_KEY`, `CURSOR_API_KEY`, `APIFY_TOKEN` und `OLOSTEP_API_KEY` bleiben leer und werden nicht an das Frontend gegeben.

## Übergabe

Beide Personen starten vom selben Basis-Commit auf `main`. Danach arbeitet Person 1 auf `feature/intelligence` in `intelligence/`, Person 2 auf `feature/platform` in den eigenen Pfaden. Die Simulationen unter `mocks/` bleiben für beide liegen. Änderungen an `shared/`, `mocks/`, `tests/contracts/` und `docs/` werden vorher abgestimmt, wie in `AGENTS.md` beschrieben.

Person 1 kann das Mock-Ziel direkt ansprechen und die echten Funktionen an die vorhandenen Signaturen hängen. Person 2 kann Oberfläche und API gegen `INTELLIGENCE_MODE=mock` prüfen, ohne auf die echte Intelligence zu warten. `demo-agent/src/` ist der leere Platz für das spätere Ziel.

## Abnahme

Geprüft am 18. Dezember 2026 auf diesem Rechner.

- `uv pip compile` für `platform_backend`, `mocks/target` und `intelligence` hat die Lockdateien geschrieben. Installation in `.venv` mit Python 3.12.
- `python -m shared.schemas.generate_ts` hat die TypeScript-Typen und die JSON-Beispiele erzeugt.
- `pytest` aus `project/`: 28 Vertragstests bestanden.
- `npm run build` im Frontend: Typecheck und Vite-Build bestanden.
- `docker compose up --build -d`: `mock-target` und `backend` healthy, `frontend` gestartet. Host-Ports `127.0.0.1:8001`, `127.0.0.1:8000`, `127.0.0.1:5173`.
- `GET http://127.0.0.1:8000/health` liefert `intelligence_mode=mock`, `repair_mode=disabled`. `GET http://127.0.0.1:8001/health` liefert `mock=true`. `/openapi.json` enthält die vorgesehenen Pfade; `POST /api/repairs` ist mit 501 dokumentiert.
- Ein SSE-Lauf gegen das Backend endet bei `campaign.finished` und beginnt bei `campaign.started`. Keine Reparaturereignisse.
- Im Browser: Startknopf, Mock-Kennzeichnung, Ereignisliste bis `campaign.finished`, Status `finished`, Zieladresse im Compose-Netz `http://mock-target:8001`. Nach gestopptem Backend zeigt die Oberfläche `Backend: getrennt` und die Meldung `Anfrage fehlgeschlagen (500)`.

Die anschließende Abnahme hat die 28 Vertragstests, den Frontend-Build, `docker compose up --build -d --wait`, beide Journalfälle per HTTP und den vollständigen Browserlauf mit allen elf Ereignissen erneut bestätigt.

Offen für die beiden Rollen: echte Intelligence, Voice, das Demo-Ziel mit Idempotenzfehler, SQLite im Laufbetrieb und jede Reparatur. Die auf HTTP 501 und `NotImplementedError` bezogenen Vertragstests beschreiben die Foundation und werden bei der Einführung der echten Funktionen gemeinsam an deren Verhalten angepasst.
