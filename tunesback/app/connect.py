"""Having the system connect the drive a library's songs are on.

The system asks for the password, in its own window: TunesBack never sees it.

The Flatpak on KDE and the snap are the exceptions. KDE shows a share in a folder with a new name each time, and a
Flatpak may only open folders whose names are known beforehand. A snap may not ask the system to connect a share.
So TunesBack opens the share itself there (shares.py), and needs the password for it.
"""
from __future__ import annotations

import logging
import platform
import socket
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from .. import shares, updates
from ..art.drives import Drive, is_connected
from . import launch
from .dbus import NoSuchService, UInt, call as _dbus
from .window import is_kde

log = logging.getLogger(__name__)

SYSTEM = platform.system()
IN_FLATPAK = Path("/.flatpak-info").exists()
IN_SNAP = updates.in_snap()


class CantConnect(Exception):
    """Why not, in words for the user."""


def by_itself() -> bool:
    """Whether TunesBack has to open shares itself."""
    return SYSTEM == "Linux" and (IN_SNAP or (IN_FLATPAK and is_kde()))


def connect(drive: Drive, user: Optional[str] = None, sign_in: bool = True, password: Optional[str] = None) -> str:
    """Get a drive connected as far as possible, and return the step that's left to the user (see
    is_connected() for whether that's still needed):

    "plug_in"  plug the drive in
    "user"     say which user name they have on the share's computer
    "password" the same, and the password: TunesBack opens the share itself
    "sign_in"  sign in, in the window this opened
    "connect"  nothing yet. (That's with `sign_in` off: only look whether they have signed in.)
    """
    if not drive.host:
        return "plug_in"
    if by_itself():
        return _sign_in(drive, user, password)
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


def _sign_in(drive: Drive, user: Optional[str], password: Optional[str]) -> str:
    try:
        if password is None:
            find(drive.host)
            shares.try_again(drive.host)
            return "connect" if is_connected(drive) else "password"
        shares.sign_in(drive.host, user or "", password)
    except shares.Refused as e:
        raise CantConnect(f"{drive.host} doesn't accept that user name and password.") from e
    except OSError as e:
        raise CantConnect(_silent(drive.host)) from e
    if not is_connected(drive):
        raise CantConnect(f"You're signed in to {drive.host}, but can't open “{drive.name}” there. Try the user name "
                          "of someone who can.")
    return "connect"


def find(host: str) -> str:
    """The address a share's computer answers at (see shares.FIND)."""
    local = host if host.casefold().endswith(".local") else f"{host}.local"
    for address in filter(None, dict.fromkeys((_look_up(local), host, local))):
        if _answers(address):
            return address
    raise OSError(_silent(host))


def _look_up(name: str) -> Optional[str]:
    """The address of a ".local" name. The Flatpak's own runtime doesn't know those: Avahi does."""
    try:
        anywhere, ipv4 = -1, 0
        return _dbus("org.freedesktop.Avahi", "/", "org.freedesktop.Avahi.Server", "ResolveHostName",
                     anywhere, anywhere, name, ipv4, UInt(0), system=True, seconds=3)[4]
    except (OSError, IndexError) as e:
        log.info("Avahi doesn't know %s: %s", name, e)
        return None


def _smb(host: str, share: str, user: Optional[str] = None) -> str:
    return f"smb://{quote(user, safe='') + '@' if user else ''}{host}/{quote(share)}"


def _reachable(host: str) -> str:
    """The name the share's computer answers to: Windows finds "NAS", other systems often only "NAS.local"."""
    for name in (host, f"{host}.local"):
        if _answers(name):
            return name
    raise CantConnect(_silent(host))


def _answers(name: str) -> bool:
    try:
        with socket.create_connection((name, shares.PORT), timeout=4):
            return True
    except OSError as e:
        log.debug("%s isn't answering: %s", name, e)
        return False


def _silent(host: str) -> str:
    return f"{host} isn't answering. Is it switched on, and is this computer on the same network?"


def _connect_in_kde(address: str) -> None:
    """KDE shows a share to programs that aren't KDE's own through kio-fuse. It doesn't ask for a
    password, but knows the one given to Dolphin, if the address has the user's name in it."""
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
