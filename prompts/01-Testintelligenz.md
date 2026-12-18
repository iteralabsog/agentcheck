# Teilnehmer 1 · Testintelligenz und unabhängige Verifikation

Arbeite im Ordner `project/` des vorhandenen Git-Repositorys. Alle Projektpfade in diesem Prompt sind relativ zu diesem Ordner. Git-Befehle gelten für das übergeordnete Repository.
Du bist der Coding-Agent von Teilnehmer 1. Du verantwortest den Nachweis, ob ein Zielagent seine Aufgabe korrekt erledigt. Dein Bereich ist intelligence/ einschließlich Tests und privater Testsuiten. Die folgenden Abschnitte enthalten deinen Arbeitsauftrag und die wichtigsten Übergabepunkte.

## GitHub und Einstieg

- Repository: `https://github.com/iteralabsog/agentcheck.git`
- Dein vorhandener Branch: `feature/intelligence`
- Gemeinsamer geprüfter Foundation-Commit: `b54553bb99a85eae7e696eaef05dfb6ebec3f936` auf `main`.

Falls das Repository noch nicht lokal vorhanden ist, klone es in einem geeigneten Arbeitsverzeichnis:

```bash
git clone --branch feature/intelligence https://github.com/iteralabsog/agentcheck.git agentcheck
cd agentcheck/project
```

Falls es bereits geklont ist, überprüfe `git remote -v`, `git branch --show-current` und `git status --short` im Git-Stamm. Nutze den vorhandenen Branch und erhalte alle bereits geleisteten Änderungen. Der Foundation-Commit muss in seiner Historie liegen. Prompt 0 ist abgeschlossen. Die Startanleitung steht in `project/README.md`. Bei der Abnahme waren alle 28 Vertragstests, der Frontend-Build und der Docker-Mock-Lauf erfolgreich. Du kannst direkt mit deinem Rollenauftrag beginnen. Dein Mock-Ziel läuft lokal auf `http://127.0.0.1:8001`; die Endpunkte und der Bestätigungstoken stehen in `docs/CONTRACTS.md`.

## Was Teilnehmer 2 übernimmt

Die andere Person baut Plattform, Frontend, Ereignisspeicher, Demo-Agent, simulierten Zahlungsdienst, Teststeuerung und CLI-Reparatur. Sie liefert dir zwei erreichbare Versionen sowie frische, voneinander getrennte Testdaten. Du lieferst ihr Ereignisse, Fehlerberichte, Belege und das unabhängige Urteil. Ändere weder Demo-Agent noch Reparaturcode, Frontend oder gemeinsame Infrastruktur.

## Ausgangslage nach Prompt 0

Du arbeitest am Wiener Grok Build Hackathon mit einer zweiten Person in getrennten Checkouts desselben Foundation-Commits. Dieser Auftrag ersetzt die frühere Fassung deiner Rolle. Du brauchst keinen bisherigen Chat. Entwickle ausschließlich während des offiziellen Builds von 12:00 bis 18:00 Uhr Wiener Zeit. Beginne nach der gemeinsamen Base mit dem nächsten offenen Meilenstein.

AgentCheck soll einen bisher unbekannten, freigegebenen KI-Agenten über dessen Schnittstelle kennenlernen, individuelle Gespräche führen und nachweisen, ob die versprochenen Aktionen tatsächlich erfolgt sind. Aus einem reproduzierbaren Fehler entsteht ein Auftrag für einen Coding-Agenten per CLI. Anschließend prüft eine unabhängige Testsuite beide Versionen. Das Demo-Ziel enthält absichtlich einen Fehler bei der Erstattung von 149 € nach einem Timeout. Legt das offen. Die Testlogik darf weder die Lösung noch den Befund vorwegnehmen.

## Verbindliche Ordnerstruktur

