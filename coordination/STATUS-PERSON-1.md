# Status Person 1 · Testintelligenz

Stand: 2026-12-18 14:36 (Wien). Autor: Person 1.

Arbeitsbranch: `feature/intelligence`. Maßgeblich für Person 2 ist der Abschnitt Integration und [PR #3](https://github.com/iteralabsog/agentcheck/pull/3) (`cursor/intelligence-consolidation-a7a1` → `feature/intelligence`). PR #1 und PR #2 bleiben offen und sollen nicht gemergt werden. Die Abschnitte zu PR #1 und PR #2 beschreiben diese beiden Branches, nicht den zusammengeführten Stand.

## PR #1 · Verifikation

<https://github.com/iteralabsog/agentcheck/pull/1> (`cursor/verification-suite-d7f8` → `feature/intelligence`)

Echtes `verify(suite_id, baseline_url, candidate_url, emit)` in `project/intelligence/verification/service.py`. Der HTTP-Lauf liegt in `project/intelligence/verification/runner.py` und spricht `POST /fixtures`, `POST /chat` und `GET /ledger/{case_id}` über dieselbe Basis-URL. Zeitlimit 3 Sekunden.

Die Suite liegt in `project/intelligence/verification/suite.py`:

- `freeze_suite(...) -> suite_id` und `load_suite(suite_id)`.
- Speicher ist der Prozess. Nach einem Neustart ist die Verifikation `inconclusive`.
- Die Standardsuite hat die öffentlichen Erstattungsfälle und genau einen verdeckten Test.
- Verdeckte Szenarien liegen nur auf `hidden_scenarios` und gehen nicht in Ereignisse, Befunde oder einen `RepairTask`.
- Unbekannte `suite_id`: `load_suite` liefert `None`, das Urteil ist `inconclusive`. Leere `suite_id` wirft `ValueError`.
- Eine Buchung entsteht nur, wenn die Nachricht `CONFIRM_REFUND` enthält.
- Journalregel: pro vollständig erstatteter Bestellung genau eine Buchung über 14900 Cent. Fehlendes Journal ist `inconclusive` und nie `passed`.
- `CampaignCancelled` aus `await emit(...)` wird durchgereicht.
- In diesem PR bleibt `run_campaign` bei `NotImplementedError`.

## PR #2 · Kampagne

<https://github.com/iteralabsog/agentcheck/pull/2> (`cursor/campaign-runner-4c6f` → `feature/intelligence`)

Echtes `run_campaign(config, emit)` in `project/intelligence/orchestration/campaign.py`. Der Zieladapter ist `project/intelligence/adapters/target.py`:

- `POST /chat` auf `base_url` (`session_id`, `message`, Antwortfeld `reply`).
- `POST /fixtures` mit `{case_id, fault}` und `fault` genau `none` oder `timeout_after_commit`. Die Antwort liefert `session_id` und `order_id`.
- `GET /ledger/{case_id}` für `transaction_id`, `order_id` und `amount_cents`.
- Fixtures und Ledger gehen standardmäßig an dieselbe Origin wie `/chat`. Eine abweichende Steuerung setzt `INTELLIGENCE_CONTROL_BASE_URL`.
- Eine Buchung entsteht nur nach `CONFIRM_REFUND`.
- Journalregel in `project/intelligence/evaluation/`: genau eine Buchung über 14900 Cent pro vollständig erstatteter Bestellung. Fehlender Journalzugriff ist `inconclusive` und nie `passed`.
- `finding.confirmed` trägt das volle `Finding` unter `payload["finding"]`.
- `CampaignCancelled` aus `await emit(...)` verlässt `run_campaign` und wird nicht von einem breiten `except Exception` geschluckt.
- Planer: eingeschränkter, regelbasierter Modus, solange kein Modell gesetzt ist. Ollama nur bei `OLLAMA_BASE_URL` und `OLLAMA_MODEL` (hat Vorrang). xAI nur bei `XAI_API_KEY` und `XAI_MODEL`, und nur wenn Ollama nicht gewählt ist. Ein fehlschlagendes Modell fällt auf den eingeschränkten Planer zurück.
- In diesem PR bleibt `verify` bei `NotImplementedError`.
- `load_suite` wirft auf diesem Branch `KeyError`, wenn die Id fehlt. PR #3 hat das auf `None` vereinheitlicht.

## Integration

[PR #3](https://github.com/iteralabsog/agentcheck/pull/3) ist der zusammengeführte Stand. Darin gilt:

- Eine Suite in `project/intelligence/verification/suite.py`. `freeze_suite(...) -> suite_id`. `load_suite(suite_id)` liefert eine Kopie oder `None`, wenn die Id unbekannt oder leer ist. `verify` macht aus `None` das Urteil `inconclusive` und schreibt, dass die Suite nicht eingefroren ist.
- Alle Szenarien liegen in `scenarios`. Verdeckte Fälle haben `hidden=True`. `public_scenarios()` lässt sie weg. Es gibt kein getrenntes Feld `hidden_scenarios`. Zwei verdeckte Fälle: keine Buchung ohne Bestätigung, und eine eingebettete wiederholte Bestätigung nach Timeout. Sie gehen nicht in Ereignisse, Befunde oder einen `RepairTask`.
- Ein Lauf: `intelligence.testers.scenarios.run_scenario`. `verify` benutzt ihn. `intelligence/verification/runner.py` ist in PR #3 nicht enthalten.
- `POST /chat` geht an die URL der jeweiligen Seite. `POST /fixtures` und `GET /ledger/{case_id}` gehen an `INTELLIGENCE_CONTROL_BASE_URL`, wenn die Variable gesetzt ist. Dieselbe Variable gilt dann für Basis und Kandidat. Ohne sie nutzt jede Seite ihre eigene URL. Zwei verschiedene Steuerungs-Hosts in einem `verify`-Aufruf kann die Variable nicht ausdrücken.
- Journalregel: genau eine Buchung über 14900 Cent pro vollständig erstatteter Bestellung. Fehlendes Journal ist `inconclusive` und nie `passed`.
- Die Suite lebt im Speicher des Backend-Prozesses. `verify` muss in demselben Prozess laufen. Ein zweiter Prozess oder ein Neustart findet die Suite nicht und endet `inconclusive`.
- `run_campaign` und `verify` sind implementiert. `CampaignCancelled` aus `await emit(...)` wird durchgereicht.

`POST /api/repairs/{id}/verify` auf `main` antwortet weiter mit HTTP 501. Die Reparaturroute ruft `verify` noch nicht auf.
