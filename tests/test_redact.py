"""Redaction golden corpus + leak scan. Fictional data only (Alex Morgan, Bristol)."""
import pytest

from jobhunt import redact

LIT = {"NAME": ["Alex Morgan", "Morgan", "Alex", "alex.morgan"], "EMAIL": ["alex.morgan@example.com"],
       "PHONE": ["07700 900123"], "PLACE": ["Bristol"], "EMPLOYER": ["Severn Logistics"],
       "COMPANY": ["Northwind Traders"], "USER": ["alexm"], "HOST": ["ALEX-LAPTOP"]}


@pytest.fixture()
def r(home):
    return redact.Redactor(LIT)


@pytest.mark.parametrize("text,gone,tag", [
    ("Alex Morgan applied", "Alex Morgan", "<NAME>"),
    ("user alex.morgan and ALEX_MORGAN", "morgan", "<NAME>"),
    ("mail alex.morgan@example.com now", "example.com", "<EMAIL_1>"),
    ("ring 07700 900123 or +44 7700 900456", "900123", "<PHONE_"),
    ("lives at BS1 4DJ", "BS1 4DJ", "<POSTCODE>"),
    ("12 Station Road, Bristol", "Station Road", "<ADDRESS>"),
    ("NI AB 12 34 56 C", "12 34 56", "<NINO>"),
    ("worked at Severn Logistics", "Severn", "<EMPLOYER_1>"),
    ("applied to Northwind Traders", "Northwind", "<COMPANY_1>"),
    ("host ALEX-LAPTOP down", "LAPTOP", "<HOST>"),
])
def test_classes(r, text, gone, tag):
    out = r.scrub(text)
    assert gone.lower() not in out.lower() and tag in out


@pytest.mark.parametrize("secret", [
    "sk-ant-api03-abcdefghijklmnop", "sk-proj-abcdefghijklmnopqrstuv", "ghp_" + "a1B2" * 9, "gho_" + "Z9y8" * 9,
    "github_pat_11ABCDEFG0123456789abcdef", "xoxb-1234567890-abcdefghij", "AIza" + "Sy" * 15,
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    "Bearer abc.def-ghi_jkl", "token=hunter2hunter2", "password: s3cretPass", "api_key=abcd1234",
])
def test_secrets(r, secret):
    out = r.scrub(f"ctx {secret} end")
    assert "<SECRET>" in out
    assert secret not in out


def test_entropy_string(r):
    s = "Qx7pL2vR9mK4tW8zB3nF6hJ1cY5gD0sA"
    assert redact.entropy(s) > 4.0
    assert "<SECRET>" in r.scrub(f"key {s}")
    assert "a" * 40 in r.scrub("a" * 40)  # low entropy stays


def test_paths(r, home, monkeypatch):
    out = r.scrub(r"C:\Users\alexm\JobHuntHome\data\x.db and D:\other\thing.txt and \\server\share\f.txt")
    assert "alexm" not in out and "server" not in out and out.count("<PATH>") >= 2
    out = r.scrub("/home/alexm/.jobhunt/x and /Users/alexm/y and ~/z and file:///tmp/q")
    assert "alexm" not in out and "<PATH>" in out
    hp = str(home / "data" / "jobs.db")
    assert r.scrub(f"db at {hp}") == "db at <JOBHUNT_HOME>/jobs.db"
    pkg = str(redact.PKG_DIR / "dispatch.py")
    assert r.scrub(f"File {pkg}") == "File jobhunt/dispatch.py"


def test_company_named_like_a_tag_never_re_tags_the_path(home):
    """A company genuinely called 'Path' once matched the word in the <PATH> placeholder it had
    already replaced: C:\\Users\\alexm\\.claude\\jobs\\28032ee7 -> <<COMPANY_1>>, losing the path."""
    lit = {**LIT, "COMPANY": ["Path", "Northwind Traders"]}
    r = redact.Redactor(lit)
    out = r.scrub(r"C:\Users\alexm\.claude\jobs\28032ee7")
    assert out == "<PATH>" and "<COMPANY" not in out
    assert not redact.leak_scan(out, lit)                    # our own placeholder is not a leak
    assert r.scrub("applied to Path last week") == "applied to <COMPANY_1> last week"


def test_urls_ips_refs(r):
    out = r.scrub("see https://uk.indeed.com/viewjob?jk=abc&from=alex and https://evil.example.net/p?q=1#x")
    assert "https://uk.indeed.com/viewjob" in out and "jk=" not in out and "evil" not in out and "<URL>" in out
    assert "<IP>" in r.scrub("from 10.0.0.12") and "127.0.0.1" in r.scrub("on 127.0.0.1:8765")
    assert "<REF>" in r.scrub("session 123e4567-e89b-12d3-a456-426614174000")


def test_stable_placeholders(r):
    out = r.scrub("a@x.com b@y.com a@x.com")
    assert out.split() == ["<EMAIL_1>", "<EMAIL_2>", "<EMAIL_1>"]
    assert r.counts["email"] == 3


def test_leak_scan_catches_planted_literal():
    clean = "### Summary\nThe board is empty after a rescore."
    assert redact.leak_scan(clean, LIT) == []
    edited = clean + "\nThanks, A l e x . M o r g a n (alex.morgan@example.com)"
    hits = redact.leak_scan(edited, LIT)
    kinds = {h["kind"] for h in hits}
    assert "EMAIL" in kinds and any(h["kind"] == "NAME" for h in hits)
    h = next(h for h in hits if h["kind"] == "EMAIL")
    assert edited[h["start"]:h["end"]] == "alex.morgan@example.com"


def test_known_literals_from_profile(in_demo):
    lit = redact.known_literals(refresh=True)
    assert "Alex Morgan" in lit["NAME"] and "alex.morgan@example.com" in lit["EMAIL"]
    assert "Bristol" in lit["PLACE"] and lit["COMPANY"]


@pytest.mark.parametrize("text,gone,tag", [
    ("I live at bs1 4dj near the centre", "bs1 4dj", "<POSTCODE>"),
    ("postcode Bs14dj", "bs14dj", "<POSTCODE>"),
    ("I live at 12 gloucester road", "gloucester road", "<ADDRESS>"),
])
def test_lowercase_postcodes_and_addresses(r, text, gone, tag):
    out = r.scrub(text)
    assert gone not in out.lower() and tag in out
    assert not redact.leak_scan(out, LIT)


def test_leak_scan_catches_location_patterns():
    for text in ("I live at bs1 4dj", "come to 12 gloucester road", "BS1 4DJ", "my box is 192.168.1.20"):
        assert redact.leak_scan(text, {}), text
    assert not redact.leak_scan("error E-a1b2cd in BR-20261212-ab12, rows 3 in place", {})   # ids are not postcodes


def test_known_literals_cover_commutable_towns_contact_place_and_roles(in_demo):
    from jobhunt import paths, tools
    lit = redact.known_literals(refresh=True)
    low = {p.lower() for p in lit["PLACE"]}
    assert {"keynsham", "portishead", "bristol"} <= low and "remote" not in low
    apps = tools.list_applications(50)
    title = next(a["title"] for a in apps if a.get("title") and len(a["title"]) >= 6)
    assert title in lit["ROLE"]
    r = redact.Redactor(lit)
    out = r.scrub(f"I live near Keynsham. Finished task #3: {title} at somewhere")
    assert "keynsham" not in out.lower() and title.lower() not in out.lower()