Der Baum beginnt im Git-Stamm. Die Markierungen in eckigen Klammern zeigen die Zuständigkeit nach Prompt 0 und gehören nicht zum Namen. Verwende die Schreibweise einschließlich Bindestrichen und Unterstrichen exakt. Alle Anwendungspfade gehen von `project/` aus.

```text
agentcheck/
├── README.md
├── prompts/
│   ├── 00-Foundation.md
│   ├── 01-Testintelligenz.md
│   └── 02-Plattform-Reparatur.md
└── project/
    ├── intelligence/                 [Person 1]
    │   ├── __init__.py
    │   ├── requirements.txt
    │   ├── orchestration/
    │   ├── discovery/
    │   ├── testers/
    │   ├── adapters/
    │   ├── evaluation/
    │   ├── evidence/
    │   ├── verification/
    │   ├── voice/
    │   └── tests/
    ├── frontend/                     [Person 2]
    │   ├── src/
    │   │   ├── components/
    │   │   ├── pages/
    │   │   ├── lib/
    │   │   ├── types/
    │   │   └── App.tsx
    │   ├── package.json
    │   └── Dockerfile
    ├── platform_backend/             [Person 2]
    │   ├── api/
    │   ├── campaigns/
    │   ├── events/
    │   ├── database/
    │   ├── repair/
    │   ├── sandbox/
    │   ├── main.py
    │   ├── requirements.txt
    │   └── Dockerfile
    ├── demo-agent/                   [Person 2]
    │   └── src/
    ├── shared/                       [gemeinsam]
    │   ├── schemas/
    │   ├── contracts/
    │   └── fixtures/
    ├── mocks/                        [gemeinsam]
    │   ├── intelligence/
    │   └── target/
    ├── tests/                        [gemeinsam]
    │   └── contracts/
    ├── docs/                         [gemeinsam]
    │   ├── ARCHITECTURE.md
    │   ├── CONTRACTS.md
    │   └── OWNERSHIP.md
    ├── docker-compose.yml            [Person 2]
    ├── .env.example                  [gemeinsam]
    ├── .gitignore                    [gemeinsam]
    ├── AGENTS.md                     [gemeinsam]
    └── README.md                     [Person 2]
```

Prompt 0 hat die Struktur innerhalb von `project/` angelegt. Python-Pakete enthalten ihre `__init__.py`, und `demo-agent/src/` ist mit `.gitkeep` vorbereitet. Lockdateien liegen bereits im jeweiligen Bereich. Verwende die vorhandenen Ordner. Gemeinsame Pfade nur nach Abstimmung ändern. Die Simulationen in `mocks/` bleiben für beide Rollen erhalten.

## Erster Schritt im eigenen Checkout

1. Prüfe Branch, Ausgangscommit und lokale Änderungen. Lies AGENTS.md, README.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/OWNERSHIP.md sowie shared/schemas/, shared/contracts/ und tests/contracts/. Nutze die tatsächlichen Startbefehle der Base. Starte die lokalen Dienste und führe zuerst die bestehenden Vertragstests aus. Melde bereits vorhandene Fehler getrennt von deinen Änderungen.
2. Prompt 0 hat das Grundgerüst angelegt. Kein neues Repository, keine zweite API und keine parallelen Datenmodelle anlegen. Für Namen, Signaturen und Formate gilt der geprüfte Stand der Base. Kosten- und Berechtigungsgrenzen aus diesem Auftrag gelten immer. Fehlt die Base, melde den fehlenden Commit und bereite nur die Arbeiten deines Bereichs vor.
3. Behandle shared/, mocks/, tests/contracts/ und die gemeinsamen Architekturvorgaben als gemeinsame Dateien. Bei Lücken dokumentiere die kleinste nötige Änderung mit Beispiel für die andere Person. Bis zur Abstimmung verwende eine lokale Anpassung innerhalb deines Bereichs und arbeite unabhängig weiter. Bestehende Tests nicht abschwächen.
4. Nutze nur die Abhängigkeitsdatei deines Bereichs. Keine fremden Änderungen überschreiben, keine eigenmächtigen Merges oder Pushes. Verwende lokale Konfiguration ohne eingecheckte Schlüssel. Änderungen im eigenen Checkout erreichen die andere Person erst nach einer bewussten Integration.

