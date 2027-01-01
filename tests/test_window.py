"""How the native window is set up, as far as that can be checked without opening one."""
import os
import sys

import pytest

from tunesback.app import window


@pytest.mark.parametrize("packaged, chosen, expected", [
    (True, None, "xdgdesktopportal"),
    (True, "qt6ct", "qt6ct"),  # your own choice stays
    (False, None, None),  # run from source, Qt can be the system's, with its desktop's dialogs built in
])
def test_files_are_chosen_in_the_desktops_own_dialog(monkeypatch, packaged, chosen, expected):
    """Qt has a plain one of its own, without your bookmarks or network drives."""
    monkeypatch.setattr(window, "SYSTEM", "linux")
    monkeypatch.setattr(sys, "frozen", packaged, raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORMTHEME", chosen or "")  # so it's put back afterwards
    if not chosen:
        monkeypatch.delenv("QT_QPA_PLATFORMTHEME")
    window.prepare_file_dialogs()
    assert os.environ.get("QT_QPA_PLATFORMTHEME") == expected


@pytest.fixture
def libraries(monkeypatch, tmp_path):
    """A packaged Linux app, whose system has only the libraries you name. Returns what it loads."""
    monkeypatch.setattr(window, "SYSTEM", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    (tmp_path / "spare").mkdir()
    for name in ("libxkbcommon.so.0", "libxkbcommon-x11.so.0"):
        (tmp_path / "spare" / name).touch()
    loaded: list[str] = []
    system: set[str] = set()

    def load(name, *args, **kwargs):
        if name not in system and not os.path.exists(name):
            raise OSError(f"{name}: cannot open shared object file")
        loaded.append(name)

    monkeypatch.setattr(window.ctypes, "CDLL", load)
    return system, loaded


def test_the_systems_keyboard_libraries_are_used_if_it_has_them(libraries):
    """They match its keyboard layouts and the rest of its libraries."""
    system, loaded = libraries
    system.add("libxkbcommon-x11.so.0")
    window.prepare_keyboard_libraries()
    assert loaded == ["libxkbcommon-x11.so.0"]


def test_a_system_without_them_gets_both_of_the_apps_own(libraries, tmp_path):
    """Qt can't open a window without the one for X11. It only works with a libxkbcommon of the same
    version, which Qt would otherwise take from the system, so that comes first."""
    _, loaded = libraries
    window.prepare_keyboard_libraries()
    assert loaded == [str(tmp_path / "spare" / name) for name in ("libxkbcommon.so.0", "libxkbcommon-x11.so.0")]


def test_missing_spares_dont_stop_the_app(libraries, tmp_path):
    for file in (tmp_path / "spare").iterdir():
        file.unlink()
    window.prepare_keyboard_libraries()


def test_run_from_source_it_leaves_the_keyboard_libraries_alone(libraries, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False)
    window.prepare_keyboard_libraries()
    assert libraries[1] == []
