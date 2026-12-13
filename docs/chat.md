# Chat panel internals

User-facing docs: [AI_ASSISTANTS.md → Chat panel](AI_ASSISTANTS.md#chat-panel) and [BUG_REPORTS.md](BUG_REPORTS.md). This page is for contributors.

## Shape

```
browser panel (chat_panel.py)  --fetch POST + X-JobHunt-Token-->  app.py /chat/*  --web_guard-->  chat.Chat
                                                                                            |
             one worker thread per turn, 1 active turn globally -----------------------------+
             |                 |                                  |
        ClaudeChat        OllamaChat                    Codex/Gemini/AgyChat
   (jobhunt mcp --profile chat) (in-process tool loop)   (context pack + jobhunt-action blocks)
             \_________________|__________________________________/
                               chat_tools.call()  <- the one enforcement point (schemas, taint, caps)
                               |                \
                        read tools        propose tools -> proposals.py (cards; applied only on a click)
```

| Module | Role |
|---|---|
| `web_guard.py` | Host check on every route (421); for `/chat/*` and `/clientlog`: exact Origin, `Sec-Fetch-Site`, per-start token, JSON content type, 64 KB / 16 KB body caps, rate limits |
| `chat.py` | Turn registry, NDJSON event buffer (2,000 events, kept 10 min), prompts, history (Legwork-owned, ≤24,000 chars), timeouts, cancel |
| `chat_providers.py` | Adapters, `--help` capability probe (`CAPS`), isolation checks, process-tree kill, action-block parser, `FakeChat` |
| `chat_tools.py` | Tool registry, `<untrusted>` wrapping, taint, `chrome_doctor()`, help topics |
| `proposals.py` | Allowlist, validation, impact preview, apply (backup + temp file + `os.replace` under a lock), undo, expiry |
| `chat_store.py` | `data/chat.db` (WAL): conversations, messages, turns, proposals, audit, consent, viewer choice, bug-report drafts |
| `errlog.py`, `redact.py`, `bugreport.py` | Error log, redaction + leak scan, `jobhunt-bug/1` reports and the issue-form URL |
| `chat_panel.py` | Panel HTML/CSS/JS; markdown-lite rendered with `textContent` only |

## Provider isolation

Chat is disabled for a provider unless every condition holds; the `--help` output is parsed once per executable.

- **Claude Code:** `-p --output-format stream-json --verbose --include-partial-messages --strict-mcp-config --mcp-config data/chat/mcp-chat.json --tools "" --no-chrome --no-session-persistence --allowedTools mcp__jobhunt_chat__<each tool> --disallowedTools Bash PowerShell Read Glob Grep Edit Write MultiEdit NotebookEdit WebFetch WebSearch Task Agent`. The prompt goes on stdin. Never `--chrome`, `--bg`, `--permission-mode` or a skip-permissions flag. If the `system/init` event lists any tool other than `mcp__jobhunt_chat__*` (or the two MCP resource readers), the turn stops with `isolation_failed`.
- **Ollama:** loopback URL only; `/api/show` decides native tools vs context mode; at most 6 tool calls per message.
- **Codex:** `exec --json --skip-git-repo-check --sandbox read-only -c approval_policy="never" -c mcp_servers={} -` (needs `-c`, `--sandbox`, `--json` in `codex exec --help`). The read-only sandbox still lets Codex's shell READ files, so Codex (and Gemini, whose plan mode keeps read_file / web_fetch) stays off until the person opts in; context CLIs run without the `JOBHUNT_*` variables.
- **Gemini:** `-p … --approval-mode plan [--output-format stream-json] [--extensions none] --allowed-mcp-server-names __jobhunt_none__`.
- **Antigravity:** `-p <prompt ≤20,000 chars> --mode plan --output-format text`; off until the viewer opts in, because MCP isolation can't be confirmed.

Every turn runs in a fresh empty temp folder. Windows: `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` and `taskkill /T /F` on cancel; POSIX: new session, `killpg`.

Recorded `--help` outputs live in `tests/fixtures/help/` (Claude Code 2.1.333, Gemini CLI, agy; the Codex one is synthetic because Codex wasn't installed when they were recorded - re-record it before relying on Codex chat).

## Action blocks (context mode)

```jobhunt-action
{"propose":"settings","ops":[{"op":"set","path":"salary.floor","value":28000}],"reason":"..."}
```

`propose` ∈ `settings | apply_handoff | automation | bug_report`. Blocks are stripped from the visible text, blocks inside `<untrusted>` are ignored, at most 3 per reply, and one malformed block gets one retry. A block only ever creates a card.

## HTTP API

All `POST`, JSON in and out, guarded as above.

| Endpoint | Body | Returns |
|---|---|---|
| `/chat/state` | `{conv_id?}` | provider, providers, consent, messages, proposals, active turn, limits, background hand-offs |
| `/chat/send` | `{conv_id?, text ≤4000, page:{name, job_id?}}` | 202 `{conv_id, turn_id}` · 409 busy · 412 consent · 429 · 503 no provider |
| `/chat/stream` | `{turn_id, after?}` | NDJSON until `done`/`error`; replays after `after`; a newer reader replaces an older one; `{"e":"ping"}` every 15 s |
| `/chat/cancel` | `{turn_id}` | `{ok}` |
| `/chat/proposal` | `{proposal_id, decision: apply\|dismiss\|undo}` | `{ok, proposal, effect}`; 409 read-only / stale / expired |
| `/chat/consent`, `/chat/provider`, `/chat/new`, `/chat/clear` | | |
| `/chat/doctor`, `/chat/help` | | work without an AI |
| `/chat/report/draft`, `/chat/report/recheck`, `/chat/report/url` | | redacted `jobhunt-bug/1`; `url` refuses until `leak_ok` |
| `/clientlog` | `{message, source, line, col, stack, page}` | `{error_id}` |

Stream events: `status`, `tool`, `notice`, `delta`, `proposal`, `impact`, `report`, `error`, `done`. Deltas aren't stored; finished messages, tool rows, proposals and errors are.

## Layout

The panel is a third grid column (`--chat-w`, 320–560 px, default 380) when the window is at least 1600 px wide, so pages keep about 980 px. Narrower windows get an overlay drawer with a scrim; at 640 px and below, a full-screen sheet and a floating button. Closed, it is a 44 px rail with a status dot. A pre-paint script sets `html[data-chat]` so nothing flashes.

## Testing

`tests/test_chat*.py`, `test_proposals.py`, `test_web_guard.py`, `test_errlog.py`, `test_redact.py`, `test_bugreport.py`. They use `FakeChat`, `tests/fixtures/fake_claude.py` (replays `claude_stream.jsonl` through the real Claude adapter) and a stub Ollama server. `conftest.py` fakes `HOME`, `USERPROFILE` and `APPDATA` for every test.

To try the panel without an AI: `JOBHUNT_FAKE_CHAT=script.json jobhunt serve --port 8799` against a `jobhunt demo` home, where `script.json` is a list of turns (see `FakeChat`), or `{"as": "claude", "local": false, "turns": [...]}` to label it like Claude for screenshots.

## Known gaps

- The flags above were checked against the installed CLIs' `--help`, not against live chats. Before release, run one real turn per provider and confirm the Claude `init` tool list passes the isolation check.
- `/action` still accepts requests without the token (it has the Host and Origin checks). Requiring the token there, and a CSP nonce, is a follow-up.
- Help mode has no offline "intent" parsing: without an AI, settings are changed in `preferences.json` as before.