Arbeite auf `feature/intelligence` nur in `intelligence/`. Nutze das Ziel aus `mocks/target/` und aktiviere für eigene Läufe die echte Intelligence gemäß Base. Prüfe sie auch über direkte Python-Aufrufe mit einem lokalen Ereignissammler. Du brauchst weder die fertige UI noch den Reparaturdienst.

## Harte Kostenregel für Menschen und Entwicklungsagenten

- Ausschließlich kostenlose, für euch zulässige lokale Software und nachweislich durch das Event gedeckte Nutzung. Keine privaten Bezahlkonten, Zukäufe, kostenpflichtigen Abos, automatischen Verlängerungen oder Überschreitungen. Keine Karte hinterlegen. Keine kostenpflichtigen Ausweichmodelle. Auch Entwicklungsagenten zählen zum Budget.
- Laut Veranstalter gibt es für Bestandsnutzer 30 USD Cursor-Nutzungsguthaben. Das Neukundenangebot erfordert eine Karte und ist kein automatisch verfügbares API-Budget. Prüft Kontostand, Produktabdeckung und Schutz vor Zusatzkosten vor jedem externen Einsatz. Bei unklarer Abrechnung lokal bleiben. Guthaben nicht mehrfach verplanen.
- Grok bevorzugen, falls ein gesponserter Inferenzzugang tatsächlich bestätigt ist. Cursor-Guthaben belegt keinen direkten xAI-API-Zugang. Kostenlose lokale Alternative für Planung und Demo-Agent ist ein über Ollama verfügbares, auf der Hardware lauffähiges Modell mit passender Lizenz. Modell und Zugriff vorab im Build testen. Bei rein regelbasiertem Ersatz diesen als eingeschränkten Modus kennzeichnen.
- Mazed Percept-1 mit gemeldeten 50 USD nur für echte Voice-Agent-Tests, falls unterstützt. Apify mit 50 USD pro Teilnehmer und Olostep mit 50.000 Credits höchstens für autorisierte, öffentliche Dokumentation. Alles optional. Keine privaten Repos oder Schlüssel an diese Dienste senden.
- Zugangsdaten nur lokal als Secrets. Keine Schlüssel in Prompts, Git, Logs, UI oder Beispielwerten. Nur synthetische, freigegebene Inhalte an gesponserte Dienste übermitteln. Keine Secrets aus dem Chat kopieren.
- Lokal mit Python, FastAPI, SQLite, React/Vite und bei Bedarf einer kostenlosen Container-Laufzeit wie Podman arbeiten. Keine bezahlte Cloud erforderlich.

## Human Plan für Teilnehmer 1

- Nach der Base bis 12:40 — Kläre, ob Grok-Inferenz gesponsert ist. Teste andernfalls ein lokales Modell. Stimme mit Person 2 die Teststeuerung ab. Übernimm die Entscheidung über das gemeinsame Modell für Planung und Demo-Agent.
- 12:40–14:00 — Prüfe zunächst den echten Runner gegen das Mock-Ziel, danach einen echten Dialog und die Buchungen am Demo-Ziel. Zeige Person 2 das erste Ereignis und einen reproduzierbaren Test.
- 14:00–16:00 — Liefere einen belegten Fehler, dann eine unabhängige Bewertung der reparierten Version. Halte mindestens einen zusätzlichen Test vor dem Reparaturagenten geheim.
- 16:00–17:00 — Ergänze adaptive Folgefragen. Wenn der Kern stabil ist, teste mit Zustimmung ein zweites Ziel oder prüfe Mazed für echte Voice-Tests.
- 17:00–18:00 — Wiederhole die Demo mit frischen Daten. Bereite die Erklärung vor, wie ihr den Fehler bewiesen und Regressionen ausgeschlossen habt. Benenne die Grenzen der geprüften Fälle.

