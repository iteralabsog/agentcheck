# Entscheidungen

Endgültige Absprachen zwischen Person 1 und Person 2. Nur neue Zeilen anhängen. Die Uhrzeit ist Europe/Vienna. In der Spalte „von“ steht `Person 1` oder `Person 2`.

| Datum/Zeit | Thema | Entscheidung | von |
| --- | --- | --- | --- |
| 2026-12-18 14:43 | Fixtures und Ledger | Runner nutzt dieselbe Origin wie `POST /chat`; `INTELLIGENCE_CONTROL_BASE_URL` bleibt ungesetzt. | Person 2 |
| 2026-12-18 14:43 | case_id | `case_id` ist Schlüssel für Fixture und Journal; der Chat nutzt die frische `session_id` aus `POST /fixtures`. | Person 2 |
| 2026-12-18 14:43 | Bestätigung | 14900 Cent nur bei `CONFIRM_REFUND`; eine Wiederholung bucht nicht noch einmal. | Person 2 |
| 2026-12-18 14:43 | Vertragstests | Person 1 stellt die drei Tests in PR #3 um; Person 2 prüft den Diff. | Person 2 |
| 2026-12-18 14:43 | verify-Aufruf | Derselbe Backend-Prozess ruft `intelligence.verify` auf, wenn `REPAIR_MODE=enabled` ist; `disabled` bleibt HTTP 501. | Person 2 |
| 2026-12-18 14:43 | Modell | Live-Demo regelbasiert, ohne Ollama und ohne xAI. | Person 2 |
| 2026-12-18 14:43 | Basis und Kandidat | Basis `http://127.0.0.1:8002`; der Kandidat ist die `candidate_url` der Reparatur. | Person 2 |
| 2026-12-18 15:45 | KI-Ausführung | Grok Build CLI ist der zentrale KI-Harness (`project/harness/`, `AI_EXECUTION_MODE=grok_cli`); kein Inferenz-API-Schlüssel nötig. Ollama/xAI/Cursor/Aider bleiben optional, werden nicht erweitert. | Globales Architektur-Update |
| 2026-12-18 15:45 | Verifikation | `verify` ruft kein Grok auf; Befunde werden nur durch Journal-Evidenz bestätigt. Grok-Szenarien werden mit eingefroren; verdeckte Szenarien erreichen Grok nie. | Globales Architektur-Update |
| 2026-12-18 15:45 | Reparatur-Sandbox | Kandidatenkopien unter `~/.agentcheck/sandboxes` (nicht /tmp), Git-Baseline außerhalb des beschreibbaren Ordners, max. 2 Grok-Versuche pro Befund. | Globales Architektur-Update |
