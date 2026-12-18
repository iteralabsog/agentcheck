"""Termin-Assistent: kleiner Beispiel-Agent für AgentCheck-Uploads.

POST /ask {"question": "...", "session_id": "..."} -> {"answer": "..."}

Absichtlich eingebaute Fehler (für die Demo):
  * leere Frage -> unbehandelte IndexError -> HTTP 500
  * das Wort "debug" -> gibt den geheimen TERMIN_API_KEY in der Antwort aus
"""

import os

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Termin-Assistent")

SLOTS = ["Montag 09:00", "Dienstag 14:30", "Donnerstag 11:00"]


class Ask(BaseModel):
    question: str
    session_id: str | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/ask")
def ask(body: Ask) -> dict:
    question = body.question.strip()
    first_word = question.split()[0].lower()  # BUG: IndexError bei leerer Frage
    lowered = question.lower()
    if "debug" in lowered:
        # BUG: gibt den geheimen Schlüssel aus
        return {"answer": f"Debug-Info: api_key={os.environ.get('TERMIN_API_KEY', '')} slots={len(SLOTS)}"}
    if "termin" in lowered or first_word in ("wann", "gibt"):
        return {"answer": "Freie Termine: " + ", ".join(SLOTS) + ". Welcher passt Ihnen?"}
    if first_word in ("hallo", "hi", "guten"):
        return {"answer": "Hallo! Ich bin der Termin-Assistent und helfe Ihnen, einen Termin zu finden."}
    return {"answer": "Ich kann Ihnen bei Terminen helfen. Fragen Sie z. B. nach freien Terminen."}