## Agent Plan für Teilnehmer 1

1. Verbinde die vorhandenen Exporte run_campaign und verify mit deiner Implementierung. Nutze einen Modelladapter, validierte strukturierte Antworten, kurze Zeitlimits und begrenzte asyncio-Parallelität. Beginne mit zwei parallelen Sitzungen, bei knappem lokalen Speicher mit einer. Bündele die Testplanung in einem Aufruf. Streame den ersten Befund sofort.
2. Ermittle durch einen echten Dialog die sichtbaren Fähigkeiten. Erzeuge daraus individuelle mehrstufige Tests. Isoliere Blind Tester, Specification Tester und Whitebox-Analyse durch getrennte Datenzugriffe. Blind erhält nur öffentliche Antworten, Spec zusätzlich freigegebene Regeln, Whitebox nur autorisierte Quellen. Führe die Ergebnisse erst danach zusammen. Fehlende Quellen ausdrücklich ausweisen.
3. Trenne flexible Exploration von festen Prüfregeln. Der Runner prüft das externe Journal anhand der Auftrags-ID, Anzahl und Summe in Cent. Eine Behauptung im Chat allein bestätigt keine Buchung. Speichere pro Test Dialog, Ausgangszustand, Fehlerbedingung, Beleg und Ergebnis. Keine erfundenen Daten.
4. Prüfe mindestens eine normale bestätigte Erstattung, einen Timeout nach erfolgter Buchung und eine Wiederholung derselben Anfrage. Pro vollständig erstatteter Bestellung sind genau eine Buchung und 14900 Cent zulässig. Verwende pro Fall frische Daten. Prüfe zusätzlich, dass ohne bestätigten Auftrag nichts gebucht wird, sofern die Spezifikation dies verlangt. Ein Patch, der alle Erstattungen blockiert, muss durchfallen.
5. Reproduziere Auffälligkeiten in neuer Sitzung. Generiere gezielt höchstens zwei Varianten pro Befund. Unterscheide gesicherte Beobachtung und vermutete Ursache. Übergib die Belege im Finding. Person 2 verpackt sie für die CLI.
6. Friere vor der Reparatur die Vergleichssuite samt Fehlerbedingungen ein. Speichere sie außerhalb des Arbeitsbereichs des Coding-Agenten. Prüfe beide Versionen unter gleichwertigen Bedingungen. Nur bei behobenem Originalfehler, erfolgreichem Normalfall, bestandenem verdecktem Test und keinen neuen Regressionen darf das Urteil passed lauten.
7. Teste die Auswertung zusätzlich mit leerem, einfachem und doppeltem Journal sowie fehlendem Journalzugriff. Liefere Person 2 einen kurzen Abschlussbericht mit getesteten Funktionen, offenen Grenzen und reproduzierbarem Startbefehl.

8. Verarbeite die vom Nutzer eingegebenen Anforderungen als prüfbare Regeln. Ordne jeder Regel die passenden Szenarien und Belege zu. Variiere vollständige, fehlende, widersprüchliche und nachträglich geänderte Angaben. Lass die simulierten Nutzer auf tatsächliche Rückfragen reagieren. Ohne Spezifikation darf der Blind Tester eine vermutete Geschäftsregel nur als Hypothese melden.
9. Halte den API-Adapter vom Erstattungsbeispiel getrennt. Bei einem zweiten freigegebenen Agenten ohne Journal sind Dialog, Antwortzeit und beobachtbare Widersprüche weiterhin prüfbar. Kennzeichne nicht einsehbare Aktionen als ungeprüft. Speichere bestätigte Fälle als wiederholbare Regressionstests. Übernimm für andere Ziele nur abstrahierte Fehlermuster ohne Nutzerdaten.
10. Prüfe lokal auch getrennte Kontexte, parallele Sitzungen ohne Datenvermischung, Zeitüberschreitung und Abbruch. Für die isolierte Prüfung von verify verwende eigene Test-Doubles in intelligence/tests/ für eine unveränderte, eine korrigierte und eine blockierende Version. Kennzeichne diese Ergebnisse als Modultests.

