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
