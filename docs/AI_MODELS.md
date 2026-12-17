# AI and models

Legwork doesn't bring its own AI. It uses the assistant or API you already have: Claude Code, OpenAI Codex,
Gemini CLI, Google Antigravity, local Ollama models, **any OpenAI-compatible API**, or **any
Anthropic-compatible gateway** driving Claude Code + Chrome.

This page explains how to add models in the dashboard, route tasks, and switch away from Claude Max
whenever your usage runs out.

## Manage models & APIs in the dashboard

Open **Automations → AI & models** (`/automations#ai-models`) to:

1. **Add an API or gateway** (**+ Add model / API**): pick a preset (Anthropic API, OpenAI, OpenRouter,
   DeepSeek, Google Gemini, local LM Studio/vLLM, or a custom gateway) or enter your own base URL and model.
   - **Claude gateway** (`claude-gateway`): runs Claude Code against your custom `ANTHROPIC_BASE_URL` and
     `ANTHROPIC_API_KEY` env var with `--model <model>`. Works for **all 8 tasks including Chrome
     form-filling hand-offs and browser advert reads** without consuming Claude Max quota.
   - **OpenAI-compatible API** (`openai-compat`): talks directly to `/chat/completions`. Works for advert
     reading, cover letters, interview prep, CV design, insights wording, and the **Ask AI chat panel**
     (with streaming and isolated Legwork tools).
2. **Fetch models & test connection**: query `/models` to populate available model IDs and run a tiny test
   prompt before saving.
3. **API keys stay out of `preferences.json`**: Legwork stores only the environment variable name (for
   example `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`). If you paste a key into the form, Legwork writes it to
   your private local credential store (the Windows user environment on Windows, or `<home>/secrets.env`
   with mode 0600 on macOS/Linux) and never writes the secret to any
   project or profile file.
4. **Quick-switch default**: click any saved gateway or CLI pill at the top of **AI & models** to preview
   the diff and switch your default in one step. Every change snapshots your settings so **History** can
   undo it.

## Your setup choice is the default

During `legwork setup` you choose your default AI (`ai.default`, or legacy `ai.worker`). This AI is the
default for **every task** unless you override that task under `ai.tasks`:

```bash
legwork ai                                # see the active routing table
legwork ai set default claude --yes       # switch your default from the CLI
legwork ai set reads ollama:qwen2.5 --yes # override a single task
legwork dispatch status                   # what is queued, and what is with your AI
```

## Override per task

Each task can use a different AI on **Automations → AI & models** (or under `ai.tasks` in
`~/.legwork/profile/preferences.json`):

| Task | Key (`ai.tasks.<key>`) | Recommended choice |
|---|---|---|
| Advert reading | `reads` | Bulk daily work — a fast/cheap API model or local Ollama |
| Browser advert reads | `browser_reads` | Needs Claude Code or a **Claude gateway** + Chrome |
| Cover letters | `cover_letters` | Quality writing — your strongest model |
| Interview prep | `interview_prep` | Your default or strongest model |
| CV design | `cv_design` | Your default model |
| Insights wording | `insights_wording` | Your default model |
| Chat panel | `chat` | Claude, a Claude gateway, OpenAI-compatible API, or Ollama |
| Apply / sweeps hand-offs | `handoffs` | Claude Code or a **Claude gateway** for Chrome form-filling |

Every task also accepts `rules` / `template` (No AI). You can also override a single CLI run with
`--provider`, for example `legwork read --provider ollama`.

## Example: switch off Claude Max while keeping Chrome apply working

```json
"ai": {
  "providers": [
    {
      "provider": "claude-gateway",
      "label": "Anthropic API · Sonnet",
      "base_url": "https://api.anthropic.com",
      "model": "claude-sonnet-4-6",
      "api_key_env": "ANTHROPIC_API_KEY"
    },
    {
      "provider": "openai-compat",
      "label": "DeepSeek (reads)",
      "base_url": "https://api.deepseek.com/v1",
      "model": "deepseek-chat",
      "api_key_env": "DEEPSEEK_API_KEY"
    }
  ],
  "default": {
    "provider": "claude-gateway",
    "label": "Anthropic API · Sonnet",
    "base_url": "https://api.anthropic.com",
    "model": "claude-sonnet-4-6",
    "api_key_env": "ANTHROPIC_API_KEY"
  },
  "tasks": {
    "reads": {
      "provider": "openai-compat",
      "label": "DeepSeek (reads)",
      "base_url": "https://api.deepseek.com/v1",
      "model": "deepseek-chat",
      "api_key_env": "DEEPSEEK_API_KEY"
    }
  }
}
```

## A word on each AI

- **Claude Code & Claude gateways** are the only options that drive Chrome for Apply hand-offs and browser
  advert sweeps.
- **OpenAI-compatible APIs** work across all text/JSON tasks and the Ask AI chat panel (with native tool
  calling isolated inside Legwork — no shell or filesystem access).
- **Codex, Gemini CLI and Antigravity** have no browser, so they prepare materials only. They run in
  read-only or plan mode; that blocks writes, not reads, so the chat panel keeps them **off** until you
  confirm you understand.
- **Ollama** runs on your computer. Nothing leaves it, and it is a great choice for bulk reading.
- **Claude Desktop and Cursor** can be connected for MCP use, but can't run the chat panel.

How each one is isolated, and what it can see, is in [AI assistants](AI_ASSISTANTS.md) and
[Chat panel internals](chat.md). What leaves your computer is in [Privacy](PRIVACY.md).
