"""Stand-in for the `claude` CLI in tests: answers --help from the recorded fixture, otherwise
replays a recorded stream-json transcript. Records its argv and stdin to FAKE_CLAUDE_LOG.

  FAKE_CLAUDE_STREAM  path of a .jsonl transcript to replay (default: claude_stream.jsonl)
  FAKE_CLAUDE_INIT_TOOLS  comma list to replace the init event's tools (isolation tests)
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

if "--help" in sys.argv:
    print((HERE / "help" / "claude_help.txt").read_text(encoding="utf-8"))
    sys.exit(0)
stdin = sys.stdin.read()
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    Path(log).write_text(json.dumps({"argv": sys.argv[1:], "stdin": stdin}), encoding="utf-8")
for line in Path(os.environ.get("FAKE_CLAUDE_STREAM") or HERE / "claude_stream.jsonl").read_text(encoding="utf-8").splitlines():
    ev = json.loads(line)
    if ev.get("subtype") == "init" and os.environ.get("FAKE_CLAUDE_INIT_TOOLS"):
        ev["tools"] = os.environ["FAKE_CLAUDE_INIT_TOOLS"].split(",")
    print(json.dumps(ev), flush=True)
