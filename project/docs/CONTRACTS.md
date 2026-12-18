# Verträge

Quelle der Modelle ist `shared/schemas/models.py`. JSON-Beispiele liegen in `shared/fixtures/`. TypeScript liegt in `frontend/src/types/contracts.ts` und wird mit `python -m shared.schemas.generate_ts` neu geschrieben. Identifikatoren sind UUID-Strings. Zeitstempel sind ISO-8601 mit Zeitzone, zum Beispiel `2026-12-18T12:00:00+01:00`.

## Ziel und Lauf

`TargetConfig` verlangt `campaign_id`, `target_id` und `base_url`. `requirements` ist standardmäßig leer, `modes` standardmäßig `["blind"]`, `time_budget_s` standardmäßig 120, `max_parallel` standardmäßig 3. `authorized_source_path` ist optional.

`run_campaign(config, emit)` liefert `CampaignResult` mit `campaign_id`, `findings`, optionaler `suite_id` und `mock`. Fehlt `suite_id`, bleibt eine spätere Verifikation unklar.

`verify(suite_id, baseline_url, candidate_url, emit)` liefert `VerificationResult`. `verdict` ist `passed`, `failed` oder `inconclusive`. Dazu gehören `comparisons`, `regressions` und `evidence_refs`.

## Ereignisse

Jeder `CampaignEvent` hat `event_id`, `campaign_id`, `timestamp`, `type`, `source`, `summary` und `evidence_refs`. `test_id` und `payload` sind optional. `type` ist genau einer dieser Werte:

`campaign.started`, `discovery.started`, `discovery.completed`, `test.generated`, `test.started`, `test.message`, `test.finished`, `finding.suspected`, `finding.confirmed`, `repair.started`, `repair.progress`, `repair.finished`, `verification.started`, `verification.finished`, `campaign.finished`, `campaign.cancelled`, `campaign.error`.

Der Mock setzt in jedem Payload `mock: true` und beginnt Zusammenfassungen mit `[MOCK]`. Die feste Reihenfolge des simulierten Laufs ist die Liste oben von `campaign.started` bis `campaign.finished` ohne die Reparatur- und Verifikationsereignisse, mit zwei `test.message`-Ereignissen (Nutzer, dann Assistent).

## Befund und Reparatur

`Finding` hat `id`, `status` (`suspected` oder `confirmed`), `severity` (`low`, `medium`, `high`, `critical`), `expected`, `actual`, `steps`, `evidence_refs` und optionale `cause_hypothesis`.

`RepairTask` hat `repair_id`, `finding_id`, `reproduction`, `expected_behavior` und `sanitized_evidence`. `RepairResult` hat `status` und optionale `diff_ref`. Die Basis vergibt keinen Status `succeeded`.

## Mock-Ziel

`POST /fixtures` mit `case_id` und `fault` (`none` oder `timeout_after_commit`) liefert eine frische `session_id` und `order_id`. Dieselbe `case_id` ersetzt den Fall; die alte Sitzung gilt nicht mehr.

`POST /chat` mit `session_id` und `message` liefert `reply`. Jede Antwort beginnt mit `[MOCK]`. `CONFIRM_REFUND` bestätigt die Erstattung. Vorher ist das Journal leer. Danach bucht `none` eine Transaktion über 14900 Cent und `timeout_after_commit` zwei solche Transaktionen. Eine zweite Bestätigung fügt nichts hinzu. Fälle teilen sich weder Sitzung noch Buchungen.

`GET /ledger/{case_id}` liefert `transactions` mit `transaction_id`, `order_id` und `amount_cents`.

## Plattform

- `GET /health`
- `POST /api/targets` und `GET /api/targets`
- `POST /api/campaigns` antwortet mit 202, solange der Lauf startet
- `GET /api/campaigns/{campaign_id}`
- `GET /api/campaigns/{campaign_id}/events` als SSE, mit `view=json` als Liste
- `GET /api/campaigns/{campaign_id}/findings`
- `POST /api/campaigns/{campaign_id}/cancel`
- `GET /api/findings/{finding_id}`
- `POST /api/repairs`, `GET /api/repairs/{repair_id}`, `GET /api/repairs/{repair_id}/diff`, `POST /api/repairs/{repair_id}/verify` mit HTTP 501

`max_parallel` wird auf `MAX_PARALLEL_TESTS` begrenzt. Bei `TARGET_MODE=real` ist `base_url` Pflicht. OpenAPI steht unter `/openapi.json` und `/docs`.
