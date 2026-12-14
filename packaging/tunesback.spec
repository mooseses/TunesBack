# PyInstaller spec for TunesBack. Build from the repository root:
#   pyinstaller packaging/tunesback.spec
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
# Padded for the Dock and launchers (packaging/make_icons.py); the app's pages use the full-bleed one.
ICON_MAC = str(ROOT / "packaging" / "icons" / "macos.png")
ICON_LINUX = str(ROOT / "packaging" / "icons" / "linux.png")

hiddenimports = collect_submodules("tunesback")
excludes = ["tkinter", "numpy", "pandas", "matplotlib"]
if sys.platform.startswith("linux"):
    # Linux builds carry their own Qt and QtWebEngine instead of depending on
    # the system's GTK and WebKitGTK versions.
    hiddenimports += ["webview.platforms.qt", "qtpy", "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore",
                      "PyQt6.QtWebChannel", "PyQt6.QtNetwork", "PyQt6.QtDBus"]
    excludes += ["gi", "PyQt5", "PySide2", "PySide6", "webview.platforms.gtk"]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "tunesback" / "assets"), "tunesback/assets"),
        (str(ROOT / "tunesback" / "web"), "tunesback/web"),
    ],
    hiddenimports=hiddenimports,
    excludes=excludes,
)
if sys.platform.startswith("linux"):
    # Qt's audio, speech and spatial sound come along with the rest of Qt, but TunesBack never
    # loads them, and they need PulseAudio and VA-API libraries that not every system has.
    unused = re.compile(r"multimedia|spatialaudio|texttospeech|/libpulse|/libva", re.I)
    a.binaries = [entry for entry in a.binaries if not unused.search("/" + entry[0])]
    a.datas = [entry for entry in a.datas if not unused.search("/" + entry[0])]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="tunesback",
    console=False,
    icon=str(ROOT / "packaging" / "icon.ico") if sys.platform == "win32" else ICON_MAC if sys.platform == "darwin" else ICON_LINUX,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TunesBack")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="TunesBack.app",
        icon=ICON_MAC,
        bundle_identifier="io.github.mooseses.tunesback",
        version=VERSION,
        info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": VERSION},
    )
