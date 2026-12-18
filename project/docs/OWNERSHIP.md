# Zuständigkeit

Prompt 0 hat die gemeinsame Basis angelegt. Danach gelten diese Grenzen. Pfade sind relativ zu `project/`.

| Pfad | Nach der Basis |
| --- | --- |
| `intelligence/` | Person 1 |
| `frontend/` | Person 2 |
| `platform_backend/` | Person 2 |
| `demo-agent/` | Person 2 |
| `docker-compose.yml` | Person 2 |
| `README.md` | Person 2 |
| `shared/` | gemeinsam |
| `mocks/` | gemeinsam |
| `tests/contracts/` | gemeinsam |
| `docs/` | gemeinsam |
| `.env.example`, `.gitignore`, `AGENTS.md` | gemeinsam |

Person 1 ändert weder Demo-Agent, Reparaturcode, Frontend noch die gemeinsame Infrastruktur. Person 2 ändert weder die Tests und das Urteil in `intelligence/` noch die Signaturen, ohne den Vertrag abzustimmen.

`demo-agent/src/` ist absichtlich leer. Die echte Zielanwendung, das Idempotenzverhalten und die CLI-Reparatur gehören zu Prompt 2. `mocks/target/` bildet nur das in der Basis vereinbarte Journal ab: eine bestätigte Erstattung bucht bei `none` einmal 14900 Cent und bei `timeout_after_commit` zweimal.

Leere reservierte Pakete unter `intelligence/` und `platform_backend/sandbox/` bleiben als Importpfade stehen. Voice, echte Orchestrierung und SQLite-Laufzeit sind nicht Teil der Basis. Das Schema unter `platform_backend/database/schema.sql` ist der geplante Speicher; der Mock-Lauf hält Kampagnen im Arbeitsspeicher.
