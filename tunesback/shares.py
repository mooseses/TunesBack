"""Reading files, on this computer and on the network shares TunesBack opens itself.

Usually the system connects a share, and its files are read like any other. A Flatpak can't see the shares
that KDE connects, so there TunesBack signs in to the share's computer itself (see app/connect.py). Such
a file's path is then "smb://homenas.local/Music/song.mp3", with nothing in it percent-encoded.

There's only reading here, on purpose: TunesBack never changes anything on a share.
"""
from __future__ import annotations

import contextlib
import logging
import os
import stat as stat_module
import threading
import time
from typing import BinaryIO, Callable, Iterable, Optional

log = logging.getLogger(__name__)

PREFIX = "smb://"
PORT = 445
SIGN_IN_SECONDS = 6
# A computer that didn't answer isn't asked again for this long: covers are asked for by the dozen.
TRY_AGAIN_SECONDS = 30
# A connection that says nothing for this long is checked, and given up when that isn't answered either.
os.environ.setdefault("SMB_EXPERIMENTAL_TRANSPORT_RECEIVE_TIMEOUT", "15")

# The address a computer answers at. Raises OSError if it doesn't. (See connect.find().)
FIND: Callable[[str], str] = lambda host: host


class Refused(Exception):
    """The share's computer doesn't accept this user name and password."""


def _client():
    import smbclient  # takes a moment, and few need it
    return smbclient


class _Computer:
    """A computer with shares, and how to sign in to it."""

    def __init__(self, host: str, user: str, password: Callable[[], Optional[str]]):
        self.host, self.user = host, user
        self._password = password  # looked up when it's needed: that can ask you to unlock something
        self._lock = threading.Lock()
        self._options: Optional[dict] = None  # what smbclient needs to open something there
        self._guest = None  # the session of someone without a password
        self._off_until = float("-inf")

    def connect(self) -> tuple[str, dict]:
        """Its address and smbclient's options, connected. Raises Refused, or OSError if it's off."""
        with self._lock:
            if self._options is not None:
                connection = next(iter(self._options["connection_cache"].values()), None)
                if connection is not None and connection.transport.connected:
                    return self._address, self._options
            if time.monotonic() < self._off_until:
                raise OSError(f"{self.host} didn't answer a moment ago")
            password = self._password()
            if password is None:
                raise Refused(f"There's no password for {self.host} anymore")
            from smbprotocol.exceptions import SMBAuthenticationError, SMBException, SMBResponseException
            try:
                self._address = FIND(self.host)
                options = {"username": self.user, "password": password, "port": PORT, "connection_cache": {},
                           "connection_timeout": SIGN_IN_SECONDS,
                           "require_signing": bool(password)}  # a guest can't sign what they send
                session = _client().register_session(self._address, **options)
            except (SMBResponseException, SMBAuthenticationError) as e:
                log.info("%s doesn't accept the sign-in: %s", self.host, e)
                raise Refused(str(e)) from e
            except (OSError, ValueError, SMBException) as e:
                if "as a guest" in str(e):  # some let anyone in as one whose name or password is wrong
                    raise Refused(str(e)) from e
                self._off_until = time.monotonic() + TRY_AGAIN_SECONDS
                log.info("%s isn't answering: %s", self.host, e)
                raise OSError(f"{self.host} isn't answering: {e}") from e
            self._options, self._guest = options, None if password else session
            return self._address, options

    def open_share(self, share: str) -> None:
        """smbclient does this by itself, except for a guest: they have no key to check the connection with."""
        from smbprotocol.tree import TreeConnect
        with self._lock:
            if self._guest and not any(t.share_name == share for t in self._guest.tree_connect_table.values()):
                TreeConnect(self._guest, share).connect(require_secure_negotiate=False)

    def drop(self) -> None:
        """Connect anew next time."""
        with self._lock:
            self._options = None

    def sign_out(self) -> None:
        with self._lock:
            for connection in (self._options or {}).get("connection_cache", {}).values():
                with contextlib.suppress(OSError):
                    connection.transport.close()
            self._options = None

    def try_again(self) -> None:
        self._off_until = float("-inf")


