"""Keeping the sign-ins to network shares that TunesBack opens itself (see shares.py).

The passwords are encrypted. The key comes from the desktop's password store (KWallet, on KDE), which gives
every app a secret of its own: without that store, nothing is kept.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import select
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from .. import shares
from . import dbus

log = logging.getLogger(__name__)

UNLOCK_SECONDS = 120  # the desktop can ask for the password store's own password first


def app_secret() -> bytes:
    """TunesBack's secret in the desktop's password store, always the same. Raises OSError if there's none."""
    ours, theirs = os.pipe()
    try:
        try:
            dbus.call("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Secret",
                      "RetrieveSecret", dbus.File(theirs), {})
        finally:
            os.close(theirs)
        secret, until = b"", time.monotonic() + UNLOCK_SECONDS
        while select.select([ours], [], [], max(until - time.monotonic(), 0))[0]:
            part = os.read(ours, 4096)
            if not part:
                break
            secret += part
        if not secret:
            raise OSError("The password store gave no secret")
        return secret
    finally:
        os.close(ours)


class SignIns:
    def __init__(self, file: Path, secret: Callable[[], bytes] = lambda: app_secret()):
        self._file = file
        self._secret = secret
        self._box = None

    def load(self) -> None:
        """Have the kept ones used. A password is unlocked when something on its share is read."""
        for kept in self._read().values():
            shares.add(kept["host"], kept["user"], lambda token=kept["password"]: self._unlock(token))

    def keep(self, host: str, user: str, password: str) -> bool:
        """Whether it could be kept."""
        try:
            token = self._key().encrypt(password.encode()).decode()
            self._write({**self._read(), shares.short_name(host): {"host": host, "user": user, "password": token}})
            return True
        except OSError as e:
            log.warning("Can't keep the sign-in to %s: %s", host, e)
            return False

    def forget(self, keep: Iterable[str] = ()) -> None:
        """Sign out everywhere, but not of the computers in `keep`."""
        names = {shares.short_name(host) for host in keep}
        shares.forget_all(but=names)
        kept = self._read()
        left = {name: sign_in for name, sign_in in kept.items() if name in names}
        if left != kept:
            self._write(left)

    def _unlock(self, token: str) -> Optional[str]:
        from cryptography.fernet import InvalidToken
        try:
            return self._key().decrypt(token).decode()
        except (OSError, InvalidToken) as e:
            log.warning("Can't unlock a share's password: %r", e)
            return None

    def _key(self):
        if self._box is None:
            from cryptography.fernet import Fernet
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.kdf.hkdf import HKDF
            secret = self._secret()
            if not secret:
                raise OSError("The password store gave no secret")
            key = HKDF(hashes.SHA256(), 32, salt=None, info=b"TunesBack network shares").derive(secret)
            self._box = Fernet(base64.urlsafe_b64encode(key))
        return self._box

    def _read(self) -> dict[str, dict]:
        try:
            kept = json.loads(self._file.read_text(encoding="utf-8"))
            return {name: k for name, k in kept.items() if all(isinstance(k[part], str) for part in ("host", "user", "password"))}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as e:
            log.warning("Can't read the kept sign-ins: %r", e)
            return {}

    def _write(self, kept: dict[str, dict]) -> None:
        if not kept:
            self._file.unlink(missing_ok=True)
            return
        self._file.parent.mkdir(parents=True, exist_ok=True)
        new = self._file.with_suffix(".new")
        new.unlink(missing_ok=True)
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump(kept, f)
        new.replace(self._file)
