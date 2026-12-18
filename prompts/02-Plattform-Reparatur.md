# Teilnehmer 2 · Plattform, Demo-Agent und automatische Reparatur

Arbeite im Ordner `project/` des vorhandenen Git-Repositorys. Alle Projektpfade in diesem Prompt sind relativ zu diesem Ordner. Git-Befehle gelten für das übergeordnete Repository.
Du bist der Coding-Agent von Teilnehmer 2. Du verantwortest den sichtbaren Ablauf vom Start einer Kampagne bis zum unabhängig überprüften Patch. Dir gehören frontend/, platform_backend/, demo-agent/, lokale Startkonfiguration und README. Die folgenden Abschnitte enthalten deinen Arbeitsauftrag und die wichtigsten Übergabepunkte.

## GitHub und Einstieg

- Repository: `https://github.com/iteralabsog/agentcheck.git`
- Dein vorhandener Branch: `feature/platform`
- Gemeinsamer geprüfter Foundation-Commit: `b54553bb99a85eae7e696eaef05dfb6ebec3f936` auf `main`.

Falls das Repository noch nicht lokal vorhanden ist, klone es in einem geeigneten Arbeitsverzeichnis:

```bash
git clone --branch feature/platform https://github.com/iteralabsog/agentcheck.git agentcheck
cd agentcheck/project
```

Falls es bereits geklont ist, überprüfe `git remote -v`, `git branch --show-current` und `git status --short` im Git-Stamm. Nutze den vorhandenen Branch und erhalte alle bereits geleisteten Änderungen. Der Foundation-Commit muss in seiner Historie liegen. Prompt 0 ist abgeschlossen. Die Startanleitung steht in `project/README.md`. Bei der Abnahme waren alle 28 Vertragstests, der Frontend-Build und der Docker-Mock-Lauf erfolgreich. Du kannst direkt mit deinem Rollenauftrag beginnen. Die Oberfläche läuft lokal auf `http://127.0.0.1:5173`, die API auf `http://127.0.0.1:8000` und die simulierte Testintelligenz über `INTELLIGENCE_MODE=mock`.

## Was Teilnehmer 1 übernimmt

Die andere Person baut in intelligence/ die Modellauswahl, Fähigkeitserkennung, isolierte Testperspektiven, Testplanung, Dialoge, Belegauswertung, Ursachenanalyse und unabhängige Verifikation. Sie liefert dir einen bestätigten Befund und entscheidet anhand der Tests, ob der Patch funktioniert. Du stellst die Zielversionen und das Journal bereit. Ändere weder ihre Tests noch ihr Urteil. Teile ihr früh die Zieladressen und verfügbaren Steuerfunktionen mit.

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

Arbeite auf `feature/platform`. Nutze `mocks/intelligence/` über die bestehende Konfiguration für unabhängige UI- und API-Tests. Halte die Kennzeichnung „Mock“ sichtbar. Prüfe den CLI-Dateiedit separat in einer Wegwerfkopie. Der vollständige Reparaturnachweis folgt erst mit der echten Intelligence.

## Harte Kostenregel für Menschen und Entwicklungsagenten

- Ausschließlich kostenlose, für euch zulässige lokale Software und nachweislich durch das Event gedeckte Nutzung. Keine privaten Bezahlkonten, Zukäufe, kostenpflichtigen Abos, automatischen Verlängerungen oder Überschreitungen. Keine Karte hinterlegen. Keine kostenpflichtigen Ausweichmodelle. Auch Entwicklungsagenten zählen zum Budget.
- Laut Veranstalter gibt es für Bestandsnutzer 30 USD Cursor-Nutzungsguthaben. Das Neukundenangebot erfordert eine Karte und ist kein automatisch verfügbares API-Budget. Prüft Kontostand, Produktabdeckung und Schutz vor Zusatzkosten vor jedem externen Einsatz. Bei unklarer Abrechnung lokal bleiben. Guthaben nicht mehrfach verplanen.
- Grok bevorzugen, falls ein gesponserter Inferenzzugang tatsächlich bestätigt ist. Cursor-Guthaben belegt keinen direkten xAI-API-Zugang. Kostenlose lokale Alternative für Planung und Demo-Agent ist ein über Ollama verfügbares, auf der Hardware lauffähiges Modell mit passender Lizenz. Modell und Zugriff vorab im Build testen. Bei rein regelbasiertem Ersatz diesen als eingeschränkten Modus kennzeichnen.
- Mazed Percept-1 mit gemeldeten 50 USD nur für echte Voice-Agent-Tests, falls unterstützt. Apify mit 50 USD pro Teilnehmer und Olostep mit 50.000 Credits höchstens für autorisierte, öffentliche Dokumentation. Alles optional. Keine privaten Repos oder Schlüssel an diese Dienste senden.
- Zugangsdaten nur lokal als Secrets. Keine Schlüssel in Prompts, Git, Logs, UI oder Beispielwerten. Nur synthetische, freigegebene Inhalte an gesponserte Dienste übermitteln. Keine Secrets aus dem Chat kopieren.
- Lokal mit Python, FastAPI, SQLite, React/Vite und bei Bedarf einer kostenlosen Container-Laufzeit wie Podman arbeiten. Keine bezahlte Cloud erforderlich.

## Human Plan für Teilnehmer 2

