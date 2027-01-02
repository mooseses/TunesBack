"""Print a release's notes: its section of CHANGELOG.md, then what to download.

    python packaging/release_notes.py 2.0.0b1
    python packaging/release_notes.py 2.0.0 --plain     its section as plain text, for the Microsoft Store
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tunesback.version import parse  # noqa: E402

DOWNLOADS = """
### Which file do I need?

| | |
|---|---|
| Windows 10/11 | `TunesBack-Windows-v{v}-x64.exe` (installer) or `-portable.zip` |
| Mac with Apple silicon (M1 and later) | `TunesBack-macOS-v{v}-arm64.dmg` |
| Mac with an Intel processor | `TunesBack-macOS-v{v}-x86_64.dmg` |
| Debian, Ubuntu, Mint | `TunesBack-Linux-v{v}-x86_64.deb` |
| Fedora and other RPM distributions | `TunesBack-Linux-v{v}-x86_64.rpm` |
| Arch, Manjaro | `TunesBack-Linux-v{v}-x86_64.pkg.tar.zst` |
| Any Linux | `.flatpak`, `.AppImage` or `.tar.gz` |

macOS: the first time, you may need **System Settings → Privacy & Security → Open Anyway**. Checksums are in `SHA256SUMS.txt`. The `.zsync` file is only for tools that update the AppImage.
"""


def section_of(version: str, changelog: str) -> str:
    wanted = parse(version)
    for section in re.split(r"^## ", changelog, flags=re.M)[1:]:
        heading, _, body = section.partition("\n")
        if parse(heading.strip()) == wanted:
            return body.strip()
    raise SystemExit(f"CHANGELOG.md has no section for {version}")


def notes(version: str, changelog: str) -> str:
    return section_of(version, changelog) + "\n" + DOWNLOADS.format(v=str(parse(version)))


def plain(version: str, changelog: str, limit: int = 1500) -> str:
    """Without the formatting, and as many whole lines as the Store takes."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", section_of(version, changelog))
    text = re.sub(r"^#+ ", "", re.sub(r"^- ", "• ", re.sub(r"[*`]", "", text), flags=re.M), flags=re.M)
    while len(text) > limit:
        text = text[: text.rindex("\n")].rstrip()
    return text


if __name__ == "__main__":
    log = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    print((plain if "--plain" in sys.argv else notes)(sys.argv[1], log))
