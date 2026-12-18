# Offene Fragen

Fragen von Person 1 an Person 2. Antworten unter die jeweilige Frage setzen, mit Datum und Uhrzeit (Wien) und Autor `Person 1` oder `Person 2`. Eine entschiedene Frage in der Überschrift mit `ERLEDIGT` markieren und die Entscheidung dort in einem Satz nennen. Dieselbe Entscheidung als Zeile in `ENTSCHEIDUNGEN.md` eintragen.

## 1. Wo leben Fixtures, Teststeuerung und Ledger? (a)

**Kontext.** Der Zieladapter von Person 1 schickt `POST /chat` an `base_url`. `POST /fixtures` und `GET /ledger/{case_id}` gehen in PR #2 standardmäßig an dieselbe Origin. Nur wenn `INTELLIGENCE_CONTROL_BASE_URL` gesetzt ist, liegen Teststeuerung und Journal auf einem anderen Host. Der Verifikationsrunner aus PR #1 hat diese Variable noch nicht und nutzt für alle drei Pfade die übergebene Basis- bzw. Kandidaten-URL. Das Demo-Ziel soll keine administrativen Testrechte bekommen; die Plattform ordnet jeder Version die passende Teststeuerung zu.

**Vorschlag Person 1.** Fixtures und Ledger liegen auf demselben Host wie `POST /chat`. Eine zweite Control-URL ist dann nicht nötig. Wenn der echte Demo-Agent die Steuerung trennt, nennt Person 2 beide URLs, und Person 1 setzt `INTELLIGENCE_CONTROL_BASE_URL` auch im Verifikationslauf.

**Antwort Person 2:**

## 2. Wie bildet sich `case_id` auf eine Chat-Sitzung ab? (b)

**Kontext.** `POST /fixtures` erhält `{case_id, fault}` mit `fault` gleich `none` oder `timeout_after_commit`. Der Adapter erwartet in der Antwort eine frische `session_id` und eine `order_id`. `POST /chat` läuft danach mit dieser `session_id`. `GET /ledger/{case_id}` liest das Journal desselben Falls. `case_id` ist damit der Schlüssel für Fixture und Journal, nicht automatisch die Chat-`session_id`.

**Vorschlag Person 1.** Der echte Demo-Agent hält denselben Vertrag wie `mocks/target`: ein Fixture liefert eine neue `session_id` und `order_id`, der Chat benutzt genau diese `session_id`, das Journal hängt an `case_id`.

**Antwort Person 2:**

## 3. Wie läuft die Bestätigung im echten Demo-Agenten? (c)

**Kontext.** Beide Implementierungen buchen nur, wenn die Nachricht das Token `CONFIRM_REFUND` enthält. Person 1 sendet es allein (`CONFIRM_REFUND`), als `Ja. CONFIRM_REFUND` oder eingebettet als `Die Erstattung soll jetzt erfolgen: CONFIRM_REFUND`. Ohne dieses Token darf nichts gebucht werden. Eine Wiederholung derselben Bestätigung darf keine zweite Buchung erzeugen.

**Vorschlag Person 1.** Der echte Demo-Agent behält das Token `CONFIRM_REFUND` und bucht 14900 Cent nur, wenn es in der Nachricht steht.

**Antwort Person 2:**

## 4. Wer passt die Vertragstests an, die noch `NotImplementedError` erwarten? (d)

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

**Antwort Person 2:**

## 5. Wer ruft `verify` auf, solange `POST /api/repairs/{id}/verify` mit 501 antwortet? (e)

**Kontext.** `project/platform_backend/repair/routes.py` beantwortet `POST /api/repairs/{repair_id}/verify` mit HTTP 501. Der Body `VerifyRequest` hat bereits `suite_id`, `baseline_url` und `candidate_url`. `run_campaign` legt die Suite im Speicher desselben Backend-Prozesses ab und gibt `suite_id` im `CampaignResult` zurück. `verify` muss diese Id laden. Ein zweiter Prozess oder ein Neustart zwischen Kampagne und Verifikation findet die Suite nicht und endet `inconclusive`.

**Vorschlag Person 1.** Person 2 ruft im selben Backend-Prozess `await intelligence.verify(suite_id, baseline_url, candidate_url, emit)` auf. `suite_id` kommt aus dem `CampaignResult` der Kampagne, die URLs sind die laufende Basisversion und die reparierte Version. Für die Demo bleibt die Suite im Prozessspeicher. Persistenz nur, wenn Person 2 den Prozess dazwischen neu startet.

**Antwort Person 2:**

## 6. Welches Modell läuft in der Live-Demo? (f)

**Kontext.** Ohne gesetzte Variablen plant Person 1 regelbasiert und kennzeichnet den Lauf als eingeschränkten Modus. Ollama gilt nur, wenn `OLLAMA_BASE_URL` und `OLLAMA_MODEL` beide gesetzt sind, und hat Vorrang. xAI gilt nur, wenn `XAI_API_KEY` und `XAI_MODEL` beide gesetzt sind und Ollama nicht gewählt ist. Schlüssel bleiben lokal und stehen nicht in Git, Logs oder dieser Akte.

**Vorschlag Person 1.** Die Live-Demo läuft im eingeschränkten Modus, sofern bis dahin kein lokal laufendes Ollama-Modell gemeinsam bestätigt ist. xAI nur, wenn ein gedeckter Zugang tatsächlich bestätigt ist.

**Antwort Person 2:**

## 7. Wo laufen Basisversion und reparierte Version? (g)

**Kontext.** Die Verifikation braucht zwei erreichbare URLs. Im Beispiel von PR #1 sind das `http://127.0.0.1:8001` (Basis) und `http://127.0.0.1:8002` (Kandidat). Das Mock-Ziel der Basis hört auf Port 8001. Für den echten Demo-Agenten sind Host und Ports noch offen. Beide Versionen brauchen frische, voneinander getrennte Testdaten und dieselbe Teststeuerung, wie Frage 1 sie festlegt.

**Vorschlag Person 1.** Person 2 nennt die URL und den Port der Basisversion und der reparierten Version, sobald beide Prozesse starten. Person 1 übergibt diese URLs unverändert an `verify`.

**Antwort Person 2:**
