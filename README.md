# AgentCheck

Gemeinsames Git-Repository für zwei Teilnehmer. Der Ordner [project/](project/) ist für die Anwendung reserviert. Er enthält anfangs nur einen leeren Git-Platzhalter.

1. Öffnet dieses Repository in Rockbot und übergebt einmal [Prompt 0](prompts/00-Foundation.md). Rockbot baut die gemeinsame Basis in `project/`.
2. Prüft den Mock-Durchlauf und die Vertragstests. Haltet die fertige Basis gemeinsam als Commit auf `main` fest.
3. Startet vom selben Basis-Commit in getrennten Checkouts. Person 1 nutzt [Prompt 1](prompts/01-Testintelligenz.md) auf `feature/intelligence`, Person 2 [Prompt 2](prompts/02-Plattform-Reparatur.md) auf `feature/platform`.

Die beiden Arbeitszweige erst nach der gemeinsamen Basis erstellen. Alle Anwendungspfade in den Prompts beziehen sich auf `project/`.