_computers: dict[str, _Computer] = {}


def short_name(host: str) -> str:
    """What a computer is called, however it's written: "HomeNAS", "homenas.local" or "me@homenas.local"."""
    return host.rpartition("@")[2].casefold().removesuffix(".local")


# --- signing in ---

def sign_in(host: str, user: str, password: str) -> None:
    """Sign in to a share's computer. Raises Refused, or OSError if it isn't answering."""
    computer = _Computer(host, user, lambda: password)
    computer.connect()
    _computers[short_name(host)] = computer


def add(host: str, user: str, password: Callable[[], Optional[str]]) -> None:
    """A sign-in from before, for when something there is read."""
    _computers[short_name(host)] = _Computer(host, user, password)


def forget(host: str) -> None:
    computer = _computers.pop(short_name(host), None)
    if computer is not None:
        computer.sign_out()


def forget_all(but: Iterable[str] = ()) -> None:
    kept = {short_name(host) for host in but}
    for name in [name for name in _computers if name not in kept]:
        forget(name)


def signed_in(host: str) -> bool:
    """Whether TunesBack has a sign-in there that works, as far as it knows."""
    return short_name(host) in _computers


def try_again(host: str) -> None:
    """Don't wait any longer before asking a computer that didn't answer."""
    if signed_in(host):
        _computers[short_name(host)].try_again()


# --- paths ---

def address(host: str, parts: Iterable[str]) -> str:
    return PREFIX + "/".join([host, *parts])


def split(path: str) -> tuple[str, list[str]]:
    """The computer an address names, and the share and folders on it."""
    host, *parts = path[len(PREFIX):].split("/")
    return host, [p for p in parts if p]


# --- reading ---

def open_file(path: str) -> BinaryIO:
    # share_access: others can go on using the file, also to change or delete it.
    return _ask(path, "open_file", mode="rb", share_access="rwd", buffering=64 * 1024) if _elsewhere(path) else open(path, "rb")


def listdir(path: str) -> list[str]:
    return _ask(path, "listdir") if _elsewhere(path) else os.listdir(path)


def stat(path: str):
    return _ask(path, "stat") if _elsewhere(path) else os.stat(path)


def exists(path: str) -> bool:
    return _mode(path) is not None


def isdir(path: str) -> bool:
    return stat_module.S_ISDIR(_mode(path) or 0)


def isfile(path: str) -> bool:
    return stat_module.S_ISREG(_mode(path) or 0)


def _elsewhere(path: str) -> bool:
    return path.startswith(PREFIX)


def _mode(path: str) -> Optional[int]:
    try:
        return stat(path).st_mode
    except (OSError, ValueError):
        return None


def _ask(path: str, what: str, **how):
    """Have smbclient do something with a path on a share. Its errors come out as OSError."""
    host, parts = split(path)
    computer = _computers.get(short_name(host))
    if computer is None:
        raise PermissionError(f"TunesBack isn't signed in to {host}")
    from smbprotocol.exceptions import SMBException, SMBOSError
    for last in (False, True):
        try:
            at, options = computer.connect()
        except Refused as e:  # not again and again: that gets you blocked
            if _computers.get(short_name(host)) is computer:
                forget(host)
            raise PermissionError(str(e)) from e
        try:
            computer.open_share("\\\\" + "\\".join([at, *parts[:1]]))
            return getattr(_client(), what)("\\\\" + "\\".join([at, *parts]), **how, **options)
        except SMBOSError:
            raise  # about the file, such as that there's none
        except (OSError, ValueError, SMBException) as e:
            computer.drop()  # it can have been lost while this computer slept
            if last:
                raise OSError(f"Can't read {path}: {e}") from e
