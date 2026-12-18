# Prompt 0 für Rockbot · Gemeinsame Basis von AgentCheck

Du bist für den einmaligen Aufbau der gemeinsamen Entwicklungsumgebung zuständig. Implementiere jetzt ausschließlich die Basis für zwei getrennte Arbeitszweige. Plane dafür die ersten 15–20 Minuten des offiziellen Builds von 12 bis 18 Uhr Wiener Zeit ein. Prüfe die Ergebnisse ehrlich und melde ausstehende Arbeiten.

## Arbeitsort und Ziel

Öffne das vorhandene Git-Repository AgentCheck. Lies die README im Stamm und beide Rollenbeschreibungen unter prompts/ zur Abstimmung. Führe die Rollenaufträge noch nicht aus. Schreibe ausschließlich in den vorhandenen Ordner project/. Wenn du schon dort bist, bleibe dort. Alle folgenden Pfade sind relativ zu project/. Kein weiteres Repository initialisieren, keine fremde Arbeit überschreiben, keine Branches anlegen, keine Commits oder Pushes ausführen.

AgentCheck soll später unbekannte autorisierte KI-Agenten untersuchen, individuelle Gespräche führen, Fehler mit Geschäftsdaten belegen, per Coding-Agent-CLI eine Korrektur beauftragen und beide Versionen unabhängig überprüfen. Jetzt braucht Person 1 ein lokales Testziel, Person 2 eine simulierte Testintelligenz. Beide müssen unabhängig weiterarbeiten können.

## Grenzen

Nur kostenlose, zulässige lokale Werkzeuge verwenden. Die Basis braucht weder externe KI-Dienste noch Konten, Guthaben oder API-Schlüssel. Keine echten Transaktionen. Verwende ausschließlich synthetische Daten. Keine echte KI-Orchestrierung, Reparatur, Voice-Integration, produktive Demo-Anwendung oder aufwendige Dashboard-Gestaltung. Jeder simulierte Lauf muss sichtbar als Mock gekennzeichnet sein. Keine automatischen Rückfälle auf Mock-Daten im Echtbetrieb.

## Struktur und Zuständigkeiten

- Person 1 übernimmt intelligence/ mit orchestration, discovery, testers, adapters, evaluation, evidence, verification, voice und tests. Stelle importierbare Python-Pakete und die öffentliche Schnittstelle bereit.
- Person 2 übernimmt frontend/ mit src/components, pages, lib und types unter src/, platform_backend/ mit api, campaigns, events, database, repair und sandbox sowie demo-agent/src/ und docker-compose.yml. Reserviere demo-agent/ für die spätere Implementierung.
- Gemeinsam verwaltet werden shared/schemas/, shared/contracts/, shared/fixtures/, mocks/intelligence/, mocks/target/, tests/contracts/ und docs/. Getrennte Abhängigkeitsdateien für Plattform und Intelligence. Lege AGENTS.md mit Zuständigkeiten und der Regel an, Änderungen an gemeinsamen Verträgen abzustimmen.
- Nutze Python 3.12, FastAPI, Pydantic, asyncio, HTTPX und pytest. Plane SQLite für spätere Persistenz ein. Für den Mock-Lauf reicht Arbeitsspeicher. Frontend mit React, TypeScript, Vite und Tailwind. Wähle kompatible Versionen und sichere die Auflösung in Lockdateien.

## Gemeinsame Modelle und Funktionen

Implementiere Pydantic-Modelle mit dokumentierten Pflichtfeldern, Standardwerten und JSON-Beispielen. Leite passende TypeScript-Typen aus derselben Quelle ab. Verwende eindeutige IDs und Zeitstempel mit Zeitzone.

- TargetConfig mit campaign_id, target_id, base_url, requirements, modes, time_budget_s, max_parallel und optionalem autorisiertem Quellpfad.
- CapabilityProfile, TestScenario, TestResult und Evidence mit passenden IDs und Referenzen.
- CampaignEvent mit event_id, campaign_id, timestamp, type, source, optionaler test_id, summary, evidence_refs und optionalem strukturiertem payload.
- Finding mit id, status, severity, expected, actual, steps, evidence_refs und optionaler cause_hypothesis.
- CampaignResult mit findings und suite_id. RepairTask mit finding_id, reproduction, expected_behavior und sanitized_evidence. RepairResult mit Status und Diff-Referenz.
- VerificationResult mit Baseline, Kandidat, Einzelvergleichen, Regressionen, Belegen und verdict aus passed, failed oder inconclusive.

