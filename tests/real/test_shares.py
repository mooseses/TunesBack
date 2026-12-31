"""Covers and a library from a share on a real Samba server, which most NASes run.

Needs smbd, ffmpeg and root: sudo env TUNESBACK_REAL=shares pytest tests/real/test_shares.py"""
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import time
from datetime import datetime

import pytest
from PIL import Image

from tunesback import shares
from tunesback.app import connect, sign_ins
from tunesback.app.api import Api
from tunesback.app.settings import Settings

from . import asked_for
from ..conftest import track, write_library
from .songs import Tone, write_tones

pytestmark = pytest.mark.skipif(not asked_for("shares"), reason="asked for with TUNESBACK_REAL=shares")

USER = "daemon"  # smbd wants one that the system has too
PASSWORD = "Pässwörd 1"
KINDS = {"mp3": [], "flac": [], "m4a": ["-c:a", "aac"]}


class Samba:
    def __init__(self, folder):
        self.folder, self.state, self.process = folder, folder.parent / "state", None
        self.state.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        places = "\n".join(f"{name} = {self.state}" for name in (
            "private dir", "state directory", "cache directory", "lock directory", "pid directory", "ncalrpc dir"))
        (self.state / "smb.conf").write_text(f"""[global]
            server role = standalone server
            smb ports = {self.port}
            interfaces = lo
            bind interfaces only = yes
            {places}
            log file = {self.state}/log
            passdb backend = tdbsam:{self.state}/passdb.tdb
            disable spoolss = yes
            map to guest = bad user
            [My Music]
            path = {folder}
            read only = no
            valid users = {USER}
            force user = root
            [Public]
            path = {folder}
            read only = no
            guest ok = yes
            force user = root
            """)
        subprocess.run(["smbpasswd", "-c", self.state / "smb.conf", "-a", "-s", USER], input=f"{PASSWORD}\n{PASSWORD}\n",
                       text=True, check=True, capture_output=True)

    def start(self):
        self.process = subprocess.Popen(["smbd", "-F", "--no-process-group", "-s", self.state / "smb.conf"],
                                        stdin=subprocess.DEVNULL, start_new_session=True)  # a socket there would be its only client
        for _ in range(100):
            try:
                return socket.create_connection(("127.0.0.1", self.port), 1).close()
            except OSError:
                time.sleep(0.1)
        raise AssertionError((self.state / "log").read_text()[-2000:])

    def signal(self, which):
        os.killpg(self.process.pid, which)

    def stop(self):
        if self.process:
            self.signal(signal.SIGCONT)
            self.signal(signal.SIGTERM)
            self.process.wait(20)
            self.process = None


@pytest.fixture(scope="module")
def samba(tmp_path_factory):
    for program in ("smbd", "smbpasswd", "ffmpeg"):
        assert shutil.which(program), f"needs {program}"
    folder = tmp_path_factory.mktemp("samba") / "share"
    folder.mkdir()
    cover = folder.parent / "cover.jpg"
    Image.effect_noise((600, 600), 90).convert("RGB").save(cover, quality=92)
    album = write_tones(folder / "Music", [Tone("Airbag", artist="Radiohead", album="Ok & Co. #1 50%", seconds=2)])[0].parent
    for kind, options in KINDS.items():
        song = album / f"Größe {kind}.{kind}"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", album / "01 Airbag.mp3", *options, song], check=True)
        _embed(song, cover.read_bytes())
    (folder / "Exports").mkdir()
    where = "file://localhost//HomeNAS/My%20Music/Music/Radiohead/Ok%20%26%20Co.%20%231%2050%25/"
    songs = [track(i, f"Song {kind}", plays=i, Location=f"{where}Gr%C3%B6%C3%9Fe%20{kind}.{kind}") for i, kind in enumerate(KINDS, 1)]
    write_library(folder / "Exports/2025.xml", songs, datetime(2025, 1, 1))
    samba = Samba(folder)
    samba.locations = [song["Location"] for song in songs]
    yield samba
    samba.stop()


