import os

import pytest

# Advert reading runs after every `run`; in tests it would call a real AI CLI. Tests that
# exercise it opt back in with a fake provider.
os.environ.setdefault("JOBHUNT_AUTO_READ", "0")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A throwaway JobHunt home so tests never touch a real one."""
    h = tmp_path / "jobhunt-home"
    monkeypatch.setenv("JOBHUNT_HOME", str(h))
    return h


@pytest.fixture(scope="session")
def demo_home(tmp_path_factory):
    """Build the fictional demo once for the whole session."""
    import os
    from jobhunt import demo
    h = tmp_path_factory.mktemp("demo")
    old = os.environ.get("JOBHUNT_HOME")
    demo.build(h)
    if old is None:
        os.environ.pop("JOBHUNT_HOME", None)
    else:
        os.environ["JOBHUNT_HOME"] = old
    return h


@pytest.fixture()
def in_demo(demo_home, monkeypatch):
    monkeypatch.setenv("JOBHUNT_HOME", str(demo_home))
    return demo_home
