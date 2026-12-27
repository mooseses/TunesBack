"""Starting other programs: the web browser, the file manager, a fresh copy of TunesBack.

The Linux downloads carry their own libraries, and PyInstaller points the program at them through
its environment (LD_LIBRARY_PATH, QT_PLUGIN_PATH and others). Programs it starts would inherit
that and load TunesBack's libraries instead of the system's, which stops many of them from
starting at all. So they get the environment without it.
"""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from typing import Optional

# The environment before the window is made: pywebview and window.py then set Qt options meant for it alone.
AT_START = dict(os.environ)


def _bundled() -> bool:
    return bool(getattr(sys, "frozen", False)) and sys.platform.startswith("linux")


def _in_appimage() -> Optional[str]:
    """The AppImage file this copy runs from, if it does. (The variables are inherited: started
    from another AppImage, they are that one's.)"""
    mount, file = os.environ.get("APPDIR"), os.environ.get("APPIMAGE")
    if mount and file and _within(sys.executable, [mount]):
        return file
    return None


def _within(path: str, folders: list[str]) -> bool:
    return any(path == folder or path.startswith(folder.rstrip("/") + "/") for folder in folders)


def system_environment() -> dict[str, str]:
    """The environment for a program that isn't part of TunesBack."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("QT")}
    env.update((name, value) for name, value in AT_START.items() if name.startswith("QT"))
    if not _bundled():
        return env
    # The bootloader keeps what LD_LIBRARY_PATH was, if it was set.
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)
    env.pop("LD_LIBRARY_PATH", None)
    if original:
        env["LD_LIBRARY_PATH"] = original
    folders = [os.path.dirname(sys.executable), getattr(sys, "_MEIPASS", "")]
    if _in_appimage():
        folders.append(os.environ["APPDIR"])
    folders = [f for f in folders if f]
    for name, value in list(env.items()):
        parts = value.split(os.pathsep)
        kept = [p for p in parts if not _within(p, folders)]
        if kept != parts:
            if any(kept):
                env[name] = os.pathsep.join(kept)
            else:
                del env[name]
    return env


def _xdg_open(target: str) -> None:
    subprocess.Popen(["xdg-open", target], env=system_environment(), start_new_session=True)


def open_url(url: str) -> None:
    """Open a page in the web browser."""
    if _bundled():
        try:
            return _xdg_open(url)
        except OSError:  # no xdg-open
            pass
    webbrowser.open(url)


def open_folder(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        _xdg_open(path)


def relaunch_command() -> list[str]:
    """What starts another copy of TunesBack like this one."""
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "tunesback", *sys.argv[1:]]
    # The program inside an AppImage is on a mount that goes away when this copy closes.
    return [_in_appimage() or sys.executable, *sys.argv[1:]]


def start_another_copy() -> None:
    kwargs: dict = {"close_fds": True}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    # PYINSTALLER_RESET_ENVIRONMENT: the new copy stands on its own, not a helper process of this one.
    env = {**system_environment(), "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen(relaunch_command(), env=env, **kwargs)
