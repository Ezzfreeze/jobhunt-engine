"""Run one prompt through the AI tool the person already has, and get JSON back.

Providers: Claude Code (`claude -p`), OpenAI Codex (`codex exec`), Gemini CLI (`gemini -p`),
Google Antigravity (`agy -p`), Ollama (local HTTP) and any OpenAI-compatible `/chat/completions`
endpoint (`openai-compat`). Each is asked for JSON only; tools are not needed and the call runs in
an empty temporary folder so no project files are in reach.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request

from . import paths
from . import ai_detect

DEFAULT_TIMEOUT = 240


class AIError(RuntimeError):
    pass


def extract_json(text: str):
    """Pull the first JSON object/array out of a model reply (handles ``` fences and chatter)."""
    if text is None:
        raise AIError("empty reply")
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = t.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                ch = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                elif ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start:i + 1])
                        except ValueError:
                            break
            start = t.find(opener, start + 1)
    raise AIError("no JSON found in the reply")


class Provider:
    key = "base"
    name = "AI"
    local = False  # True = nothing leaves this computer

    def complete(self, prompt: str, timeout=DEFAULT_TIMEOUT) -> str:
        raise NotImplementedError

    def json(self, prompt: str, timeout=DEFAULT_TIMEOUT):
        return extract_json(self.complete(prompt, timeout))


class _CLIProvider(Provider):
    def __init__(self, exe, model=None):
        self.exe, self.model = exe, model

    def argv(self) -> list[str]:
        raise NotImplementedError

    def env(self) -> dict | None:
        return None

    def redact(self, text: str) -> str:
        return text

    def unwrap(self, stdout: str) -> str:
        return stdout

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        run_env = self.env()
        # ignore_cleanup_errors: on Windows a child the CLI spawned can still hold the folder for a moment
        # after it exits (WinError 32) - that must not throw away an answer we already have.
        with tempfile.TemporaryDirectory(prefix="legwork-ai-", dir=paths.tmp_dir(), ignore_cleanup_errors=True) as cwd:
            try:
                r = subprocess.run(self.argv(), input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=timeout, cwd=cwd, env=run_env)
            except subprocess.TimeoutExpired as e:
                raise AIError(f"{self.name} timed out after {timeout}s") from e
            except OSError as e:
                raise AIError(self.redact(f"could not start {self.name}: {e}")) from e
        if r.returncode != 0:
            raise AIError(self.redact(f"{self.name} exited {r.returncode}: {(r.stderr or r.stdout)[:300]}"))
        return self.unwrap(r.stdout)


class ClaudeProvider(_CLIProvider):
    key, name = "claude", "Claude Code"

    def __init__(self, exe, model=None, base_url=None, api_key_env=None):
        super().__init__(exe, model)
        self.base_url = (base_url or "").rstrip("/") or None
        self.api_key_env = api_key_env or None
        if self.base_url:
            self.key = "claude-gateway"
            self.name = f"Claude gateway ({model})" if model else "Claude gateway"

    def __repr__(self):
        return (f"{type(self).__name__}(model={self.model!r}, base_url={self.base_url!r}, "
                f"api_key_env={self.api_key_env!r})")

    def env(self) -> dict | None:
        if not self.base_url and not self.api_key_env:
            return None
        e = dict(os.environ)
        if self.api_key_env:
            api_key = os.environ.get(self.api_key_env)
            if not api_key:
                raise AIError(f"{self.api_key_env} is not set")
            e["ANTHROPIC_API_KEY"] = api_key
        if self.base_url:
            e["ANTHROPIC_BASE_URL"] = self.base_url
        return e

    def redact(self, text: str) -> str:
        if self.api_key_env:
            secret = os.environ.get(self.api_key_env)
            if secret and secret in text:
                return text.replace(secret, "[redacted]")
        return text

    def argv(self):
        a = [self.exe, "-p", "Follow the instructions in the input exactly. Reply with JSON only.",
             "--output-format", "json", "--disallowedTools", "Bash", "Edit", "Write", "WebFetch", "WebSearch"]
        return a + (["--model", self.model] if self.model else [])

    def unwrap(self, stdout):
        try:
            d = json.loads(stdout)
            if isinstance(d, dict) and "result" in d:
                if d.get("is_error"):
                    raise AIError(self.redact(f"Claude Code error: {str(d.get('result'))[:300]}"))
                return d["result"]
        except ValueError:
            pass
        return stdout


class CodexProvider(_CLIProvider):
    key, name = "codex", "OpenAI Codex"

    def argv(self):  # `codex exec -` reads the prompt from stdin
        a = [self.exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only"]
        return a + (["--model", self.model] if self.model else []) + ["-"]


class GeminiProvider(_CLIProvider):
    key, name = "gemini", "Gemini CLI"

    def argv(self):  # -p text is appended to stdin
        a = [self.exe, "-p", "Follow the instructions above exactly. Reply with JSON only.", "--approval-mode", "plan"]
        return a + (["-m", self.model] if self.model else [])


class AntigravityProvider(_CLIProvider):
    key, name = "antigravity", "Google Antigravity"

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        self._prompt = prompt
        self._timeout = int(timeout) if timeout else DEFAULT_TIMEOUT
        return super().complete("", timeout)

    def argv(self):  # agy takes the prompt as an argument in print mode
        a = [self.exe, "-p", self._prompt, "--mode", "plan", "--disable-slash-commands",
             "--print-timeout", f"{getattr(self, '_timeout', DEFAULT_TIMEOUT)}s", "--output-format", "text"]
        return a + (["--model", self.model] if self.model else [])


class OllamaProvider(Provider):
    key, name, local = "ollama", "Ollama (local)", True

    def __init__(self, model, url=None):
        self.model, self.url = model, (url or ai_detect.OLLAMA_URL)

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        body = json.dumps({"model": self.model, "prompt": prompt, "stream": False, "format": "json",
                           "options": {"temperature": 0}}).encode()
        req = urllib.request.Request(self.url + "/api/generate", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r).get("response", "")
        except Exception as e:
            raise AIError(f"Ollama ({self.model}) failed: {e}") from e


class OpenAICompatProvider(Provider):
    """Any OpenAI-compatible `/chat/completions` endpoint (a gateway, a proxy, a self-hosted server).

    The API key is read from the environment at call time and never stored on the instance, so it
    cannot leak into a config dump, a log line or a `repr()`.
    """
    key, name, local = "openai-compat", "OpenAI-compatible API", False

    def __init__(self, model, base_url, api_key_env="OPENAI_API_KEY"):
        self.model = model
        self.base_url = (base_url or "").rstrip("/")
        self.api_key_env = api_key_env or "OPENAI_API_KEY"

    def __repr__(self):
        # Never include the key: it is not held here, and this repr is the one thing that could carry it.
        return (f"{type(self).__name__}(model={self.model!r}, base_url={self.base_url!r}, "
                f"api_key_env={self.api_key_env!r})")

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        api_key = os.environ.get(self.api_key_env)
        if not api_key:
            raise AIError(f"{self.api_key_env} is not set")
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "system", "content": "Follow the instructions exactly. Reply with JSON only."},
                         {"role": "user", "content": prompt}],
            "temperature": 0,
        }).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body, method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
        try:
            from . import ai_routing   # carries the key: no redirects, capped read
            with ai_routing.open_authenticated(req, timeout) as r:
                raw = ai_routing.read_capped(r, 8 * 1024 * 1024)
        except urllib.error.HTTPError as e:
            # Status code + a short slice of the body only: never the request headers or the key.
            try:
                detail = e.read()[:200].decode("utf-8", "replace")
            except Exception:
                detail = ""
            msg = f"{self.name} HTTP {e.code}: {detail}".strip()
            raise AIError(msg.replace(api_key, "[redacted]") if api_key in msg else msg) from None
        except Exception as e:
            raise AIError(f"{self.name} request failed: {type(e).__name__}") from None
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            raise AIError(f"{self.name} returned a non-JSON reply") from None
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise AIError(f"{self.name} reply is missing choices[0].message.content") from None
        if not isinstance(content, str):
            raise AIError(f"{self.name} reply content is not a string")
        return content


class FakeProvider(Provider):
    """Deterministic stand-in for tests and `--provider fake`: answers from a script of replies,
    or from a function. With no script it returns an empty object."""
    key, name, local = "fake", "Fake AI (testing)", True

    def __init__(self, replies=None, fn=None):
        self.replies, self.fn, self.prompts = list(replies or []), fn, []

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        self.prompts.append(prompt)
        if self.fn:
            r = self.fn(prompt)
        elif self.replies:
            r = self.replies.pop(0)
        else:
            r = {}
        return r if isinstance(r, str) else json.dumps(r)


_CLASSES = {"claude": ClaudeProvider, "codex": CodexProvider, "gemini": GeminiProvider,
            "antigravity": AntigravityProvider}
ORDER = ["claude", "codex", "gemini", "antigravity", "ollama"]


def get(key: str, tools=None, model=None, base_url=None, api_key_env=None) -> Provider:
    """Build a provider by key (claude|claude-gateway|codex|gemini|antigravity|ollama|openai-compat|fake)."""
    if key == "fake":
        return FakeProvider(fn=_fake_from_env())
    if key == "openai-compat":
        if not base_url:
            raise AIError("openai-compat needs base_url")
        return OpenAICompatProvider(model, base_url, api_key_env or "OPENAI_API_KEY")
    if key == "claude-gateway":
        if not base_url or not model:
            raise AIError("claude-gateway needs base_url and model")
        tools = tools if tools is not None else ai_detect.detect(check_versions=False)
        t = next((x for x in tools if x.key == "claude" and x.found), None)
        exe = t.path if t else None
        if not exe:
            from . import dispatch
            exe = dispatch.worker_exe("claude")
        if not exe:
            raise AIError("claude is not installed (or not on PATH)")
        return ClaudeProvider(exe, model=model, base_url=base_url, api_key_env=api_key_env or "ANTHROPIC_API_KEY")
    tools = tools if tools is not None else ai_detect.detect(check_versions=False)
    t = next((x for x in tools if x.key == key and x.found), None)
    if key == "ollama":
        models = (t.models if t else []) or ai_detect.ollama_models()
        if not models and not model:
            raise AIError("Ollama is not running or has no models - `ollama pull llama3.1` first")
        return OllamaProvider(model or pick_ollama_model(models))
    if not t:
        raise AIError(f"{key} is not installed (or not on PATH)")
    return _CLASSES[key](t.path, model)


def pick_ollama_model(models: list[str]) -> str:
    prefs = ("qwen2.5", "llama3.1", "llama3", "mistral", "gemma", "hermes", "phi")
    for p in prefs:
        for m in models:
            if m.startswith(p) and "coder" not in m and "vl" not in m and ":cloud" not in m:
                return m
    return models[0]


def default_key(tools) -> str | None:
    found = {t.key for t in tools if t.found and t.headless}
    return next((k for k in ORDER if k in found), None)


def _fake_from_env():
    """`--provider fake` replies come from LEGWORK_FAKE_AI (a JSON file of {"cv":..,"questions":..,"mapping":..})."""
    from . import compat
    compat.apply_env_fallbacks()
    path = os.environ.get("LEGWORK_FAKE_AI")
    data = json.loads(open(path, encoding="utf-8").read()) if path else {}

    def fn(prompt):
        if "TASK: CV_EXTRACT" in prompt:
            return data.get("cv", {})
        if "TASK: INTERVIEW_QUESTIONS" in prompt:
            return data.get("questions", {"questions": []})
        if "TASK: INTERVIEW_MAPPING" in prompt:
            return data.get("mapping", {})
        if "TASK: COVER_REVIEW" in prompt:
            return data.get("cover_review", {"issues": []})
        if "TASK: COVER_DRAFT" in prompt:
            return data.get("cover_draft", {})
        if "TASK: ADVERT_READ" in prompt:
            return data.get("advert", {"likelihood": 50, "reason": "fake read"})
        return {}
    return fn
