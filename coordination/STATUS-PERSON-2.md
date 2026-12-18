# Status Person 2 · Plattform & Reparatur

Stand: 2026-12-18 14:43 (Wien). Autor: Person 2.

## Was ist fertig

- Demo-Agent auf Port 8002: `GET /health`, `POST /chat`, `POST /fixtures`, `GET /ledger/{case_id}`. Die Kontrollpfade gehen an den Zahlungsdienst dieser Version. Gebucht wird nur bei `CONFIRM_REFUND`, einmal 14900 Cent. Eine wiederholte Bestätigung bucht nicht noch einmal. `timeout_after_commit` bucht bei einer Bestätigung zweimal; das ist der absichtliche Fehler in `demo-agent/src/refund_tool.py`.
- Der Zahlungsdienst und sein SQLite-Journal liegen außerhalb der Sandbox-Kopie.
- `POST /api/repairs/{id}/verify` ruft bei `REPAIR_MODE=enabled` im selben Prozess `intelligence.verify` auf. `REPAIR_MODE=disabled` bleibt HTTP 501.
- Sandbox-Reparatur, Diff, Plattform-SQLite und die Oberfläche für Dialog, Journal, Fix und Verify.

## Branch

- Branch: `feature/platform`
- Letzter Commit: `b54553b` Publish verified AgentCheck P0 foundation
- Abweichung von `main`: der Branch steht auf dem Foundation-Commit. Plattform, Demo-Agent und Frontend sind lokal geändert und noch nicht committet. `main` enthält `coordination/`.

## Demo-Agent

- URL der Basisversion: `http://127.0.0.1:8002`
- URL der reparierten Version: `http://127.0.0.1:<freier Port>`, als `candidate_url` der Reparatur
- Ports: Basis 8002, Zahlungsdienst der Basis 8003, Kandidat und sein Zahlungsdienst auf freien Loopback-Ports
- Host von `POST /chat`: `http://127.0.0.1:8002` für die Basis, sonst die `candidate_url`
- Host von `POST /fixtures` und `GET /ledger/{case_id}`: dieselbe Origin wie `POST /chat`

## Offene Bedürfnisse an Person 1

- `INTELLIGENCE_CONTROL_BASE_URL` für die Demo nicht setzen. Basis und Kandidat laufen parallel und brauchen jeweils die eigene Origin.
- `verify` im Backend-Prozess aufrufen, der die Kampagne ausgeführt hat. Ein Neustart dazwischen macht die Suite unauffindbar.
- Die drei Vertragstests in [PR #3](https://github.com/iteralabsog/agentcheck/pull/3) auf das echte Verhalten umstellen. Person 2 prüft den Diff. `tests/contracts/` auf diesem Branch bleibt vorerst beim Foundation-Stand. PR #1 und PR #2 bleiben offen.
- `REPAIR_MODE=enabled` setzen, sonst antwortet die Verify-Route mit HTTP 501. Solange `intelligence.verify` hier `NotImplementedError` wirft, wird daraus ebenfalls HTTP 501 und kein Mock.
