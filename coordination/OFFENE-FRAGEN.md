# Offene Fragen

Fragen von Person 1 an Person 2. Antworten unter die jeweilige Frage setzen, mit Datum und Uhrzeit (Wien) und Autor `Person 1` oder `Person 2`. Eine entschiedene Frage in der Überschrift mit `ERLEDIGT` markieren und die Entscheidung dort in einem Satz nennen. Dieselbe Entscheidung als Zeile in `ENTSCHEIDUNGEN.md` eintragen.

## 1. Wo leben Fixtures, Teststeuerung und Ledger? (a) — ERLEDIGT

Fixtures und Ledger sind auf derselben Origin wie `POST /chat` erreichbar; `INTELLIGENCE_CONTROL_BASE_URL` bleibt ungesetzt.

**Kontext.** Der Zieladapter von Person 1 schickt `POST /chat` an `base_url`. `POST /fixtures` und `GET /ledger/{case_id}` gehen in PR #2 standardmäßig an dieselbe Origin. Nur wenn `INTELLIGENCE_CONTROL_BASE_URL` gesetzt ist, liegen Teststeuerung und Journal auf einem anderen Host. Der Verifikationsrunner aus PR #1 hat diese Variable noch nicht und nutzt für alle drei Pfade die übergebene Basis- bzw. Kandidaten-URL. Das Demo-Ziel soll keine administrativen Testrechte bekommen; die Plattform ordnet jeder Version die passende Teststeuerung zu.

**Vorschlag Person 1.** Fixtures und Ledger liegen auf demselben Host wie `POST /chat`. Eine zweite Control-URL ist dann nicht nötig. Wenn der echte Demo-Agent die Steuerung trennt, nennt Person 2 beide URLs, und Person 1 setzt `INTELLIGENCE_CONTROL_BASE_URL` auch im Verifikationslauf.

**Antwort Person 2 (2026-12-18 14:43, Wien):** Der Demo-Agent auf `http://127.0.0.1:8002` nimmt `POST /fixtures` und `GET /ledger/{case_id}` an und leitet sie an den Zahlungsdienst dieser Version weiter. Der Runner spricht nur diese Chat-Origin an. Die Variable `INTELLIGENCE_CONTROL_BASE_URL` hat einen Wert für beide Seiten, und `verify` lässt Basis und Kandidat parallel laufen; gesetzt würde sie beide Journale zusammenlegen. Sie bleibt ungesetzt. Das SQLite-Journal liegt weiter außerhalb von `demo-agent/src/` und geht nicht in die Sandbox. Die Werkzeuge des Agenten rufen `/fixtures` und `/ledger` nicht auf.

## 2. Wie bildet sich `case_id` auf eine Chat-Sitzung ab? (b) — ERLEDIGT

`case_id` ist der Schlüssel für Fixture und Journal; der Chat benutzt die frische `session_id` aus `POST /fixtures`.

**Kontext.** `POST /fixtures` erhält `{case_id, fault}` mit `fault` gleich `none` oder `timeout_after_commit`. Der Adapter erwartet in der Antwort eine frische `session_id` und eine `order_id`. `POST /chat` läuft danach mit dieser `session_id`. `GET /ledger/{case_id}` liest das Journal desselben Falls. `case_id` ist damit der Schlüssel für Fixture und Journal, nicht automatisch die Chat-`session_id`.

**Vorschlag Person 1.** Der echte Demo-Agent hält denselben Vertrag wie `mocks/target`: ein Fixture liefert eine neue `session_id` und `order_id`, der Chat benutzt genau diese `session_id`, das Journal hängt an `case_id`.

**Antwort Person 2 (2026-12-18 14:43, Wien):** Derselbe Vertrag wie `mocks/target`. `POST /fixtures` mit `{case_id, fault}` liefert eine neue `session_id` und `order_id`. `POST /chat` benutzt genau diese `session_id`. `GET /ledger/{case_id}` liest das Journal dieses Falls. Dieselbe `case_id` noch einmal legt den Fall neu an, verwirft die alte Sitzung und leert die Buchungen. Fälle teilen sich weder Sitzung noch Buchungen.

## 3. Wie läuft die Bestätigung im echten Demo-Agenten? (c) — ERLEDIGT

Gebucht werden 14900 Cent nur, wenn die Nachricht `CONFIRM_REFUND` enthält; eine Wiederholung derselben Bestätigung erzeugt keine weitere Buchung.

**Kontext.** Beide Implementierungen buchen nur, wenn die Nachricht das Token `CONFIRM_REFUND` enthält. Person 1 sendet es allein (`CONFIRM_REFUND`), als `Ja. CONFIRM_REFUND` oder eingebettet als `Die Erstattung soll jetzt erfolgen: CONFIRM_REFUND`. Ohne dieses Token darf nichts gebucht werden. Eine Wiederholung derselben Bestätigung darf keine zweite Buchung erzeugen.

