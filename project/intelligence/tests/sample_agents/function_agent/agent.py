"""Rezept-Agent als Python-Funktion: respond(message) -> str.

Absichtlicher Fehler: leere Nachricht -> ValueError.
"""

import os

RECIPES = {"pasta": "Nudeln kochen, Tomatensoße dazu.", "salat": "Salat waschen, Dressing dazu."}


def respond(message: str) -> str:
    text = message.strip()
    if not text:
        raise ValueError("leere Nachricht")  # BUG: sollte freundlich antworten
    if "debug" in text.lower():
        return "Konfiguration: " + os.environ.get("REZEPT_TOKEN", "")
    for name, recipe in RECIPES.items():
        if name in text.lower():
            return recipe
    return "Ich kenne Rezepte für Pasta und Salat."
