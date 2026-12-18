#!/usr/bin/env python3
"""Write the FastAPI sample agent (Termin-Assistent) as data/sample-agent.zip.

Usage: python scripts/make_sample_agent_zip.py [output.zip]
Upload it in the AgentCheck UI or via
  curl -X POST -H 'Content-Type: application/zip' -H 'X-Filename: sample-agent.zip' \
       --data-binary @data/sample-agent.zip http://127.0.0.1:8000/api/agents/upload
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SAMPLE = PROJECT / "intelligence" / "tests" / "sample_agents" / "termin_assistent"


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT / "data" / "sample-agent.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SAMPLE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, f"termin-assistent/{path.relative_to(SAMPLE).as_posix()}")
    print(f"Geschrieben: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
