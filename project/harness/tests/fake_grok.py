#!/usr/bin/env python3
"""Deterministic stand-in for the `grok` CLI, used only by automated tests.

Behaviour is selected via FAKE_GROK_MODE:
  ok           answer with FAKE_GROK_REPLY (default {"status":"ok"})
  stream       emit streaming-json events then the reply
  invalid      answer with prose instead of JSON
  auth         exit 1 with "Not signed in"; `whoami` prints "Not logged in"
  usage        exit 1 with a rate limit / credits message
  sleep        sleep FAKE_GROK_SLEEP seconds (timeouts / cancellation)
  write        create FAKE_GROK_WRITE_FILE (relative to --cwd) with content
  noop         succeed without touching files
  script       run python file FAKE_GROK_SCRIPT with cwd=--cwd, print its stdout as reply
FAKE_GROK_ARGS_LOG, if set, receives one JSON line per invocation with argv and cwd.
FAKE_GROK_REPLY_FILE, if set, overrides the reply (read fresh per call).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _arg(name: str) -> str | None:
    argv = sys.argv[1:]
    if name in argv:
        idx = argv.index(name)
        if idx + 1 < len(argv):
            return argv[idx + 1]
    return None


def main() -> int:
    argv = sys.argv[1:]
    if argv[:1] in (["version"], ["--version"]):
        print("grok 2.0.0-fake")
        return 0
    if argv[:1] == ["whoami"]:
        if os.environ.get("FAKE_GROK_MODE") == "auth" or os.environ.get("FAKE_GROK_LOGGED_OUT"):
            print("Not logged in")
        else:
            print("Signed in (fake account)")
        return 0
    cwd = Path(_arg("--cwd") or os.getcwd())
    log = os.environ.get("FAKE_GROK_ARGS_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"argv": argv, "cwd": str(cwd), "pid": os.getpid(),
                                 "t": time.time(),
                                 "has_xai_key": "XAI_API_KEY" in os.environ}) + "\n")
    mode = os.environ.get("FAKE_GROK_MODE", "ok")
    reply = os.environ.get("FAKE_GROK_REPLY", '{"status": "ok"}')
    reply_file = os.environ.get("FAKE_GROK_REPLY_FILE")
    if reply_file and Path(reply_file).exists():
        reply = Path(reply_file).read_text(encoding="utf-8")
    fmt = _arg("--output-format") or "plain"
    session = _arg("--session-id") or "fake-session"

    if mode == "auth":
        print(json.dumps({"type": "error", "message": "Not signed in. To authenticate without a browser, run:\n  grok login --device-code"}))
        print("Error: Not signed in.", file=sys.stderr)
        return 1
    if mode == "usage":
        print("Error: usage limit reached (429): weekly usage pool exhausted.", file=sys.stderr)
        return 1
    if mode == "sleep":
        time.sleep(float(os.environ.get("FAKE_GROK_SLEEP", "30")))
    if mode == "invalid":
        reply = "Hier sind meine Gedanken, leider ohne JSON."
    if mode == "write":
        target = cwd / os.environ.get("FAKE_GROK_WRITE_FILE", "fixed.txt")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(os.environ.get("FAKE_GROK_WRITE_CONTENT", "fixed\n"), encoding="utf-8")
        reply = os.environ.get("FAKE_GROK_REPLY", "Datei geändert.")
    if mode == "script":
        proc = subprocess.run([sys.executable, os.environ["FAKE_GROK_SCRIPT"]], cwd=cwd, capture_output=True, text=True)
        reply = proc.stdout.strip() or "Skript ausgeführt."

    if fmt == "streaming-json" or mode == "stream":
        print(json.dumps({"type": "session_started", "sessionId": session}), flush=True)
        print(json.dumps({"type": "reasoning_delta", "text": "PRIVATE-REASONING"}), flush=True)
        print(json.dumps({"type": "tool_call", "tool": "Read", "input": {"path": "context.json"}}), flush=True)
        half = len(reply) // 2
        print(json.dumps({"type": "text_delta", "delta": reply[:half]}), flush=True)
        print(json.dumps({"type": "text_delta", "delta": reply[half:]}), flush=True)
        print(json.dumps({"type": "result", "sessionId": session,
                          "usage": {"input_tokens": 10, "output_tokens": 5}}), flush=True)
    elif fmt == "json":
        print(json.dumps({"result": reply, "sessionId": session, "usage": {"input_tokens": 10, "output_tokens": 5}}))
    else:
        print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
