from __future__ import annotations

import re

import pytest

from legwork import automation, automations_page, browser_bridge, db, extension_status


LAST_SEEN = 1_700_000_000
LAST_SEEN_LABEL = "2 minutes ago"


@pytest.fixture()
def render_companion_panel(home, monkeypatch):
    monkeypatch.setattr(
        extension_status,
        "extension_status",
        lambda: {"available": True, "stores": {}},
    )
    monkeypatch.setattr(automations_page.ui, "ago", lambda _value: LAST_SEEN_LABEL)

    def render(status):
        monkeypatch.setattr(browser_bridge, "status", lambda: status)
        conn = db.init_db()
        try:
            automation.ensure_tables(conn)
            return automations_page.build(automation.snapshot(conn))
        finally:
            conn.close()

    return render


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            {"connected": True, "paused": False, "last_heartbeat": LAST_SEEN},
            "Connected · last seen 2 minutes ago. Legwork reads blocked adverts and fills "
            "application forms in this browser. It never presses Submit.",
        ),
        (
            {"connected": True, "paused": True, "last_heartbeat": LAST_SEEN},
            "Paused · last seen 2 minutes ago. Legwork won't use this browser until you resume.",
        ),
        (
            {"connected": False, "paused": False, "last_heartbeat": None},
            "Not connected yet. Install the browser extension, then click Connect browser.",
        ),
        (
            {"connected": False, "paused": False, "last_heartbeat": LAST_SEEN},
            "Not connected · last seen 2 minutes ago. Open your browser with the extension "
            "installed, then click Connect browser.",
        ),
    ],
    ids=["connected", "paused", "not-connected-never-seen", "not-connected-seen-before"],
)
def test_companion_panel_status_text(render_companion_panel, status, expected):
    body, _script = render_companion_panel(status)

    assert expected in body
    if status["connected"]:
        assert "Add the companion from your browser store" not in body


def test_companion_panel_subtitle_and_advanced_token_button(render_companion_panel):
    body, script = render_companion_panel(
        {"connected": False, "paused": False, "last_heartbeat": None}
    )

    assert "Reads job adverts and fills application forms in your browser. " \
        "You always press Submit yourself." in body
    advanced = re.search(
        r'<details class="keyrow"><summary>Advanced: manual setup</summary>(.*?)</details>',
        body,
    )
    assert advanced is not None
    assert '<button type="button" class="btn sm" data-copy-companion>Copy token</button>' in advanced.group(1)
    assert "document.querySelector('[data-copy-companion]')" in script


def test_companion_panel_escapes_last_seen_label(render_companion_panel, monkeypatch):
    monkeypatch.setattr(automations_page.ui, "ago", lambda _value: "<script>alert(1)</script>")

    body, _script = render_companion_panel(
        {"connected": False, "paused": False, "last_heartbeat": LAST_SEEN}
    )

    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "<script>alert(1)</script>" not in body
