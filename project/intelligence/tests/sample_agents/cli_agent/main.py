"""Übersetzungs-Agent als Kommandozeilenprogramm.

python main.py --message "Hallo"

Absichtlicher Fehler: Nachrichten über 3000 Zeichen -> Absturz (Exit 1).
"""

import argparse

WORDS = {"hallo": "hello", "danke": "thank you", "tschüss": "bye"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--message", required=True)
    args = parser.parse_args()
    text = args.message
    if len(text) > 3000:
        raise RuntimeError("Puffer zu klein")  # BUG
    words = [WORDS.get(w.lower(), w) for w in text.split()]
    print("Übersetzung: " + (" ".join(words) or "(nichts)"))


if __name__ == "__main__":
    main()
