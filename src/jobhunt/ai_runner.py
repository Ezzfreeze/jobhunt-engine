"""Run one prompt through the AI tool the person already has, and get JSON back.

Providers: Claude Code (`claude -p`), OpenAI Codex (`codex exec`), Gemini CLI (`gemini -p`),
Google Antigravity (`agy -p`) and Ollama (local HTTP). Each is asked for JSON only; tools are not
needed and the call runs in an empty temporary folder so no project files are in reach.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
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

    def unwrap(self, stdout: str) -> str:
        return stdout

    def complete(self, prompt, timeout=DEFAULT_TIMEOUT):
        # ignore_cleanup_errors: on Windows a child the CLI spawned can still hold the folder for a moment
        # after it exits (WinError 32) - that must not throw away an answer we already have.
        with tempfile.TemporaryDirectory(prefix="jobhunt-ai-", dir=paths.tmp_dir(), ignore_cleanup_errors=True) as cwd:
            try:
                r = subprocess.run(self.argv(), input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=timeout, cwd=cwd)
            except subprocess.TimeoutExpired as e:
                raise AIError(f"{self.name} timed out after {timeout}s") from e
            except OSError as e:
                raise AIError(f"could not start {self.name}: {e}") from e
        if r.returncode != 0:
            raise AIError(f"{self.name} exited {r.returncode}: {(r.stderr or r.stdout)[:300]}")
        return self.unwrap(r.stdout)


class ClaudeProvider(_CLIProvider):
    key, name = "claude", "Claude Code"

    def argv(self):
        a = [self.exe, "-p", "Follow the instructions in the input exactly. Reply with JSON only.",
             "--output-format", "json", "--disallowedTools", "Bash", "Edit", "Write", "WebFetch", "WebSearch"]
        return a + (["--model", self.model] if self.model else [])

    def unwrap(self, stdout):
        try:
            d = json.loads(stdout)
            if isinstance(d, dict) and "result" in d:
                if d.get("is_error"):
                    raise AIError(f"Claude Code error: {str(d.get('result'))[:300]}")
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
        return super().complete("", timeout)

    def argv(self):  # agy takes the prompt as an argument in print mode
        a = [self.exe, "-p", self._prompt, "--mode", "plan", "--output-format", "text"]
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


def get(key: str, tools=None, model=None) -> Provider:
    """Build a provider by key (claude|codex|gemini|antigravity|ollama|fake)."""
    if key == "fake":
        return FakeProvider(fn=_fake_from_env())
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
    """`--provider fake` replies come from JOBHUNT_FAKE_AI (a JSON file of {"cv":..,"questions":..,"mapping":..})."""
    path = os.environ.get("JOBHUNT_FAKE_AI")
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
