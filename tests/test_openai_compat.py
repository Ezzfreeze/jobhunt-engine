"""The generic OpenAI-compatible provider and its use by advert reading.

Network-free: `urllib.request.urlopen` is always monkeypatched, so no test opens a socket.
"""
import io
import json
import urllib.error
import urllib.request

import pytest

from legwork import advert_read, ai_runner

BASE = "https://api.example.com/v1"
SECRET = "sk-test-DO-NOT-LEAK-9f3c"


class _Resp:
    """Minimal stand-in for the object `urlopen` returns: a context manager with `.read()`."""

    def __init__(self, payload, raw=None):
        self._body = raw if raw is not None else json.dumps(payload).encode("utf-8")

    def read(self, *a):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code=401, body=b'{"error": "nope"}'):
    return urllib.error.HTTPError(BASE, code, "Unauthorized", {},
                                  io.BytesIO(body))


def _provider(**kw):
    kw.setdefault("model", "gw-model")
    kw.setdefault("base_url", BASE)
    return ai_runner.OpenAICompatProvider(**kw)


def test_success_returns_the_message_content(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["req"], seen["timeout"] = req, timeout
        return _Resp({"choices": [{"message": {"role": "assistant", "content": '{"likelihood": 50}'}}]})

    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert _provider(api_key_env="MY_GATEWAY_KEY").complete("read this advert", timeout=7) == '{"likelihood": 50}'

    req = seen["req"]
    assert req.full_url == BASE + "/chat/completions" and req.get_method() == "POST"
    assert req.get_header("Authorization") == f"Bearer {SECRET}"
    assert req.get_header("Content-type") == "application/json"
    assert seen["timeout"] == 7
    body = json.loads(req.data.decode("utf-8"))
    assert body["model"] == "gw-model" and body["temperature"] == 0
    assert body["messages"][0]["role"] == "system" and "JSON only" in body["messages"][0]["content"]
    assert body["messages"][1] == {"role": "user", "content": "read this advert"}


def test_trailing_slash_on_base_url_is_not_doubled(monkeypatch):
    seen = {}
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: (seen.setdefault("url", req.full_url), _Resp({}))[1])
    with pytest.raises(ai_runner.AIError):
        _provider(base_url=BASE + "/", api_key_env="MY_GATEWAY_KEY").complete("p")
    assert seen["url"] == BASE + "/chat/completions"


def test_missing_env_var_raises_and_names_the_variable(monkeypatch):
    monkeypatch.delenv("MY_GATEWAY_KEY", raising=False)

    def boom(*a, **kw):
        raise AssertionError("must not make a request without a key")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(ai_runner.AIError) as e:
        _provider(api_key_env="MY_GATEWAY_KEY").complete("p")
    assert str(e.value) == "MY_GATEWAY_KEY is not set"


def test_http_error_raises_aierror_with_status_and_short_body(monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: (_ for _ in ()).throw(_http_error(503, b"upstream down")))
    with pytest.raises(ai_runner.AIError) as e:
        _provider(api_key_env="MY_GATEWAY_KEY").complete("p")
    msg = str(e.value)
    assert "503" in msg and "upstream down" in msg and SECRET not in msg


@pytest.mark.parametrize("payload", [
    {},
    {"choices": []},
    {"choices": [{}]},
    {"choices": [{"message": {}}]},
    {"choices": [{"message": {"content": None}}]},
    {"choices": [{"message": {"content": {"not": "a string"}}}]},
])
def test_bad_shape_raises_aierror(monkeypatch, payload):
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _Resp(payload))
    with pytest.raises(ai_runner.AIError):
        _provider(api_key_env="MY_GATEWAY_KEY").complete("p")


def test_non_json_reply_raises_aierror(monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _Resp(None, raw=b"<html>oops</html>"))
    with pytest.raises(ai_runner.AIError):
        _provider(api_key_env="MY_GATEWAY_KEY").complete("p")


def test_request_failure_is_wrapped_without_the_key(monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: (_ for _ in ()).throw(urllib.error.URLError("no route")))
    with pytest.raises(ai_runner.AIError) as e:
        _provider(api_key_env="MY_GATEWAY_KEY").complete("p")
    assert SECRET not in str(e.value)


def test_get_builds_the_provider_from_keyword_args():
    p = ai_runner.get("openai-compat", base_url=BASE, model="gw-model", api_key_env="MY_GATEWAY_KEY")
    assert isinstance(p, ai_runner.OpenAICompatProvider)
    assert (p.key, p.name, p.local) == ("openai-compat", "OpenAI-compatible API", False)
    assert (p.model, p.base_url, p.api_key_env) == ("gw-model", BASE, "MY_GATEWAY_KEY")


def test_get_defaults_the_key_env_to_openai_api_key():
    p = ai_runner.get("openai-compat", base_url=BASE, model="m")
    assert p.api_key_env == "OPENAI_API_KEY"


def test_get_without_base_url_raises():
    with pytest.raises(ai_runner.AIError) as e:
        ai_runner.get("openai-compat", model="m")
    assert "base_url" in str(e.value)


def test_pick_provider_passes_gateway_settings_through():
    rc = {"provider": "openai-compat", "base_url": "https://x/v1", "model": "m", "api_key_env": "GW_KEY"}
    key, p = advert_read.pick_provider(rc=rc)
    assert key == "openai-compat" and isinstance(p, ai_runner.OpenAICompatProvider)
    assert (p.base_url, p.model, p.api_key_env) == ("https://x/v1", "m", "GW_KEY")


def test_pick_provider_without_base_url_falls_back_to_rules():
    rc = {"provider": "openai-compat", "model": "m"}
    assert advert_read.pick_provider(rc=rc) == ("rules", None)


def test_key_value_never_appears_in_exceptions_or_repr(monkeypatch):
    monkeypatch.setenv("MY_GATEWAY_KEY", SECRET)
    p = _provider(api_key_env="MY_GATEWAY_KEY")
    assert SECRET not in repr(p)

    # 1) HTTP error whose body echoes the key
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: (_ for _ in ()).throw(_http_error(401, f"bad key {SECRET}".encode())))
    with pytest.raises(ai_runner.AIError) as e:
        p.complete("p")
    assert SECRET not in str(e.value)

    # 2) a non-JSON body
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _Resp(None, raw=SECRET.encode()))
    with pytest.raises(ai_runner.AIError) as e:
        p.complete("p")
    assert SECRET not in str(e.value)

    # 3) a wrong-shape JSON reply
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: _Resp({"key": SECRET}))
    with pytest.raises(ai_runner.AIError) as e:
        p.complete("p")
    assert SECRET not in str(e.value)
