# AI and models

Legwork doesn't bring its own AI. It uses the assistant you already have: Claude Code, OpenAI Codex, Gemini
CLI, Google Antigravity, or a local Ollama model. You can also read adverts through any service that speaks
the OpenAI API.

This page explains which AI does which job, and how to change it.

> **Coming in the next release:** a single **AI & models** page where you pick one AI per task in the
> dashboard. Today you set the same thing in `preferences.json`.

## Your setup choice is the default

During `jobhunt setup` you choose the AI that Legwork hands work to. That choice is **`ai.worker`**:

```json
"ai": { "worker": "claude" }
```

Values are `claude`, `codex`, `gemini`, `antigravity`, or `none` (keep tasks queued for you to run by
hand). If you don't set it, Legwork uses the first one it finds, in this order: Claude Code, Codex, Gemini
CLI, Antigravity.

This AI is the default for **every task** that needs one: reading adverts, drafting CVs and letters,
building prep packs, reading a new CV, and the chat panel - unless you override that task.

```bash
jobhunt ai                      # what's installed, and is Legwork connected?
jobhunt setup --connect all     # connect the tools you choose
jobhunt dispatch status         # what is queued, and what is with your AI
```

## Override per task

Each task can use a different AI. Add the key to `~/.jobhunt/profile/preferences.json`:

| Task | Key | If you don't set it |
|---|---|---|
| Advert reading | `review.provider` (+ `review.model`) | Your hand-off AI |
| Cover letters | `cover.provider` (+ `cover.model`) | `review.provider`, else your hand-off AI |
| CV Studio designs | `cv.design_provider` | Your advert-reading AI, else your hand-off AI |
| Interview prep | `interview_prep.provider` | Your advert-reading AI, else your hand-off AI |
| Insights wording | `insights.provider` | `review.provider`, else your hand-off AI |
| Chat panel | `chat.provider` (`null` = hand-off AI) | Your hand-off AI |

`review.provider` accepts `claude`, `codex`, `gemini`, `antigravity`, `ollama`, `openai-compat`, or `rules`
(no AI at all). `cover.provider` also accepts `template` for a structured letter with no AI.

You can also override one run from the terminal with `--provider`, for example
`jobhunt read --provider ollama`.

The full chain Legwork follows is: an explicit `--provider` flag, then the task's own key, then
`review.provider`, then `ai.worker`, then the first tool it finds. `none` and `rules` mean no AI for that
task.

## Recommended delegation

Adverts are bulky and cheap to read. Application material is small and matters more. Spend your best AI
where it counts:

| Job | Good choice | Why |
|---|---|---|
| Bulk advert reading | `ollama` or `rules` | Hundreds of adverts a day, and a local model costs nothing and never leaves your computer |
| Cover letters and prep packs | Your main AI | These are the words an employer reads. Use the strongest one you have |
| CV Studio designs | Your main AI | A design is a one-off creative task |
| Chat panel | Your main AI | You want the best answers when you are thinking something through |
| A managed gateway | `openai-compat` | Route through a self-hosted server or a proxy with one key |

Example: read for free, draft with Claude.

```json
"review": { "provider": "ollama", "model": "qwen2.5:14b", "daily_cap": 60 },
"cover":  { "provider": "claude" },
"ai":     { "worker": "claude" }
```

## A word on each AI

- **Claude Code** is the only one that can drive Chrome for an Apply hand-off, and the only one that can
  read adverts that block a plain fetch through the browser sweep.
- **Codex, Gemini CLI and Antigravity** have no browser, so they prepare the materials. They run in
  read-only or plan mode; that blocks writes, not reads, so the chat panel keeps them **off** until you
  confirm you understand.
- **Ollama** runs on your computer. Nothing leaves it, and it is the right choice for bulk reading.
- **Claude Desktop and Cursor** can be connected for MCP use, but can't run the chat panel.

How each one is isolated, and what it can see, is in [AI assistants](AI_ASSISTANTS.md) and
[Chat panel internals](chat.md). What leaves your computer is in [Privacy](PRIVACY.md).
