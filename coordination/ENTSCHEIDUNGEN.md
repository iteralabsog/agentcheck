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
