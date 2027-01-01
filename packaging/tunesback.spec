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
    # Nor does it use Qt's GTK 3 theme (the window is a web page; file dialogs come from the desktop's
    # portal, see prepare_file_dialogs() in tunesback/app/window.py) or printing. Both would bring the build machine's GTK, cairo, pango
    # and CUPS along, which then load the newer system's GTK modules and break.
    unused = re.compile(r"multimedia|spatialaudio|texttospeech|/libpulse|/libva|platformthemes/libqgtk3|printsupport/", re.I)
    gtk_stack = re.compile(
        r"^lib(gtk-3|gdk-3|gdk_pixbuf-2\.0|atk-1\.0|atk-bridge-2\.0|atspi|cairo|cairo-gobject|pango-1\.0|pangocairo-1\.0"
        r"|pangoft2-1\.0|cups|avahi-client|avahi-common|epoxy|pixman-1|thai|datrie|fribidi|graphite2|gnutls|nettle"
        r"|hogweed|gmp|idn2|unistring|tasn1|p11-kit|Xcursor|Xi|Xinerama)\.so(\.|$)")
    a.binaries = [entry for entry in a.binaries if "/" in entry[0] or not gtk_stack.match(entry[0])]
    a.binaries = [entry for entry in a.binaries if not unused.search("/" + entry[0])]
    a.datas = [entry for entry in a.datas if not unused.search("/" + entry[0])]
    # Libraries every desktop has, which must come from the system (the AppImage project's
    # excludelist): the build machine's older copies break newer systems. An old libstdc++
    # keeps the system's graphics drivers from loading, so Qt has no OpenGL and aborts; an
    # old fontconfig can't read the system's font settings.
    from_system = re.compile(
        r"^lib(stdc\+\+|gcc_s|GL|EGL|GLX|GLdispatch|OpenGL|glapi|gbm|drm|wayland-[a-z]+|fontconfig|freetype"
        r"|harfbuzz|expat|z|xcb|X11|X11-xcb|asound|dbus-1|xkbcommon|xkbcommon-x11)\.so(\.|$)")
    # Except that not every system has libxkbcommon-x11, and Qt opens no window on X11 without it. It and
    # libxkbcommon come along as spares (prepare_keyboard_libraries() in tunesback/app/window.py).
    spare = [(f"spare/{name}", source, kind) for name, source, kind in a.binaries
             if re.match(r"^libxkbcommon(-x11)?\.so\.0$", name)]
    assert len(spare) == 2, f"libxkbcommon and libxkbcommon-x11 aren't both here: {spare}"
    a.binaries = [entry for entry in a.binaries if "/" in entry[0] or not from_system.match(entry[0])] + spare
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

if sys.platform == "win32":
    # .NET draws the window. It refuses libraries that are marked as coming from the internet, as Windows marks
    # everything unzipped from a download (the portable version), unless this file next to the program allows it.
    (Path(DISTPATH) / "TunesBack" / "tunesback.exe.config").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<configuration>\n  <runtime>\n    <loadFromRemoteSources enabled=\"true\"/>\n  </runtime>\n</configuration>\n",
        encoding="utf-8")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="TunesBack.app",
        icon=ICON_MAC,
        bundle_identifier="io.github.mooseses.tunesback",
        version=VERSION,
        info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": VERSION},
    )
