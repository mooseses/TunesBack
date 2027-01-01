"""Keeping the sign-in to a network share: the password is encrypted, with a key the desktop's password store has."""
import json
import os
import stat
import sys

import pytest

from tunesback import shares
from tunesback.app.sign_ins import SignIns

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="only on Linux")


@pytest.fixture(autouse=True)
def nobody_signed_in(monkeypatch):
    monkeypatch.setattr(shares, "_computers", {})


def password_of(host):
    return shares._computers[shares.short_name(host)]._password()


def test_a_sign_in_is_there_at_the_next_start(tmp_path):
    file = tmp_path / "TunesBack" / "shares.json"
    assert SignIns(file, lambda: b"s" * 64).keep("HomeNAS", "me", "geheim ü") is True
    assert "geheim" not in file.read_text() and stat.S_IMODE(os.stat(file).st_mode) == 0o600
    SignIns(file, lambda: b"s" * 64).load()
    assert shares.signed_in("homenas.local") and password_of("HomeNAS") == "geheim ü"


def test_the_password_store_is_only_asked_when_its_needed(tmp_path):
    asked = []
    SignIns(tmp_path / "shares.json", lambda: b"s" * 64).keep("HomeNAS", "me", "secret")
    sign_ins = SignIns(tmp_path / "shares.json", lambda: asked.append(1) or b"s" * 64)
    sign_ins.load()
    assert asked == []
    assert password_of("HomeNAS") == password_of("HomeNAS") == "secret" and asked == [1]


def test_without_a_password_store_nothing_is_kept(tmp_path):
    def none():
        raise OSError("There's no portal")
    assert SignIns(tmp_path / "shares.json", none).keep("HomeNAS", "me", "secret") is False
    assert not (tmp_path / "shares.json").exists()


@pytest.mark.parametrize("secret", [lambda: b"another" * 9, lambda: b"", lambda: (_ for _ in ()).throw(OSError("locked"))])
def test_a_password_that_cant_be_unlocked(tmp_path, secret):
    SignIns(tmp_path / "shares.json", lambda: b"s" * 64).keep("HomeNAS", "me", "secret")
    SignIns(tmp_path / "shares.json", secret).load()
    assert password_of("HomeNAS") is None


@pytest.mark.parametrize("damage", ["", "[]", "{", '{"homenas": 1}', '{"homenas": {"host": "HomeNAS"}}'])
def test_a_damaged_file_is_no_sign_in(tmp_path, damage):
    (tmp_path / "shares.json").write_text(damage)
    sign_ins = SignIns(tmp_path / "shares.json", lambda: b"s" * 64)
    sign_ins.load()
    assert not shares.signed_in("HomeNAS")
    assert sign_ins.keep("HomeNAS", "me", "secret") is True


def test_forgetting_all_but_those_in_use(tmp_path):
    file = tmp_path / "shares.json"
    sign_ins = SignIns(file, lambda: b"s" * 64)
    for host in ("HomeNAS", "Attic"):
        sign_ins.keep(host, "me", "secret")
        shares.add(host, "me", lambda: "secret")
    sign_ins.forget(keep=["homenas.local"])
    assert list(json.loads(file.read_text())) == ["homenas"]
    assert shares.signed_in("HomeNAS") and not shares.signed_in("Attic")
    sign_ins.forget()
    assert not file.exists() and not shares.signed_in("HomeNAS")
