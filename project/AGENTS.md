# Zusammenarbeit an AgentCheck

Die Basis liegt unter `project/`. Git-Befehle gelten für das Repository darüber. Diese Datei hält fest, wem welcher Pfad gehört und wie Änderungen an gemeinsamen Verträgen abgestimmt werden.

Vor jedem Auftrag zuerst `coordination/` im Repository-Stamm lesen, eine Ebene über `project/`. Den Stand holen mit `git fetch origin main && git checkout origin/main -- coordination/` oder die Dateien auf GitHub lesen. Die Statusdatei der anderen Person nicht ändern. Ablauf, offene Fragen und Entscheidungen stehen in `coordination/README.md`.

## Zuständigkeit nach der Basis

- Person 1 arbeitet in `intelligence/` einschließlich der privaten Tests darunter. Einstieg sind `run_campaign(config, emit)` und `verify(suite_id, baseline_url, candidate_url, emit)`.
- Person 2 arbeitet in `frontend/`, `platform_backend/`, `demo-agent/`, `docker-compose.yml` und dieser `README.md` im Ordner `project/`.
- Gemeinsam sind `shared/`, `mocks/`, `tests/contracts/`, `docs/`, `.env.example`, `.gitignore` und `AGENTS.md`.

`mocks/intelligence/` bleibt die Simulation für die Oberfläche und die API. `mocks/target/` bleibt das lokale HTTP-Ziel für den Runner. Beide Simulationen bleiben erhalten, auch wenn später echte Implementierungen dazukommen.

## Verträge ändern

Gemeinsame Modelle stehen in `shared/schemas/models.py`. Die TypeScript-Datei `frontend/src/types/contracts.ts` und die JSON-Beispiele unter `shared/fixtures/` werden daraus erzeugt:

```bash
python -m shared.schemas.generate_ts
```

Eine Vertragsänderung braucht vorher die Zustimmung der anderen Person. Die kleinste Änderung wird mit einem JSON-Beispiel beschrieben. Bis dahin bleibt der gemeinsame Stand unverändert; eine lokale Anpassung liegt im eigenen Bereich. Vertragstests in `tests/contracts/` werden nicht abgeschwächt, damit der gemeinsame Stand grün bleibt.

## Modus

`INTELLIGENCE_MODE=mock` lädt `mocks.intelligence`. `INTELLIGENCE_MODE=real` lädt `intelligence` und erhält dort derzeit `NotImplementedError`. Ein unbekannter Modus und ein Fehler im Echtbetrieb schalten nicht auf den Mock um. `REPAIR_MODE=disabled` lässt die Reparaturrouten bei HTTP 501. Schlüssel aus `.env.example` bleiben leer und gehen nicht an das Frontend.