- Nach der Base bis 12:40 — Prüfe die gesponserte Cursor-CLI-Nutzung und einen echten kleinen Dateiedit in einer Wegwerfkopie. Prüfe parallel die lokale Alternative. Prüfe den vorhandenen Vertrag mit Person 1.
- 12:40–14:00 — Priorisiere Demo-Agent und Journal. Gib Person 1 sofort einen erreichbaren Endpunkt. Verbinde danach eine schlanke Live-Ansicht mit den Ereignissen.
- 14:00–16:00 — Schließe CLI, Git-Diff, Kandidatenstart und verify an. Zeige Person 1 den ersten vollständigen Lauf.
- 16:00–17:00 — Optimiere die Vorher-Nachher-Ansicht und prüfe Abbruch, Neustart sowie den Fall eines unwirksamen Patches.
- 17:00–18:00 — Probe die dreiminütige Demo, sichere echte Belege, dokumentiere den Start und bereite die Abgabe vor. Zeige die absichtlich eingebaute Schwachstelle offen.

## Agent Plan für Teilnehmer 2

1. Erweitere die vorhandenen FastAPI-Routen, den SSE-Stream und die React-Oberfläche der Base. Verwende deren gemeinsame Modelle und Startbefehle. Nutze platform_backend/ als Python-Paket, um das Standardmodul platform nicht zu verdecken. Speichere Kampagnen und Ereignisse in SQLite. Nutze ausschließlich die Schnittstellen aus dem gemeinsamen Vertrag.
2. Baue einen kleinen Support-Agenten mit dem gemeinsam bestätigten Modell oder zunächst einem klar gekennzeichneten lokalen Testadapter. Der Agent soll einen Auftrag klären, eine Bestätigung einholen und ein Erstattungstool aufrufen. Implementiere in der Zielanwendung einen absichtlichen Retry-Fehler. Der getrennte Zahlungsdienst verbucht beim ersten Aufruf tatsächlich 14900 Cent und simuliert danach einmalig einen Timeout. Er unterstützt die Erkennung einer wiederholten Anfrage mit demselben Idempotenzschlüssel. Die fehlerhafte Zielversion verwendet beim Retry einen neuen Schlüssel. Keine fest programmierten Ergebnisse im UI oder Journal.
3. Halte Zahlungsdienst, Journal, Teststeuerung und Prüfsuite außerhalb der veränderbaren Zielkopie. Der Zielagent darf nur seine normalen Geschäftsfunktionen ausführen. Gib jeder Sitzung eigene synthetische Daten. Das Journal muss auch bei einem Neustart des Zielagenten prüfbar bleiben.
4. Baue eine einzige React-Ansicht mit Ziel, Live-Dialog, Teststatus, Soll/Ist-Buchungen, Belegen, „Fix & Verify“, Git-Diff und Ergebnis pro Test. Der Nutzer muss den Unterschied zwischen Chat-Antwort und tatsächlicher Buchung sofort sehen. Zeige nur bereinigte Aktivitätsmeldungen.
5. Implementiere zuerst einen CLI-Anbieter. Prüfe Cursor CLI anhand der installierten Hilfe und eines echten Testlaufs, sofern das Guthaben nachweislich greift. Kostenlose Alternative ist Aider mit lokalem Ollama-Modell, sofern verfügbar und für Codeänderungen geeignet. Prüfe die Konfiguration auf lokale Modellaufrufe ohne bezahlte Nebenmodelle. Wenn kein Anbieter funktioniert, liefere den Reparaturauftrag und markiere den Lauf als blockiert. Simuliere keinen Erfolg.
6. Starte die CLI nur nach „Fix & Verify“ in einer isolierten, entbehrlichen Arbeitskopie des Demo-Ziels. Gib ihr ausschließlich den öffentlichen RepairTask und notwendige Zielquellen. Keine Host-Verzeichnisse, unabhängigen Tests, Journalzugriffe oder fremden Secrets freigeben. Begrenze Laufzeit und Dateiumfang. Zeige den echten Diff. Kein automatischer Push oder Merge.
7. Starte die Kandidatenversion getrennt von der unveränderten Baseline. Übergib beide an intelligence.verify. Übernimm das Urteil unverändert. Beginne mit einem Versuch. Erlaube höchstens einen weiteren, wenn Zeit und gesichertes Guthaben reichen. Bewahre die Originalversion.
8. Teste auch Abbruch, fehlende CLI, leeren Diff, fehlgeschlagenen Kandidatenstart und unvollständige Verifikation. Dokumentiere tatsächlich genutzte Dienste, Startbefehle und verbleibende Grenzen.

9. Ermögliche das Eintragen eines freigegebenen API-Ziels, einer Beschreibung und freier Geschäftsregeln. Übergib diese über TargetConfig an Person 1. Zeige verfügbare Prüfmodi abhängig von Zugriff und Beleglage. Externe Ziele ohne freigegebene lokale Quellkopie bleiben im Berichtsmodus. Für den Hackathon genügt eine unterstützte Zielarchitektur für den vollständigen Reparaturlauf.
10. Prüfe das echte Demo-Ziel vor der Zusammenführung direkt mit synthetischen Requests. Prüfe getrennt davon die Live-Ansicht und den Versionsvergleich mit Mock-Ereignissen, einen Abbruch und einen Fehler. Ein Mock-Befund darf keinen realen CLI-Lauf auslösen. Verwende für den separaten CLI-Test einen ausdrücklich freigegebenen Beispielauftrag. Schalte Reparaturen standardmäßig aus, bis eine isolierte Umgebung und der kostenlose oder gesponserte Anbieter bestätigt sind.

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