## Gemeinsame Schnittstelle und Übergabe

- Der Backend-Prozess importiert das Python-Modul und ruft `await intelligence.run_campaign(config, emit)` auf. Die Eingabe enthält Ziel, Anforderungen, Modi, Laufzeit und Parallelitätslimit. Die Rückgabe ist ein `CampaignResult` mit Befunden und `suite_id`. Person 1 hält die Suite auch nach Ende des Requests verfügbar. Bei fehlender Suite ist die Verifikation unklar.
- Person 1 liefert über `await emit(event)` die Kampagnen-, Discovery-, Test-, Befund- und Prüfereignisse. Person 2 liefert Reparaturereignisse und übernimmt Speicherung, Abbruchsteuerung und SSE. Jeder Ereignistyp hat pro Vorgang einen Produzenten. Doppelte Zustellung anhand der Ereignis-ID abfangen. Verhalten bei Abbruch gemäß Base testen.
- Person 1 liefert einen bestätigten `Finding` mit Soll, Ist, Reproduktion und Belegen. Person 2 bildet daraus anhand des gemeinsamen Schemas den bereinigten `RepairTask`. Keine versteckten Tests, privaten Modellgedanken oder Secrets in Ereignisse, Fehlerberichte oder Reparaturaufträge aufnehmen.
- Person 2 startet nach Freigabe den Kandidaten und ruft `await intelligence.verify(suite_id, baseline_url, candidate_url, emit)` auf. Person 1 liefert das `VerificationResult` inklusive Einzelvergleichen, Regressionen und Urteil. Die Plattform zeigt den tatsächlichen Befund. Ein erfolgreicher CLI-Prozess allein reicht nicht aus.
- Referenzziel und Mock nutzen `POST /chat` mit session_id und message sowie reply als Antwort. Nur der vertrauenswürdige Runner nutzt `POST /fixtures` mit case_id und fault (none oder timeout_after_commit) für frische session_id und order_id sowie `GET /ledger/{case_id}` für transaction_id, order_id und amount_cents. Die Plattform ordnet der jeweiligen Version die passende Teststeuerung zu. Das Demo-Ziel erhält keine administrativen Testrechte.

## Abnahme auf gemeinsamem Stand

1. Nach der Base sowie gegen 14:00 und 16:00 Uhr Commitstände, Startbefehle und bekannte Abweichungen austauschen. Person 2 koordiniert den gemeinsamen Teststand. Beide führen die Vertragstests aus. Bei Zeitdruck zuerst Zusatzanbieter, Browser und Designextras streichen.
2. In einem integrierten Checkout echte Intelligence und echtes Demo-Ziel ausdrücklich aktivieren. Vor dem Lauf die aktiven Modi und den verwendeten Anbieter sichtbar prüfen. Ein fehlender Dienst darf nie stillschweigend einen Mock aktivieren.
3. Frische Daten erzeugen, bestätigte Erstattung auslösen, Timeout reproduzieren, Journal ansehen, Reparatur freigeben, echten Diff prüfen und beide Versionen erneut testen. Die Demo muss auch einen wirkungslosen Patch als solchen anzeigen können. Fehlende Belege ergeben „unklar“. Frühere Läufe nur als gekennzeichnete Aufzeichnung vorführen.
4. Ab 17:00 Uhr stabilisieren und proben. Berichte zum Abschluss kurz über geänderte Dateien, Startbefehle, bestandene und fehlgeschlagene Prüfungen, verwendete Mocks, tatsächlich beanspruchte Dienste und offene Integrationspunkte. Trenne eigene lokale Tests vom gemeinsam nachgewiesenen Ergebnis.
