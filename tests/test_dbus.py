"""Asking other programs over D-Bus, on a message bus of the tests' own."""
import os
import shutil
import subprocess
import sys
import threading

import pytest

from tunesback.app import connect, dbus, sign_ins

pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("dbus-daemon"), reason="needs dbus-daemon")


class Programs:
    """The programs on the bus, all in one: `answers` says what to reply to a method, as (signature, values)."""

    def __init__(self, address):
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import open_dbus_connection

        self.answers, self.asked = {}, []
        self.connection = open_dbus_connection(address, enable_fds=True)
        for name in ("org.freedesktop.portal.Desktop", "org.freedesktop.Avahi", "org.freedesktop.FileManager1"):
            self.connection.send_and_get_reply(message_bus.RequestName(name))
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        from jeepney import HeaderFields, new_error, new_method_return

        while True:
            try:
                message = self.connection.receive()
            except (OSError, EOFError):
                return
            method = message.header.fields.get(HeaderFields.member)
            if method not in self.answers:
                continue
            self.asked.append((method, message.header.fields.get(HeaderFields.signature)))
            answer = self.answers[method](*message.body)
            self.connection.send(new_error(message, answer) if isinstance(answer, str) else new_method_return(message, *answer))


@pytest.fixture
def programs(tmp_path, monkeypatch):
    address = f"unix:path={tmp_path}/bus"
    bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address=1", f"--address={address}"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert bus.stdout.readline()
    for kind in ("SESSION", "SYSTEM"):
        monkeypatch.setenv(f"DBUS_{kind}_BUS_ADDRESS", address)
    yield Programs(address)
    bus.terminate()
    bus.wait(10)


def test_the_password_store_hands_over_the_secret(programs):
    def retrieve(fd, options):
        file = os.fdopen(fd.to_raw_fd(), "wb")

        def later():  # the answer comes first, and the secret when the store is unlocked
            file.write(b"s" * 64)
            file.close()
        threading.Timer(0.2, later).start()
        return "o", ("/org/freedesktop/portal/desktop/request/1/t",)
    programs.answers["RetrieveSecret"] = retrieve
    assert sign_ins.app_secret() == b"s" * 64
    assert programs.asked == [("RetrieveSecret", "ha{sv}")]


def test_a_password_store_that_stays_locked(programs):
    def retrieve(fd, options):
        fd.close()
        return "o", ("/org/freedesktop/portal/desktop/request/1/t",)
    programs.answers["RetrieveSecret"] = retrieve
    with pytest.raises(OSError, match="no secret"):
        sign_ins.app_secret()


def test_avahi_looks_up_a_name(programs):
    programs.answers["ResolveHostName"] = lambda *args: ("iisisu", (2, 0, args[2], 0, "192.0.2.5", 4)) \
        if args == (-1, -1, "homenas.local", 0, 0) else "org.freedesktop.Avahi.TimeoutError"
    assert connect._look_up("homenas.local") == "192.0.2.5"
    assert connect._look_up("attic.local") is None
    assert programs.asked[0] == ("ResolveHostName", "iisiu")


def test_the_file_manager_is_given_a_list(programs):
    programs.answers["ShowFolders"] = lambda uris, startup: ("", ())
    assert dbus.call("org.freedesktop.FileManager1", "/", "org.freedesktop.FileManager1", "ShowFolders", ["smb://nas/a"], "") == []
    assert programs.asked == [("ShowFolders", "ass")]


def test_errors(programs, monkeypatch):
    programs.answers["Refuse"] = lambda: "org.freedesktop.DBus.Error.AccessDenied"
    with pytest.raises(OSError, match="AccessDenied") as refused:
        dbus.call("org.freedesktop.Avahi", "/", "org.freedesktop.Avahi.Server", "Refuse")
    assert not isinstance(refused.value, dbus.NoSuchService)
    with pytest.raises(dbus.NoSuchService):
        dbus.call("org.example.Nobody", "/", "org.example.Nobody", "Hello")
    with pytest.raises(OSError):
        dbus.call("org.freedesktop.Avahi", "/", "org.freedesktop.Avahi.Server", "NeverAnswers", seconds=0.2)
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS")
    with pytest.raises(OSError):
        dbus.call("org.freedesktop.Avahi", "/", "org.freedesktop.Avahi.Server", "Refuse")