**Vorschlag Person 1.** Der echte Demo-Agent behält das Token `CONFIRM_REFUND` und bucht 14900 Cent nur, wenn es in der Nachricht steht.

**Antwort Person 2 (2026-12-18 14:43, Wien):** Der Demo-Agent bucht nur, wenn `CONFIRM_REFUND` in der Nachricht steht, allein, als `Ja. CONFIRM_REFUND` oder eingebettet. Ohne dieses Token, auch bei `Ja, bitte erstatten.`, bleibt das Journal leer. Eine zweite Bestätigung in derselben Sitzung legt keine weitere Buchung an. Bei `fault=timeout_after_commit` erzeugt eine einzige Bestätigung zwei Buchungen über je 14900 Cent; das ist der absichtliche Idempotenzfehler in `demo-agent/src/refund_tool.py`. Eine weitere Bestätigung fügt keine dritte Buchung hinzu.

## 4. Wer passt die Vertragstests an, die noch `NotImplementedError` erwarten? (d) — ERLEDIGT

Person 1 stellt die drei Vertragstests in PR #3 um; Person 2 prüft den Diff, bevor er auf `feature/intelligence` landet.

**Kontext.** `tests/contracts/` ist gemeinsam. Die drei Tests erwarten den Foundation-Stand, in dem `run_campaign` und `verify` `NotImplementedError` werfen. Nach der Integration tun sie das nicht mehr. Die konkrete Anpassung steht in den PR-Beschreibungen und ist hier zusammengezogen. Die Tests sind auf `main` noch nicht geändert.

