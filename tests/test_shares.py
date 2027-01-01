"""Reading a network share without the system's help: what the Flatpak does on KDE."""
import os
import stat
import sys

import pytest

from tunesback import shares

from .fake_nas import FakeNas

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="only on Linux")
SONG = "smb://HomeNAS/My Music/Radiohead/01 #1 100%.mp3"


@pytest.fixture
def nas(tmp_path, monkeypatch):
    folder = tmp_path / "nas"
    (folder / "My Music/Radiohead").mkdir(parents=True)
    (folder / "My Music/Radiohead/01 #1 100%.mp3").write_bytes(b"0123456789")
    nas = FakeNas(folder)
    monkeypatch.setattr(shares, "_client", lambda: nas)
    monkeypatch.setattr(shares, "FIND", nas.find)
    monkeypatch.setattr(shares, "_computers", {})
    return nas


def test_files_on_this_computer_are_read_as_ever(tmp_path):
    file = tmp_path / "a.txt"
    file.write_text("hello")
    with shares.open_file(str(file)) as f:
        assert f.read() == b"hello"
    assert shares.listdir(str(tmp_path)) == ["a.txt"] and shares.stat(str(file)).st_size == 5
    assert shares.isfile(str(file)) and shares.isdir(str(tmp_path)) and shares.exists(str(file))
    assert not shares.exists(str(tmp_path / "b"))


def test_a_share_is_read_once_signed_in(nas):
    assert not shares.signed_in("HomeNAS") and not shares.exists(SONG)
    shares.sign_in("HomeNAS", "me", "secret")
    assert shares.signed_in("homenas.local")  # the same computer, as a desktop names it
    assert shares.address("HomeNAS", ["My Music", "Radiohead", "01 #1 100%.mp3"]) == SONG
    with shares.open_file(SONG) as f:
        f.seek(4)
        assert f.read(2) == b"45"
    assert shares.listdir("smb://homenas.local/My Music") == ["Radiohead"]
    assert shares.isdir("smb://HomeNAS/My Music") and shares.isfile(SONG) and shares.stat(SONG).st_size == 10
    assert nas.tried == [("me", "secret")]  # one connection does


def test_a_wrong_password_isnt_kept(nas):
    with pytest.raises(shares.Refused):
        shares.sign_in("HomeNAS", "me", "wrong")
    assert not shares.signed_in("HomeNAS")


def test_a_better_sign_in_isnt_lost_to_a_wrong_one(nas):
    shares.sign_in("HomeNAS", "me", "secret")
    with pytest.raises(shares.Refused):
        shares.sign_in("HomeNAS", "me", "wrong")
    assert shares.exists(SONG)


def test_a_password_that_no_longer_works_is_tried_once(nas):
    """Covers are asked for by the dozen: a NAS blocks who gives a wrong password that often."""
    shares.add("HomeNAS", "me", lambda: "an old one")
    assert [shares.exists(SONG) for _ in range(20)] == [False] * 20
    assert len(nas.tried) == 1 and not shares.signed_in("HomeNAS")


def test_a_kept_sign_in_is_unlocked_when_its_needed(nas):
    asked = []
    shares.add("HomeNAS", "me", lambda: asked.append(1) or "secret")
    assert shares.signed_in("HomeNAS") and asked == []
    assert shares.exists(SONG) and shares.exists(SONG) and asked == [1]


def test_without_its_password_a_sign_in_is_gone(nas):
    shares.add("HomeNAS", "me", lambda: None)
    assert not shares.exists(SONG) and not shares.signed_in("HomeNAS") and nas.tried == []


def test_a_nas_thats_off_isnt_waited_for_each_time(nas, monkeypatch):
    now, looked = [0.0], []
    monkeypatch.setattr(shares.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(shares, "FIND", lambda host: looked.append(host) or nas.find(host))
    nas.on = False
    shares.add("HomeNAS", "me", lambda: "secret")
    assert not shares.exists(SONG) and not shares.exists(SONG) and len(looked) == 1
    assert shares.signed_in("HomeNAS")
    nas.on = True
    now[0] += 31
    assert shares.exists(SONG)


def test_connect_doesnt_wait(nas):
    nas.on = False
    shares.add("HomeNAS", "me", lambda: "secret")
    assert not shares.exists(SONG)
    nas.on = True
    shares.try_again("HomeNAS")
    assert shares.exists(SONG)


def test_a_lost_connection_is_made_again(nas):
    shares.sign_in("HomeNAS", "me", "secret")
    nas.drop()
    assert shares.exists(SONG)
    with shares.open_file(SONG) as f:
        assert f.read(1) == b"0"
    assert len(nas.tried) == 2


def test_a_connection_lost_while_asking_is_made_again(nas, monkeypatch):
    shares.sign_in("HomeNAS", "me", "secret")
    real, calls = nas.stat, []

    def stat_once_lost(path, **options):
        calls.append(path)
        if len(calls) == 1:
            nas.drop()
        return real(path, **options)
    monkeypatch.setattr(nas, "stat", stat_once_lost)
    assert shares.exists(SONG) and len(calls) == 2


def test_forgetting(nas):
    shares.sign_in("HomeNAS", "me", "secret")
    shares.forget("homenas.local")
    assert not shares.signed_in("HomeNAS") and not shares.exists(SONG)
    assert not nas.connection.transport.connected


def test_forgetting_when_the_connection_wont_close(nas):
    def close():
        raise OSError("Input/output error")
    shares.sign_in("HomeNAS", "me", "secret")
    nas.connection.transport.close = close
    shares.forget_all()
    assert not shares.signed_in("HomeNAS")


def test_errors_are_the_ones_files_give(nas):
    shares.sign_in("HomeNAS", "me", "secret")
    with pytest.raises(OSError):
        shares.open_file("smb://HomeNAS/My Music/none.mp3")
    nas.on = False
    nas.drop()
    with pytest.raises(OSError):
        shares.listdir("smb://HomeNAS/My Music")


def test_a_password_isnt_shown(nas):
    shares.sign_in("HomeNAS", "me", "secret")
    assert "secret" not in repr(shares._computers) + str(vars(shares._computers["homenas"]).keys())
