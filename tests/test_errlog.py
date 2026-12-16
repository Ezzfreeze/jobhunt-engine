"""The structured local error log (data/logs/errors.jsonl, schema legwork-err/1)."""
import json
import subprocess
import sys

from legwork import errlog, paths


def _lines():
    return [json.loads(x) for x in paths.errors_log().read_text(encoding="utf-8").splitlines()]


def _boom():
    raise ValueError("bad thing for alex.morgan@example.com at C:\\Users\\alexm\\x.txt")


def test_record_schema_frames_and_redaction(in_demo):
    try:
        _boom()
    except ValueError as e:
        eid = errlog.record("dispatch", "exception", None, e, where="dispatch:apply#42", ctx={"exit_code": 1,
                                                                                             "stderr_tail": "token=abc123secret"})
    d = _lines()[-1]
    assert d["schema"] == "legwork-err/1" and d["id"] == eid and eid.startswith("E-")
    assert d["component"] == "dispatch" and d["exc_type"] == "ValueError"
    assert "alex.morgan" not in d["message"] and "<EMAIL_1>" in d["message"] and "alexm" not in d["message"]
    assert "<SECRET>" in d["ctx"]["stderr_tail"] and d["ctx"]["exit_code"] == 1
    assert d["frames"] and all(f["file"] == "<external>" or f["file"].startswith("legwork/") for f in d["frames"])
    assert {"file": "<external>", "func": "_boom"} in d["frames"]   # tests are outside the package
    assert len(json.dumps(d)) < 8000


def test_fingerprint_stable_and_ignores_ids():
    fr = [{"file": "legwork/dispatch.py", "line": 1, "func": "kick"}]
    assert errlog.fingerprint("X", "dispatch:apply#42", fr) == errlog.fingerprint("X", "dispatch:apply#7", fr)
    assert errlog.fingerprint("X", "a", fr) != errlog.fingerprint("Y", "a", fr)


def test_throttle_carries_suppressed(home, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(errlog.time, "time", lambda: t[0])
    for _ in range(3):
        errlog.record("app", "warning", "same", where="x")
    assert len(_lines()) == 1
    t[0] += 61
    errlog.record("app", "warning", "same", where="x")
    ls = _lines()
    assert len(ls) == 2 and ls[-1]["suppressed"] == 2
    g = errlog.recent()[0]
    assert g["count"] == 4 and g["latest_record"]["id"] == ls[-1]["id"]


def test_rotation(home, monkeypatch):
    monkeypatch.setattr(errlog, "MAX_BYTES", 2000)
    monkeypatch.setitem(errlog._rotator, "on", True)
    for i in range(40):
        errlog.record("app", "warning", "x" * 200, where="w" + chr(97 + i % 26) + chr(97 + i // 26))   # distinct fingerprints
    p = paths.errors_log()
    assert p.with_name(p.name + ".1").exists()
    assert not p.with_name(p.name + f".{errlog.KEEP + 1}").exists()
    assert len(errlog.lines()) >= 10


def test_concurrent_appends_from_two_processes(home):
    code = ("import sys;from legwork import errlog\n"
            "for i in range(60): errlog.record('cli','warning','p'+sys.argv[1]+' '+str(i)*50, where='w'+'ab'[int(sys.argv[1])-1]+chr(97+i%26)+chr(97+i//26))")
    ps = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in (1, 2)]
    for p in ps:
        assert p.wait(60) == 0
    lines = paths.errors_log().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 120
    assert all(json.loads(x)["schema"] == "legwork-err/1" for x in lines)


def test_get_wrapper_500_has_error_id(chat_server, monkeypatch):
    from legwork import stats_page
    cl = chat_server()
    monkeypatch.setattr(stats_page, "build_shell", lambda *a: 1 / 0)
    code, body = cl.get("/stats")
    assert code == 500 and b"E-" in body
    rec = _lines()[-1]
    assert rec["exc_type"] == "ZeroDivisionError" and rec["where"] == "http GET /stats" and rec["id"].encode() in body


def test_clientlog_writes_client_component(chat_server):
    cl = chat_server()
    code, r = cl.post("/clientlog", {"message": "TypeError: x is undefined", "source": "http://127.0.0.1/app.js?v=1",
                                     "line": 3, "col": 9, "stack": "at f", "page": "/automations"})
    assert code == 200 and r["error_id"].startswith("E-")
    rec = errlog.get(r["error_id"])
    assert rec["component"] == "client" and rec["where"] == "client:/automations" and rec["ctx"]["source"] == "app.js?v=1"


def test_failed_run_lands_in_errlog(home):
    from legwork import automation
    automation.log_run(automation.conn(), "gmail", None, None, "captcha wall", "failed", "manual")
    rec = _lines()[-1]
    assert rec["kind"] == "failed_run" and rec["where"] == "automation:gmail"


def test_throttled_ids_resolve_and_different_messages_stay_apart(home):
    """Two provider failures inside one minute: both ids must resolve, and both messages must be logged."""
    a = errlog.record("chat", "provider_error", "isolation_failed: Claude loaded tools", where="chat:claude")
    b = errlog.record("chat", "provider_error", "not_signed_in: exited with code 1", where="chat:claude")
    assert errlog.get(a) and errlog.get(b)
    msgs = [d["message"] for d in _lines()]
    assert any("isolation_failed" in m for m in msgs) and any("not_signed_in" in m for m in msgs)
    again = errlog.record("chat", "provider_error", "not_signed_in: exited with code 1", where="chat:claude")
    assert again == b and errlog.get(again) and len(_lines()) == 2     # a repeat points at the line that exists
