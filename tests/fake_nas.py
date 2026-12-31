"""A NAS that TunesBack signs in to itself: stands in for the smbclient library."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace


class FakeNas:
    """`folder` holds its shares. Only `user` gets in, with `password`."""
    address = "192.0.2.5"

    def __init__(self, folder: Path, user: str = "me", password: str = "secret"):
        self.folder, self.user, self.password = folder, user, password
        self.on = True
        self.tried: list[tuple[str, str]] = []  # every sign-in
        self.connection = None

    def find(self, host: str) -> str:
        """In place of shares.FIND."""
        if not self.on or host.casefold().removesuffix(".local") != "homenas":
            raise OSError(f"{host} isn't answering")
        return self.address

    def drop(self) -> None:
        """The connection is lost, as after the computer slept."""
        self.connection.transport.connected = False

    # --- what TunesBack uses of smbclient ---

    def register_session(self, server, username=None, password=None, port=445, connection_timeout=60,
                         connection_cache=None, require_signing=True):
        from smbprotocol.exceptions import LogonFailure

        assert server == self.address
        if not self.on:
            raise ValueError(f"Failed to connect to '{server}:{port}'")
        self.tried.append((username, password))
        if (username, password) != (self.user, self.password):
            raise LogonFailure()
        self.connection = SimpleNamespace(transport=SimpleNamespace(connected=True, close=self.drop))
        connection_cache[f"{server}:{port}"] = self.connection

    def _file(self, path: str, options: dict) -> str:
        from smbprotocol.exceptions import SMBConnectionClosed

        assert (options["username"], options["password"]) == (self.user, self.password)
        if not self.on or not self.connection.transport.connected:
            raise SMBConnectionClosed("The connection was closed")
        prefix = f"\\\\{self.address}\\"
        assert path.startswith(prefix), path
        return os.path.join(self.folder, *path[len(prefix):].split("\\"))

    def open_file(self, path, mode="r", buffering=-1, share_access=None, **options):
        assert mode == "rb" and set(share_access) == set("rwd")  # nobody else is kept from the file
        return open(self._file(path, options), mode)

    def listdir(self, path, **options):
        return os.listdir(self._file(path, options))

    def stat(self, path, **options):
        return os.stat(self._file(path, options))
