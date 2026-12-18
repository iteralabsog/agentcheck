# Status Person 1 · Testintelligenz

Stand: 2026-12-18 14:30 (Wien). Autor: Person 1.

Arbeitsbranch: `feature/intelligence`. Beide Pull Requests stehen offen gegen diesen Branch, nicht gegen `main`. Eine Integrations-PR, die beide Stände nach `feature/intelligence` zusammenführt, ist in Arbeit und gegen 15:45 Uhr Wien angepeilt. Dafür gibt es noch keine PR-Nummer.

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
- `load_suite` wirft hier `KeyError`, wenn die Id fehlt. Das widerspricht PR #1 und wird in der Integration auf das Verhalten aus PR #1 gezogen: `None`, Urteil `inconclusive`.

## Integration

Beide PRs legen `project/intelligence/verification/suite.py` neu an. Der Runner aus PR #1 kennt keine getrennte Control-URL; der Adapter aus PR #2 kennt `INTELLIGENCE_CONTROL_BASE_URL`. Die Integration führt beides in `feature/intelligence` zusammen. Bis die PR gemergt ist, gilt für Person 2 der Stand in diesem Dokument, nicht ein einzelner der beiden Branches.

`POST /api/repairs/{id}/verify` auf `main` antwortet weiter mit HTTP 501. Die Reparaturroute ruft `verify` noch nicht auf.