def _embed(song, picture):
    import mutagen
    from mutagen.flac import Picture
    from mutagen.id3 import APIC
    from mutagen.mp4 import MP4Cover

    audio = mutagen.File(song)
    flac = Picture()
    flac.type, flac.mime, flac.data = 3, "image/jpeg", picture
    if song.suffix == ".mp3":
        audio.tags.add(APIC(mime="image/jpeg", type=3, data=picture))
    elif song.suffix == ".flac":
        audio.add_picture(flac)
    else:
        audio["covr"] = [MP4Cover(picture)]
    audio.save()


@pytest.fixture
def api(samba, tmp_path, monkeypatch):
    if samba.process is None:
        samba.start()
    monkeypatch.setattr(shares, "PORT", samba.port)
    monkeypatch.setattr(shares, "TRY_AGAIN_SECONDS", 0)
    monkeypatch.setattr(shares, "_computers", {})
    monkeypatch.setattr(connect, "SYSTEM", "Linux")
    monkeypatch.setattr(connect, "IN_FLATPAK", True)
    monkeypatch.setattr(connect, "find", lambda host: "127.0.0.1")
    monkeypatch.setattr(sign_ins, "app_secret", lambda: b"s" * 64)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    return Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")


def connect_to(api, share="My Music", user=USER, password=PASSWORD):
    return api.call("connect_drive", {"drive": {"name": share, "host": "HomeNAS", "root": ""}, "user": user, "password": password})


def covers(api, samba):
    api.call("clear_caches", {})
    art = api.call("artwork", {"locations": samba.locations})["art"]
    return [bool(art[location]) for location in samba.locations]


def everything(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
            for p in folder.rglob("*")}


def test_covers_and_a_library(api, samba):
    before = everything(samba.folder)
    assert covers(api, samba) == [False] * 3
    assert "doesn't accept" in connect_to(api, password="wrong")["error"]
    assert "doesn't accept" in connect_to(api, user="")["error"] and not shares.signed_in("HomeNAS")
    assert "doesn't accept" in connect_to(api, user="deamon")["error"]  # makes you a guest there, which isn't what you asked for
    assert "can't open" in connect_to(api, share="Nothing")["error"]
    result = connect_to(api)
    assert (result["connected"], result["remembered"]) == (True, True)
    assert covers(api, samba) == [True] * 3
    source = api.call("add_library", {"path": "smb://homenas.local/My Music/Exports"})["source"]
    assert source["mode"] == "folder"
    assert [r["total_plays"] for r in api.call("library", {})["readings"]] == [6]
    assert api.call("refresh_readings", {}) == {"new": 0, "listens": 0, "problems": []}
    connection, = shares._computers["homenas"]._options["connection_cache"].values()
    api.call("remove_library", {"source_id": source["id"]})
    assert covers(api, samba) == [False] * 3 and not connection.transport.connected  # signed out
    assert everything(samba.folder) == before  # nothing there was changed


def test_a_guest(api, samba):
    """A share that anyone can open: with any name and no password."""
    result = connect_to(api, share="Public", user="guest", password="")
    assert result.get("connected") is True, result
    assert shares.isfile("smb://homenas.local/Public/Exports/2025.xml")


def test_a_server_that_restarts(api, samba):
    assert connect_to(api)["connected"] is True
    samba.stop()
    assert covers(api, samba) == [False] * 3
    samba.start()
    assert covers(api, samba) == [True] * 3  # with nothing to do


def test_a_server_that_hangs(api, samba, monkeypatch):
    """Such as a NAS that went to sleep, or a laptop that left home."""
    monkeypatch.setenv("SMB_EXPERIMENTAL_TRANSPORT_RECEIVE_TIMEOUT", "2")
    monkeypatch.setattr(shares, "SIGN_IN_SECONDS", 2)
    assert connect_to(api)["connected"] is True
    samba.signal(signal.SIGSTOP)
    started = time.monotonic()
    assert not shares.exists("smb://homenas.local/My Music/Exports")
    assert time.monotonic() - started < 30
    samba.signal(signal.SIGCONT)
    assert shares.exists("smb://homenas.local/My Music/Exports")
