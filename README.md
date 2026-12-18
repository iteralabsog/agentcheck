# AgentCheck

Gemeinsames Git-Repository für zwei Teilnehmer. Die geprüfte Foundation im Ordner [project/](project/) enthält die gemeinsamen Verträge, die lokalen Mocks und die startfähige Plattform.

1. Beide Teilnehmer klonen dieses Repository und lesen die [Startanleitung](project/README.md).
2. Person 1 wechselt mit `git switch feature/intelligence` auf ihren Entwicklungszweig und verwendet [Prompt 1](prompts/01-Testintelligenz.md).
3. Person 2 wechselt mit `git switch feature/platform` auf ihren Entwicklungszweig und verwendet [Prompt 2](prompts/02-Plattform-Reparatur.md).
4. Beide starten die lokalen Dienste und führen die Vertragstests aus. Die Rollen starten vom selben Foundation-Commit auf `main`.

[Prompt 0](prompts/00-Foundation.md) dokumentiert die Anforderungen an die gemeinsame Basis. Alle Anwendungspfade in den Prompts beziehen sich auf `project/`.
