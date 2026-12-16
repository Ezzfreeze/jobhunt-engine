"""Email-alert setup: pre-filled links, the narrow Gmail filters export, the CLI and the page.

No real network: everything here builds strings or reads a temp LEGWORK_HOME.
"""
import json
import xml.etree.ElementTree as ET

import pytest

from legwork import alert_setup, cli, paths, score

PREFS = {
    "candidate": {"name": "Alex Morgan"},
    "location": {"search_town": "Bristol", "search_radius_miles": 30, "remote_ok": True},
    "tracks": {"dream": {"titles": ["business analyst", "process analyst", "pmo analyst", "data analyst"]}},
    "report": {"min_score_to_list": 45},
    "alerts": {"plus_address": "alex.morgan+jobalerts@example.com"},
}


def test_sites_cover_the_boards_with_sender_facts():
    names = [s["name"] for s in alert_setup.SITES]
    for expected in ("Civil Service Jobs", "Totaljobs", "CV-Library", "CharityJob", "jobs.ac.uk",
                     "Indeed", "LinkedIn", "Reed"):
        assert expected in names
    assert alert_setup.site("totaljobs")["max_alerts"] == 3
    assert alert_setup.site("jobs.ac.uk")["max_alerts"] == 5
    jacuk = alert_setup.site("jobs.ac.uk")
    assert jacuk["senders"] == ["jobsbyemail@jbe.jobs.ac.uk"] and jacuk["alert_only"] is True
    assert alert_setup.site("indeed")["senders"] is None      # unknown senders stay None, never guessed


def test_links_use_prefs_titles_location_radius_and_remote():
    links = alert_setup.links(PREFS)
    queries = {l["query"] for l in links}
    assert queries == {"business analyst", "process analyst", "pmo analyst"}   # max 3 titles
    assert {l["site"] for l in links} == {s["name"] for s in alert_setup.SITES}

    totaljobs = [l for l in links if l["site"] == "Totaljobs"]
    assert any(l["url"] == "https://www.totaljobs.com/jobs/business-analyst/in-bristol?radius=30"
               for l in totaljobs)
    cvlib = [l["url"] for l in links if l["site"] == "CV-Library"]
    assert "https://www.cv-library.co.uk/business-analyst-jobs-in-bristol?distance=30" in cvlib

    remote = [l for l in links if l["remote"]]
    assert "https://www.totaljobs.com/jobs/business-analyst/remote" in {l["url"] for l in remote}
    assert any(l["site"] == "Indeed" and "l=Remote" in l["url"] for l in remote)
    # Civil Service Jobs has no remote search, so it must never emit a remote variant
    assert not any(l["site"] == "Civil Service Jobs" and l["remote"] for l in links)


def test_links_survive_a_hostile_title_and_empty_location():
    prefs = {"tracks": {"dream": {"titles": ["<script>alert(1)</script>"]}}, "location": {}}
    links = alert_setup.links(prefs)
    assert links, "a title should still produce links without a town"
    for l in links:
        assert "<" not in l["url"] and ">" not in l["url"]     # the URL is safe to put in href


def _props(xml, ns):
    root = ET.fromstring(xml)
    assert root.tag == "{%s}feed" % ns["a"]
    return [(p.get("name"), p.get("value")) for p in root.findall("a:entry/apps:property", ns)]


def test_gmail_filters_xml_parses_and_is_narrow():
    ns = {"a": alert_setup.ATOM_NS, "apps": alert_setup.APPS_NS}
    xml = alert_setup.gmail_filters_xml(PREFS)
    props = _props(xml, ns)

    assert ("to", "alex.morgan+jobalerts@example.com") in props
    assert ("from", "jobsbyemail@jbe.jobs.ac.uk") in props
    assert [v for n, v in props if n == "label"] == ["Legwork/Alerts"] * 2
    assert [v for n, v in props if n == "shouldArchive"] == ["true"] * 2
    assert [v for n, v in props if n == "shouldNeverSpam"] == ["true"] * 2

    # every rule is a full address; never a bare domain (that would hide application replies)
    recipients = [v for n, v in props if n in ("from", "to")]
    assert recipients and all("@" in v for v in recipients)
    bare = {"totaljobs.com", "indeed.com", "linkedin.com", "reed.co.uk", "cv-library.co.uk",
            "charityjob.co.uk", "jobs.ac.uk", "civilservicejobs.service.gov.uk"}
    assert not (set(recipients) & bare)


def test_gmail_filters_without_plus_address_only_rules_alert_only_senders():
    ns = {"a": alert_setup.ATOM_NS, "apps": alert_setup.APPS_NS}
    props = _props(alert_setup.gmail_filters_xml({"alerts": {}}), ns)
    assert [v for n, v in props if n == "from"] == ["jobsbyemail@jbe.jobs.ac.uk"]
    assert not [v for n, v in props if n == "to"]


def test_gmail_filters_escapes_a_hostile_label():
    xml = alert_setup.gmail_filters_xml({"alerts": {}}, label="Jobs <Alerts> & Co")
    root = ET.fromstring(xml)                       # parses: the label was escaped
    assert "Jobs <Alerts> & Co" in [p.get("value") for p in root.iter("{%s}property" % alert_setup.APPS_NS)]


# ------------------------------------------------------------------ CLI
def _write_prefs(home):
    p = paths.prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(PREFS), encoding="utf-8")


def test_cli_alerts_setup_groups_links(home, capsys):
    _write_prefs(home)
    assert cli.main(["alerts", "setup"]) == 0
    out = capsys.readouterr().out
    assert "Totaljobs" in out and "jobs.ac.uk" in out
    assert "https://www.totaljobs.com/jobs/business-analyst/in-bristol?radius=30" in out
    assert "Create alert" in out


def test_cli_alerts_filters_writes_a_parsable_file(home, tmp_path, capsys):
    _write_prefs(home)
    out = tmp_path / "filters.xml"
    assert cli.main(["alerts", "filters", "--out", str(out)]) == 0
    xml = out.read_text(encoding="utf-8")
    ET.fromstring(xml)
    assert "alex.morgan+jobalerts@example.com" in xml
    assert "totaljobs.com" not in xml


@pytest.mark.parametrize("argv", [["alerts", "--help"], ["alerts", "setup", "--help"],
                                  ["alerts", "filters", "--help"]])
def test_cli_alerts_help_exits_zero(argv):
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code == 0


# ------------------------------------------------------------------ page
def test_page_renders_200_and_escapes_user_text(chat_server, monkeypatch):
    hostile = dict(PREFS)
    hostile["tracks"] = {"dream": {"titles": ["<script>alert(1)</script>"]}}
    monkeypatch.setattr(score, "load_prefs", lambda path=None: hostile)
    client = chat_server(chat_on=False)

    st, page = client.get("/alerts-setup")
    body = page.decode("utf-8")
    assert st == 200
    assert "Email alerts" in body and "/alerts-setup/filters.xml" in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "<script>alert(1)</script>" not in body
    assert 'target="_blank" rel="noopener"' in body

    st, xml = client.get("/alerts-setup/filters.xml")
    assert st == 200
    ET.fromstring(xml.decode("utf-8"))
