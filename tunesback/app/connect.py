"""Having the system connect the drive a library's songs are on.

The system asks for the password, in its own window: TunesBack never sees it.
"""
from __future__ import annotations

import logging
import platform
import socket
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from ..art.drives import Drive, is_connected
from . import launch
from .window import is_kde

log = logging.getLogger(__name__)

SYSTEM = platform.system()
IN_FLATPAK = Path("/.flatpak-info").exists()


class CantConnect(Exception):
    """Why not, in words for the user."""


class NoSuchService(OSError):
    """The program that would answer isn't installed."""


def connect(drive: Drive, user: Optional[str] = None, sign_in: bool = True) -> str:
    """Get a drive connected as far as possible, and return the step that's left to the user (see
    is_connected() for whether that's still needed):

    "plug_in"  plug the drive in
    "user"     say which user name they have on the share's computer
    "sign_in"  sign in, in the window this opened
    "connect"  nothing yet. (That's with `sign_in` off: only look whether they have signed in.)
    """
    if not drive.host:
        return "plug_in"
    if SYSTEM == "Linux":
        address = _smb(_reachable(drive.host), drive.name, user)
        if is_kde():
            _connect_in_kde(address)
            if is_connected(drive):
                return "connect"
            if not user or not sign_in:
                return "user"
    elif SYSTEM == "Darwin":
        address = _smb(drive.host, drive.name)
    else:
        address = f"\\\\{drive.host}\\{drive.name}"
    if not sign_in:
        return "connect"
    _open(address)
    return "sign_in"


def _smb(host: str, share: str, user: Optional[str] = None) -> str:
    return f"smb://{quote(user, safe='') + '@' if user else ''}{host}/{quote(share)}"


def _reachable(host: str) -> str:
    """The name the share's computer answers to: Windows finds "NAS", other systems often only "NAS.local"."""
    for name in (host, f"{host}.local"):
        try:
            with socket.create_connection((name, 445), timeout=4):
                return name
        except OSError as e:
            log.debug("%s isn't answering: %s", name, e)
    raise CantConnect(f"{host} isn't answering. Is it switched on, and is this computer on the same network?")


def _connect_in_kde(address: str) -> None:
    """KDE shows a share to programs that aren't KDE's own through kio-fuse. It doesn't ask for a
    password, but knows the one given to Dolphin, if the address has the user's name in it."""
    if IN_FLATPAK:
        raise CantConnect("KDE can't share network folders with Flatpak apps. Mount the share in /mnt or /media "
                          "yourself, or use TunesBack's AppImage.")
    try:
        _dbus("org.kde.KIOFuse", "/org/kde/KIOFuse", "org.kde.KIOFuse.VFS", "mountUrl", address)
    except NoSuchService as e:
        raise CantConnect("KDE needs kio-fuse to share network folders with other apps, and it isn't installed. "
                          "Install it, or mount the share in a folder yourself.") from e
    except OSError as e:
        log.info("KDE didn't connect the share: %s", e)


def _open(address: str) -> None:
    """Show a share in the file manager, which asks for the password and connects it."""
    if SYSTEM == "Linux":
        try:
            # Few desktops have a program set for smb: links, but most file managers answer to this.
            _dbus("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
                  "ShowFolders", [address], "")
            return
        except OSError as e:
            log.info("No file manager answered: %s", e)
    try:
        launch.open_folder(address)
    except OSError as e:
        raise CantConnect(f"TunesBack couldn't open {address}. Open it in your file manager, sign in, "
                          "then come back and try again.") from e


def _dbus(service: str, path: str, interface: str, method: str, *args) -> list:
    """Call another program over D-Bus and return its answer."""
    try:
        from qtpy.QtCore import QMetaType
        from qtpy.QtDBus import QDBus, QDBusArgument, QDBusConnection, QDBusMessage
    except ImportError as e:
        raise NoSuchService(str(e)) from e

    def typed(value):
        # Left to itself, Qt sends a list as one of anything, which isn't the list of strings asked for.
        return QDBusArgument(value, QMetaType.Type.QStringList.value) if isinstance(value, list) else value

    message = QDBusMessage.createMethodCall(service, path, interface, method)
    message.setArguments([typed(arg) for arg in args])
    answer = QDBusConnection.sessionBus().call(message, QDBus.CallMode.Block, 60_000)
    if answer.type() == QDBusMessage.MessageType.ReplyMessage:
        return answer.arguments()
    error = NoSuchService if answer.errorName() == "org.freedesktop.DBus.Error.ServiceUnknown" else OSError
    raise error(f"{answer.errorName()}: {answer.errorMessage()}")