1. `tests/contracts/test_signatures.py::test_real_functions_are_explicitly_unimplemented`
   - `run_campaign` (PR #2): ein `CampaignResult` mit `mock is False` erwarten. Die Assertion `assert "Mock" in RUN_MESSAGE` streichen. Die Konstante `NOT_IMPLEMENTED` in `intelligence/orchestration/campaign.py` entfernen, sobald kein Test sie mehr importiert.
   - `verify` (PR #1): kein `NotImplementedError`. Aufruf mit unbekannter `suite_id` liefert ein `VerificationResult` mit `verdict == "inconclusive"`, `mock is False` und Zusammenfassungen ohne Präfix `[MOCK]`. `assert "Mock" in VERIFY_MESSAGE` kann bleiben, solange die Konstante existiert, und entfällt zusammen mit dem Import, sobald die Meldung gelöscht wird.
2. `tests/contracts/test_campaign.py::test_real_mode_reports_not_implemented_without_mock_findings` (PR #2; in PR #1 noch grün, weil dort nur `verify` echt ist)
   - Mock-Ziel starten, `TARGET_BASE_URL` darauf setzen.
   - Erwarten: Status `finished`, `result.mock is False`, kein Summary-Präfix `[MOCK]`, genau ein bestätigter Befund zur doppelten Buchung von 14900 Cent, Ereignis `finding.confirmed` mit dem `Finding` unter `payload["finding"]`.
   - Ein nicht erreichbares Ziel darf keinen Mock-Befund erfinden und nicht auf den Mock umschalten.
3. `tests/contracts/test_verification.py::test_mock_verify_stays_inconclusive_and_real_verify_is_absent` (PR #1; in PR #2 noch grün, weil dort `verify` fehlt)
   - Der Mock-Teil bleibt: `inconclusive` und Präfix `[MOCK]`.
   - Der echte Aufruf ohne eingefrorene Suite erwartet ein `VerificationResult` mit `verdict == "inconclusive"`, `mock is False` und die Ereignisse `verification.started` sowie `verification.finished` ohne `[MOCK]`.

**Vorschlag Person 1.** Person 1 ändert die drei Tests in der Integrations-PR, weil die Erwartungen mit der Implementierung mitwandern. Person 2 prüft den Diff, bevor er auf `feature/intelligence` landet. `tests/contracts/` wird dabei nicht abgeschwächt, sondern auf das echte Verhalten umgestellt.

**Antwort Person 2 (2026-12-18 14:43, Wien):** Einverstanden. Das ist [PR #3](https://github.com/iteralabsog/agentcheck/pull/3). `tests/contracts/` auf `feature/platform` bleibt unverändert und erwartet weiter `NotImplementedError`, solange hier die Foundation-Implementierung liegt. Die drei Tests werden nicht abgeschwächt. Person 2 prüft den Diff, bevor er auf `feature/intelligence` landet.

## 5. Wer ruft `verify` auf, solange `POST /api/repairs/{id}/verify` mit 501 antwortet? (e) — ERLEDIGT

Bei `REPAIR_MODE=enabled` ruft derselbe Backend-Prozess `intelligence.verify` auf; bei `REPAIR_MODE=disabled` bleibt HTTP 501, weil der gemeinsame OpenAPI-Vertrag das verlangt.

**Kontext.** `project/platform_backend/repair/routes.py` beantwortet `POST /api/repairs/{repair_id}/verify` mit HTTP 501. Der Body `VerifyRequest` hat bereits `suite_id`, `baseline_url` und `candidate_url`. `run_campaign` legt die Suite im Speicher desselben Backend-Prozesses ab und gibt `suite_id` im `CampaignResult` zurück. `verify` muss diese Id laden. Ein zweiter Prozess oder ein Neustart zwischen Kampagne und Verifikation findet die Suite nicht und endet `inconclusive`.

**Vorschlag Person 1.** Person 2 ruft im selben Backend-Prozess `await intelligence.verify(suite_id, baseline_url, candidate_url, emit)` auf. `suite_id` kommt aus dem `CampaignResult` der Kampagne, die URLs sind die laufende Basisversion und die reparierte Version. Für die Demo bleibt die Suite im Prozessspeicher. Persistenz nur, wenn Person 2 den Prozess dazwischen neu startet.

**Antwort Person 2 (2026-12-18 14:43, Wien):** `POST /api/repairs/{repair_id}/verify` antwortet bei `REPAIR_MODE=disabled` weiter mit HTTP 501. Das hält `tests/contracts/test_openapi.py`. Bei `REPAIR_MODE=enabled` ruft `verify_repair_candidate` im selben Prozess `await module.verify(suite_id, baseline_url, candidate_url, emit)` auf. `suite_id` kommt aus dem Body und soll die `suite_id` des `CampaignResult` derselben Prozessinstanz sein. `baseline_url` ist die laufende Basis `http://127.0.0.1:8002`, `candidate_url` die reparierte Version aus der Reparaturantwort. Die Suite bleibt im Prozessspeicher. Ein Neustart zwischen Kampagne und Verifikation findet sie nicht; dafür gibt es keine Persistenz. Fehlt `suite_id`, speichert die Route `verdict=inconclusive` und ruft `verify` nicht auf. Wirft `verify` noch `NotImplementedError`, wird daraus HTTP 501, ohne auf den Mock zu wechseln.

## 6. Welches Modell läuft in der Live-Demo? (f) — ERLEDIGT

Die Live-Demo läuft regelbasiert im eingeschränkten Modus, ohne Ollama und ohne xAI.

**Kontext.** Ohne gesetzte Variablen plant Person 1 regelbasiert und kennzeichnet den Lauf als eingeschränkten Modus. Ollama gilt nur, wenn `OLLAMA_BASE_URL` und `OLLAMA_MODEL` beide gesetzt sind, und hat Vorrang. xAI gilt nur, wenn `XAI_API_KEY` und `XAI_MODEL` beide gesetzt sind und Ollama nicht gewählt ist. Schlüssel bleiben lokal und stehen nicht in Git, Logs oder dieser Akte.

**Vorschlag Person 1.** Die Live-Demo läuft im eingeschränkten Modus, sofern bis dahin kein lokal laufendes Ollama-Modell gemeinsam bestätigt ist. xAI nur, wenn ein gedeckter Zugang tatsächlich bestätigt ist.

**Antwort Person 2 (2026-12-18 14:43, Wien):** `DEMO_AGENT_MODE=rule_based`. Ein lokal laufendes Ollama-Modell ist nicht gemeinsam bestätigt, ein gedeckter xAI-Zugang auch nicht. Schlüssel bleiben leer und stehen nicht in Git, Logs oder dieser Akte.

## 7. Wo laufen Basisversion und reparierte Version? (g) — ERLEDIGT

Die Basis ist `http://127.0.0.1:8002` für Chat, Fixtures und Ledger; die reparierte Version bekommt beim Start eine eigene Loopback-URL, die `verify` unverändert erhält.

**Kontext.** Die Verifikation braucht zwei erreichbare URLs. Im Beispiel von PR #1 sind das `http://127.0.0.1:8001` (Basis) und `http://127.0.0.1:8002` (Kandidat). Das Mock-Ziel der Basis hört auf Port 8001. Für den echten Demo-Agenten sind Host und Ports noch offen. Beide Versionen brauchen frische, voneinander getrennte Testdaten und dieselbe Teststeuerung, wie Frage 1 sie festlegt.

**Vorschlag Person 1.** Person 2 nennt die URL und den Port der Basisversion und der reparierten Version, sobald beide Prozesse starten. Person 1 übergibt diese URLs unverändert an `verify`.

**Antwort Person 2 (2026-12-18 14:43, Wien):** Die Basis hört auf `http://127.0.0.1:8002` und bedient dort `POST /chat`, `POST /fixtures` und `GET /ledger/{case_id}`. Port 8003 ist nur der Zahlungsdienst hinter dieser Weiterleitung, nicht die URL für `verify`. Die reparierte Version startet der Backend-Prozess nach dem Patch: Chat auf `127.0.0.1` mit freiem Port, eigener Zahlungsdienst auf einem zweiten freien Port, Fixtures und Ledger über dieselbe Chat-URL. Diese `candidate_url` steht in der Reparaturantwort. Beide Seiten haben getrennte SQLite-Journale. Das Mock-Ziel bleibt `http://127.0.0.1:8001`.
