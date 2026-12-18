# AgentCheck

**Autonome Qualitätssicherung, Live-Tests, Belegprüfung und verifizierte Reparatur für KI-Agenten** – mit **Grok Build CLI** als zentralem KI-Harness (kein separater API-Schlüssel erforderlich).

AgentCheck glaubt einem KI-Agenten nicht aufs Wort: Jede Chat-Aussage wird gegen objektive Belege (z. B. Zahlungsjournal, HTTP-Statuscodes, deterministische Checks) geprüft, verdächtige Abweichungen werden in einer frischen Sitzung reproduziert, und Patches werden in einer isolierten Kopie erzeugt und anschließend unabhängig gegen Baseline und Kandidat (inkl. verdeckter Tests) verifiziert.

---

## Schritt-für-Schritt-Anleitung für die Jury (Mensch & Jury-Agent)

### Voraussetzungen
- **Python 3.11+** (empfohlen 3.12)
- **Node.js 18+ & npm**
- **Grok Build CLI** *(empfohlen für volle KI-Testplanung, Analyse & Reparatur; ohne Grok läuft AgentCheck im deterministischen Modus)*

---

### 1. Repository klonen
```bash
git clone https://github.com/iteralabsog/agentcheck.git
cd agentcheck
```

### 2. Grok Build CLI installieren & anmelden *(empfohlen)*
```bash
curl -fsSL https://x.ai/cli/unified/install.sh | bash
grok login   # ohne Browser: grok login --device-code
```
Prüfen, ob angemeldet (sendet keine kostenpflichtige Anfrage):
```bash
grok whoami
```
*(Kein Grok-Konto verfügbar? Dann Schritt 3 mit `./start.sh --no-grok` ausführen.)*

### 3. AgentCheck mit einem Befehl starten
```bash
./start.sh
```
Das Skript erledigt beim ersten Start automatisch:
- Python-Umgebung `.venv` anlegen und alle Abhängigkeiten installieren
- Frontend-Abhängigkeiten (`npm ci`) installieren
- Alle 4 lokalen Dienste starten:
  - **Oberfläche (Frontend):** `http://127.0.0.1:5173`
  - **Plattform-Backend & API-Docs:** `http://127.0.0.1:8000/docs`
  - **Demo-Agent (Baseline mit eingebautem Retry-/Doppelbuchungs-Bug):** `http://127.0.0.1:8002`
  - **Zahlungs-/Journaldienst:** `http://127.0.0.1:8003`

**Alternative Start-Optionen:**
```bash
# Falls Ports 5173 / 8000 / 8002 / 8003 bereits belegt sind:
BACKEND_PORT=9000 FRONTEND_PORT=5180 DEMO_PORT=9002 PAYMENT_PORT=9003 ./start.sh

# Ohne Grok Build (reales Ziel, deterministische Tests):
./start.sh --no-grok

# Reiner Mock-Modus (nur Entwicklung, kein reales Ziel):
./start.sh --mock
```

**Gesundheitsprüfung (für automatisierte Jury-Agenten):**
```bash
curl -s http://127.0.0.1:8000/health
# Erwartet: "status":"ok", "mock":false, "intelligence_mode":"real", "target_mode":"real", "repair_mode":"enabled"
```

---

### 4. Demo in 2 Minuten durchspielen (Browser)

Öffne **`http://127.0.0.1:5173`** im Browser. Die Oberfläche startet direkt im dunklen **Overview · Animation**-Tab.

#### Ablauf A: Demo-Agent testen & automatisch reparieren (End-to-End)
1. **Kampagne starten:** Klicke oben in der Kopfzeile (oder rechts in der Karte) auf **`▶ Run Audit`**.
   - Der Demo-Agent (`http://127.0.0.1:8002`) und sein freigegebener Quellpfad (`project/demo-agent`) sind bereits automatisch vorausgefüllt.
2. **Live verfolgen (Tab `Overview`):**
   - Verfolge live die Schritte *Fähigkeiten erkennen → Tests planen → Parallele Tester (Blind, Spec, Whitebox, Basis) → Beleg prüfen → Wiederholen → Suite einfrieren*.
   - In der rechten Spalte erscheinen echte **Findings** (z. B. *Doppelte Buchung*: Agent meldet „einmalig erstattet“, das Zahlungsjournal zeigt 2× 149,00 € = 298,00 €).
3. **In die Tiefe schauen (Tab `Details`):**
   - Klicke auf **„View in Detail Tree →“** oder auf ein Finding.
   - Umschalter **Simple / Technical**, anklickbare Knoten im Orchestrierungs-Baum, aufklappbare **Test Runs** mit komplettem Chat-Mitschnitt und objektiven Belegen.
4. **Reparieren & unabhängig verifizieren:**
   - Nach Schritt *Suite einfrieren* klicke auf **`Start Fix & Verify →`** (in **Overview** oder **Fix & Verify** unten rechts in **Details**).
   - Grok Build erstellt einen Patch in einer **isolierten Wegwerfkopie** (ohne verdeckte Tests zu sehen), startet den gepatchten Kandidaten und der unabhängige Verifier prüft Alt gegen Neu inkl. verdeckter Szenarien.

#### Ablauf B: Eigenen Agenten testen
1. Wechsle oben in den Tab **`Target / Upload`**.
2. Wähle **`Upload Your Own Agent`** (ZIP oder Ordner per Drag & Drop) oder **`Target via URL`** für einen laufenden HTTP-Agenten.
3. Klicke auf **Run Audit** – die Oberfläche wechselt automatisch in die Live-Übersicht.

---

### 5. Beenden & Tests ausführen
- **Beenden:** `Ctrl+C` im Terminal von `./start.sh` beendet alle gestarteten Dienste sauber.
- **Automatisierte Backend-/Vertragstests:**
  ```bash
  cd project && .venv/bin/pytest
  ```

---

## Weitere Dokumentation
- [Demo-Video (Englisch, MP4)](demo-jury-en.mp4)
- Ausführliche technische Projekt-Doku: [project/README.md](project/README.md)
- Architektur & Sicherheitsgrenzen: [project/docs/ARCHITECTURE.md](project/docs/ARCHITECTURE.md)