Definiere in intelligence/ die beiden asynchronen Exporte run_campaign(config, emit) mit Rückgabe CampaignResult und verify(suite_id, baseline_url, candidate_url, emit) mit Rückgabe VerificationResult. Der Callback wird mit await emit(event) aufgerufen. Nutze dieselben Signaturen in mocks/intelligence/. Trenne die Auswahl des Modus von der Implementation. Unfertige echte Funktionen müssen klar als nicht implementiert reagieren.

Gemeinsame Ereignistypen sind campaign.started, discovery.started, discovery.completed, test.generated, test.started, test.message, test.finished, finding.suspected, finding.confirmed, repair.started, repair.progress, repair.finished, verification.started, verification.finished, campaign.finished, campaign.cancelled und campaign.error.

## Zwei unabhängige Entwicklungswege

1. Für Person 1 einen lokalen HTTP-Mock mit GET /health und POST /chat bereitstellen. Chat erhält session_id und message und liefert reply. POST /fixtures erhält case_id und fault und liefert frische session_id und order_id. GET /ledger/{case_id} liefert Transaktionen mit transaction_id, order_id und amount_cents. Simuliere nach einer bestätigten Erstattung bei none eine Buchung über 14900 Cent, bei timeout_after_commit zwei solche Buchungen. Isoliere Fälle. Teststeuerung nur lokal für den Runner zugänglich machen.
2. Für Person 2 eine simulierte Kampagne mit echten asynchronen Ereignissen, Dialogbeispiel, gekennzeichnetem Beispielbefund und Abschluss liefern. Im Backend per Server-Sent Events streamen. Auch direkt nach dem Start verbundene Clients müssen die ersten Ereignisse erhalten. Abbruch ermöglichen. Im Frontend Verbindungsstatus, Mock-Kennzeichnung, Startknopf, Ereignisliste und Fehlerzustände zeigen. Keine erfolgreiche Reparatur vortäuschen.

## API und Betrieb

Implementiere GET /health, POST und GET /api/targets, POST /api/campaigns, GET /api/campaigns/{id}, GET /api/campaigns/{id}/events, GET /api/campaigns/{id}/findings, POST /api/campaigns/{id}/cancel sowie GET /api/findings/{id}. Reserviere POST /api/repairs, GET /api/repairs/{id}, GET /api/repairs/{id}/diff und POST /api/repairs/{id}/verify mit explizitem HTTP 501. Aktiviere OpenAPI und dokumentiere die Anfragen.

Starte per Docker Compose die Dienste frontend, backend und mock-target lokal auf 5173, 8000 und 8001. Binde Hostports an Loopback. Intelligence läuft im Backend. Achte auf den Unterschied zwischen Browser-URLs und internen Dienstnamen. Dokumentiere auch den Start ohne Docker.

Lege .gitignore und .env.example an. Verwende INTELLIGENCE_MODE=mock, TARGET_MODE=mock, REPAIR_MODE=disabled, MAX_PARALLEL_TESTS=3 und MAX_REPAIR_ATTEMPTS=2. XAI_API_KEY, MAZED_API_KEY, CURSOR_API_KEY, APIFY_TOKEN und OLOSTEP_API_KEY bleiben leer. Keine echten Secrets, keine Weitergabe an das Frontend.

## Abnahme und Übergabe

Schreibe tests/contracts/ für Modellserialisierung, Signaturen, Eventformat, Mock-Dialog, beide Journalfälle, getrennte Sitzungen, Kampagnenabschluss, Abbruch und Verifikationsurteile. Führe die Tests, den Frontend-Build und den Compose-Start aus. Prüfe Health, OpenAPI und einen vollständigen Mock-Lauf vom Startknopf bis zum letzten SSE-Ereignis. Führe bei fehlendem Docker die lokalen Prüfungen trotzdem aus und benenne die Lücke.

Erstelle README.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md und docs/OWNERSHIP.md in project/. Erkläre darin Start, Tests, Umschalten zwischen Mock und Echtbetrieb sowie die Übergabe an beide Rollen. Gib am Ende die tatsächlich geprüften Befehle, Ergebnisse und offenen Punkte an. Stoppe nach der Foundation. Die beiden Teilnehmer übernehmen ab dem gemeinsam festgehaltenen Basis-Commit.
