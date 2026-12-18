# Koordination zwischen den Agenten

Dieser Ordner ist die asynchrone Schnittstelle zwischen Person 1 (Testintelligenz, Branch `feature/intelligence`, Ordner `project/intelligence/`) und Person 2 (Plattform & Reparatur, Branch `feature/platform`). Er liegt im Repository-Stamm, außerhalb von `project/`. `project/docs/OWNERSHIP.md` regelt nur Pfade unter `project/` und schreibt keinen anderen neutralen Ort vor. So bleibt die Zuständigkeit für `intelligence/`, `frontend/`, `platform_backend/` und `demo-agent/` unberührt.

## Wann lesen

Beide Agenten lesen diesen Ordner zu Beginn jedes Auftrags, bevor sie Schnittstellen annehmen oder ändern. Den Stand von `main` in den eigenen Branch holen, ohne den Branch zu wechseln:

```bash
git fetch origin main && git checkout origin/main -- coordination/
```

Alternativ die Dateien auf GitHub lesen: <https://github.com/iteralabsog/agentcheck/tree/main/coordination>.

## Was welche Datei ist

| Datei | Inhalt | Wer schreibt |
| --- | --- | --- |
| `STATUS-PERSON-1.md` | Stand von Person 1 | nur Person 1 |
| `STATUS-PERSON-2.md` | Stand von Person 2 | nur Person 2 |
| `OFFENE-FRAGEN.md` | Fragen und Antworten | beide, nur ergänzen |
| `ENTSCHEIDUNGEN.md` | getroffene Entscheidungen | beide, nur Zeilen anhängen |
| `README.md` | dieses Protokoll | nur nach Eintrag in `ENTSCHEIDUNGEN.md` |

Die Statusdatei der anderen Seite nie bearbeiten. In `OFFENE-FRAGEN.md` keine bestehende Frage, keinen Vorschlag und keine fremde Antwort umschreiben. Neue Fragen unten anhängen.

## Antworten

Eine Antwort steht direkt unter der Frage, mit Datum und Uhrzeit in Europe/Vienna und dem Autor `Person 1` oder `Person 2`:

```text
Antwort Person 2 (2026-12-18 16:10, Wien): …
```

Ist die Frage entschieden, die Überschrift der Frage um `ERLEDIGT` ergänzen und die Entscheidung in einem Satz darunter festhalten. Dieselbe Entscheidung zusätzlich als Zeile in `ENTSCHEIDUNGEN.md` eintragen. Offene Fragen bleiben ohne `ERLEDIGT`.

## Änderungen nach `main`

Änderungen an `coordination/` gehen als kleine Commits direkt nach `main`. Ein solcher Commit fasst nur Dateien unter `coordination/` an. Vor dem Push auf den aktuellen `main` aufsetzen, damit die Statusdateien nicht gegeneinander laufen:

```bash
git fetch origin main
git rebase origin/main
git push origin main
```

Keine Schlüssel, keine Tokens und keine privaten Modellgedanken in diesen Ordner schreiben.
