# Architektur der Basis

AgentCheck prüft später einen freigegebenen Zielagenten, belegt Abweichungen und lässt eine Korrektur unabhängig gegenprüfen. Die Basis stellt dafür zwei getrennte Entwicklungswege bereit und führt noch keine echte Prüfung, Reparatur oder Voice-Anbindung aus.

## Prozesse

Drei Prozesse reichen für den Mock-Lauf:

- `mock-target` auf Port 8001 spricht HTTP. `POST /chat` führt den Dialog. `POST /fixtures` und `GET /ledger/{case_id}` sind die Teststeuerung und bleiben dem Runner vorbehalten.
- `backend` auf Port 8000 ist die Plattform. Intelligence läuft im selben Prozess, nicht als eigener Dienst.
- `frontend` auf Port 5173 ist die Vite-Oberfläche. Der Browser spricht nur mit diesem Ursprung; Vite leitet `/api` und `/health` an das Backend weiter.

Die Host-Ports sind an `127.0.0.1` gebunden. Innerhalb von Compose heißen die Dienste `frontend`, `backend` und `mock-target`. Der Backend-Container erreicht das Ziel über `http://mock-target:8001`. Der Vite-Prozess erreicht die API über `http://backend:8000`. Der Browser verwendet `http://127.0.0.1:5173`, `http://127.0.0.1:8000` und `http://127.0.0.1:8001`.

## Auswahl des Modus

`platform_backend/campaigns/selector.py` wählt die Implementierung. `mock` importiert `mocks.intelligence`. `real` importiert `intelligence`. Jeder andere Wert beendet den Lauf mit `campaign.error`. Die echte Funktion wirft `NotImplementedError` und schreibt dasselbe Fehlerereignis. Es gibt keinen zweiten Versuch mit Mock-Daten.

Der Mock-Lauf speichert Ziele, Kampagnen, Ereignisse und Befunde in `platform_backend/campaigns/store.py`. SQLite ist vorbereitet und wird dabei nicht geöffnet.

## Ereignisse

`run_campaign` erhält ein `TargetConfig` und einen Callback `emit`. Der Callback wird mit `await emit(event)` aufgerufen. Die Plattform hängt das Ereignis an und benachrichtigt offene SSE-Clients. Ein Client, der erst nach dem Start verbindet, bekommt die bisherigen Ereignisse vom Anfang an, optional ab `Last-Event-ID`.

Der simulierte Lauf sendet Discovery, ein Dialogbeispiel, einen als Mock gekennzeichneten Beispielbefund und `campaign.finished`. Er sendet keine Reparaturereignisse. `verify` bleibt in der Simulation bei `inconclusive`.

`POST /api/campaigns/{id}/cancel` setzt ein Abbruchflag. Der nächste `emit`-Aufruf speichert das Ereignis nicht mehr; die Plattform schreibt `campaign.cancelled`.

## Reparatur

`POST /api/repairs`, `GET /api/repairs/{id}`, `GET /api/repairs/{id}/diff` und `POST /api/repairs/{id}/verify` antworten mit HTTP 501. Sie rufen `verify` nicht auf und erzeugen keinen Diff.

## Grok Build Harness (globale KI-Ausführung)

```text
Frontend (Vite :5173)
   ↓  /api, SSE
AgentCheck-Backend (FastAPI :8000, Host)
   ↓  intelligence.run_campaign / verify, repair.service
Gemeinsamer Harness  harness.run(role, prompt, context, schema, permissions, timeout, session_key, cancel_event, on_event)
   ↓  asyncio-Subprozess, begrenzt durch GROK_MAX_CONCURRENT
Angemeldete Grok Build CLI (`grok -p … --output-format streaming-json`)
```

| Modul | Aufgabe |
| --- | --- |
| `harness/runner.py` | Einheitliche async Ausführung, Zeitlimit, Abbruch (Prozessgruppe), Pydantic-Validierung, ein Korrekturversuch bei ungültigem JSON |
| `harness/grok.py` | Binary-Suche, `grok version`/`grok whoami`, Befehlsaufbau, tolerantes Parsen von `json`/`streaming-json`, Fehlerklassifikation (Anmeldung, Nutzungslimit) |
| `harness/permissions.py` | Lesemodus vs. isolierte Reparatur: Sandbox-Profil, Werkzeugliste, Arbeitsverzeichnis-Prüfung, Prüfsummen geschützter Pfade, bereinigte Umgebung |
| `harness/sessions.py` | Session-IDs nur innerhalb desselben Isolationsschlüssels (z. B. `campaign:blind`) |
| `harness/scheduler.py` | Globale Parallelitätsgrenze |
| `harness/events.py` | Echte Aktivität (Start, Werkzeugaufrufe, Ende, Fehler) für das Statuspanel |
| `harness/status.py` | Status ohne Modellanfrage; Verbindungstest nur auf Nutzeraktion |

Aufgabenteilung: Grok Build übernimmt Aufgaben, die Intelligenz brauchen (Fähigkeitsprofil, Testplanung je Perspektive, simulierte Nutzerdialoge, Folgetests, Ursachenhypothesen, Reparatur). Deterministisches Python übernimmt Buchungszählung, Journalprüfung, Soll/Ist-Vergleich, HTTP-Status, Zahlen, Schema-Validierung, Regressionsvergleich und Zeitmessung. Ein Befund wird nie allein durch ein KI-Urteil bestätigt; `verify` ruft Grok nicht auf.

Unabhängige Verifikation: Die Suite (inkl. verdeckter Szenarien) wird vor der Reparatur im Prozessspeicher eingefroren und ist dem Reparaturagenten nicht zugänglich. Feedback zwischen Reparaturversuchen enthält nur sichtbare Szenarien; verdeckte nur als Anzahl. Ein erfolgreicher Grok-Lauf heißt „Patch erzeugt“, erst `verdict == passed` heißt „unabhängig verifiziert“.

Docker: Zugangsdaten werden nie in Container kopiert oder gemountet. Das containerisierte Backend läuft deterministisch; für Grok Build das Backend auf dem Host mit `./start.sh` starten.
