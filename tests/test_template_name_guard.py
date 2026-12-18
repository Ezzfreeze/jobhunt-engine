"""Template names are plain slugs; anything path-like must not escape the template folders."""
from legwork import cv_render


def test_builtin_and_user_names_resolve_inside_their_folders(home):
    assert cv_render._tdir("modern") == cv_render.TEMPLATES_DIR / "modern"
    assert cv_render._tdir("my-design").name == "my-design"


def test_path_like_names_never_escape():
    for bad in ("../secret", "..", "modern/../../x", "a\b", "/etc", "Modern", "", ".hidden", "x" * 80):
        assert cv_render._tdir(bad) == cv_render.TEMPLATES_DIR / "__invalid__", bad
        assert not (cv_render._tdir(bad) / "manifest.json").exists()
