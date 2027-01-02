"""The notes of a release, from the changelog (packaging/release_notes.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import release_notes  # noqa: E402

CHANGELOG = """# Changelog

## 2.1.0

A **new** thing, see [the guide](https://example.org/guide).

### Fixed

- The `Open` button opens
- """ + "x" * 1430 + """
- One too many

## 2.0.0

Older.
"""


def test_a_release_page_has_its_section_and_the_downloads():
    page = release_notes.notes("2.0.0", CHANGELOG)
    assert page.startswith("Older.\n") and "TunesBack-Windows-v2.0.0-x64.exe" in page
    assert "new" not in page


def test_the_store_gets_plain_text_that_fits():
    text = release_notes.plain("2.1.0", CHANGELOG)
    assert text.startswith("A new thing, see the guide.\n\nFixed\n\n• The Open button opens\n• xxx")
    assert len(text) <= 1500 and text.endswith("x")  # whole lines only


def test_every_released_version_has_text_for_the_store():
    changelog = (Path(release_notes.__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    for version in ("2.0.0", "2.0.1"):
        text = release_notes.plain(version, changelog)
        assert 50 < len(text) <= 1500 and not set("*`[") & set(text)
