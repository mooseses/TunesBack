"""Noticing that the drive a library's songs are on isn't connected, and connecting it."""
import contextlib
import os
import shutil
import urllib.parse
from datetime import datetime

import pytest
from PIL import Image

from tunesback.app import connect
from tunesback.app.api import Api
from tunesback.app.settings import Settings
from tunesback.art import drives, locations
from tunesback.art.drives import Drive
from tunesback.library import LibraryStore

from .conftest import track

NAS_SONG = "file://localhost//HomeNAS/My%20Music/Music/Radiohead/01%20Airbag.m4a"
NAS = Drive("My Music", host="HomeNAS")


@pytest.fixture
def computer(monkeypatch, tmp_path):
    """computer(system, folders, mounts): the folders this computer has, with what's in them, and
    (Linux) its table of mounted drives."""
    def make(system="Linux", folders=None, mounts=""):
        monkeypatch.setattr(locations, "SYSTEM", system)
        monkeypatch.setattr(locations, "_listdir", lambda path: (folders or {}).get(path, []))
        monkeypatch.setattr(locations, "MOUNTS", str(tmp_path / "mounts"))
        monkeypatch.setattr(locations.os, "getuid", lambda: 1000, raising=False)
        monkeypatch.setenv("USER", "me")
        (tmp_path / "mounts").write_text(mounts)
    return make


def test_songs_on_a_share_that_isnt_connected(computer):
    computer()
    assert drives.missing([NAS_SONG] * 20) == [NAS]


@pytest.mark.parametrize("folders", [
    # KDE, which goes by the name the share was opened with
    {"/run/user/1000": ["kio-fuse-AbCd"], "/run/user/1000/kio-fuse-AbCd/smb": ["me@homenas.local"],
     "/run/user/1000/kio-fuse-AbCd/smb/me@homenas.local": ["My Music"],
     "/run/user/1000/kio-fuse-AbCd/smb/me@homenas.local/My Music": ["Music"]},
    # GNOME
    {"/run/user/1000/gvfs": ["smb-share:server=homenas.local,share=my%20music"],
     "/run/user/1000/gvfs/smb-share:server=homenas.local,share=my%20music": ["Music"]},
    # by hand
    {"/mnt/My Music": ["Music"]},
])
def test_a_connected_share_is_found_wherever_the_desktop_puts_it(computer, folders):
    computer(folders=folders)
    assert drives.missing([NAS_SONG] * 20) == []


def test_a_share_mounted_in_any_folder_is_found(computer, tmp_path):
    song = tmp_path / "my nas" / "Music" / "Radiohead" / "01 Airbag.m4a"
    song.parent.mkdir(parents=True)
    song.write_bytes(b"")
    where = str(tmp_path / "my nas")
    computer(folders={where: ["Music"]}, mounts=(
        "/dev/sda1 / ext4 rw 0 0\n"
        f"//homenas.local/My\\040Music {where.replace(' ', chr(92) + '040')} cifs ro,relatime 0 0\n"))
    assert drives.missing([NAS_SONG]) == []
    assert locations.resolve_location(NAS_SONG) == str(song)


def test_the_empty_folder_a_share_is_mounted_on_doesnt_count(computer):
    computer(folders={"/mnt/My Music": []})
    assert drives.missing([NAS_SONG]) == [NAS]


@pytest.mark.parametrize("system, song, folder, name", [
    ("Linux", "file:///run/media/me/MUSIC/Album/song.mp3", "/run/media/me/MUSIC", "MUSIC"),
    ("Linux", "file:///media/me/MUSIC/Album/song.mp3", "/media/me/MUSIC", "MUSIC"),
    ("Linux", "file:///mnt/music/Album/song.mp3", "/mnt/music", "music"),
    ("Darwin", "file:///Volumes/My%20Drive/Album/song.mp3", "/Volumes/My Drive", "My Drive"),
    ("Windows", "file://localhost/E:/Album/song.mp3", "E:\\", "E:"),
    ("Windows", "file://localhost//nas/music/Album/song.mp3", "\\\\nas\\music", "music"),
])
def test_other_drives(computer, system, song, folder, name):
    computer(system)
    assert [d.name for d in drives.missing([song])] == [name]
    computer(system, {folder: ["Album"]})
    assert drives.missing([song]) == []


@pytest.mark.parametrize("system, song", [
    ("Linux", "file:///home/me/Music/song.mp3"),
    ("Linux", "file://localhost/C:/Users/me/Music/song.mp3"),  # another computer's disk: nothing to connect
    ("Linux", "file:///Volumes/Music/song.mp3"),
    ("Darwin", "file:///Users/me/Music/song.mp3"),
    ("Darwin", "file://localhost/D:/Music/song.mp3"),
    ("Linux", None),  # in the cloud
])
def test_songs_that_arent_on_a_drive_to_connect(computer, system, song):
    computer(system)
    assert drives.missing([song] * 20) == []


def test_a_few_songs_elsewhere_dont_matter(computer):
    computer()
    here = ["file:///home/me/Music/song.mp3"]
    assert drives.missing([NAS_SONG] * 5 + here * 95) == []
    assert drives.missing([NAS_SONG] * 15 + here * 85) == [NAS]


def test_only_the_songs_in_the_latest_reading_count(tmp_path, library):
    """Songs moved off the NAS years ago are still in older readings."""
    on_nas = [track(i, f"Song {i}", plays=i, Location=NAS_SONG.replace("Airbag", f"Song%20{i}")) for i in range(1, 4)]
    here = [track(1, "Song 1", plays=9, Location="file:///home/me/Music/1.mp3")]
    folder = tmp_path / "exports"
    folder.mkdir()
    library("exports/2024.xml", on_nas, datetime(2024, 1, 1))
    library("exports/2025.xml", here, datetime(2025, 1, 1))
    store = LibraryStore(tmp_path / "l.sqlite")
    source = store.add_source("itunes", "folder", str(folder), "local")
    store.refresh(source["id"])
    assert store.song_locations(source["id"]) == ["file:///home/me/Music/1.mp3"]


# --- connecting ---

class Desktop:
    """A Linux desktop and a NAS on its network. KDE's behaviour is copied from KDE's own (kio-fuse with
    a Samba share): it never asks for a password itself, but uses the one you gave its file manager,
    and only for an address with your user name in it."""

    def __init__(self, computer, monkeypatch):
        self.computer, self.shares, self.opened = computer, {}, []
        self.password = True  # the share asks for one
        self.signed_in = None  # as whom, in the file manager
        self.names = {"HomeNAS.local"}  # the names the NAS answers to
        self.kio_fuse = True
        monkeypatch.setattr(connect, "SYSTEM", "Linux")
        monkeypatch.setattr(connect, "IN_FLATPAK", False)
        monkeypatch.setattr(connect.socket, "create_connection", self.reach)
        monkeypatch.setattr(connect, "_dbus", self.dbus)
        monkeypatch.setattr(connect.launch, "open_folder", self.opened.append)
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
        computer()

    def reach(self, address, timeout):
        if address[0] not in self.names:
            raise OSError("no such host")
        return contextlib.nullcontext()

    def dbus(self, service, path, interface, method, *args):
        if method == "ShowFolders":
            self.opened += args[0]
        elif not self.kio_fuse:
            raise connect.NoSuchService("The name org.kde.KIOFuse was not provided by any .service files")
        else:
            url = urllib.parse.urlsplit(args[0])
            if self.password and not self.signed_in:
                raise OSError("KIOFuse failed to mount: Operation not permitted")
            # Without your name it says it's connected, then refuses every file.
            refused = self.password and url.username != self.signed_in
            self.connect(url.netloc.lower(), urllib.parse.unquote(url.path).strip("/"), [] if refused else ["Music"])

    def connect(self, host, share, files=("Music",)):
        fuse = "/run/user/1000/kio-fuse-AbCd"
        self.computer(folders={"/run/user/1000": ["kio-fuse-AbCd"], f"{fuse}/smb": [host],
                               f"{fuse}/smb/{host}": [share], f"{fuse}/smb/{host}/{share}": list(files)})


@pytest.fixture
def desktop(computer, monkeypatch):
    return Desktop(computer, monkeypatch)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr("getpass.getuser", lambda: "me")
    return Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")


SHARE = {"name": "My Music", "host": "HomeNAS", "root": ""}


def test_the_app_says_which_drives_are_missing(api, desktop, library):
    path = library("lib.xml", [track(1, "Airbag", plays=5, Location=NAS_SONG)])
    api.call("add_library", {"path": str(path)})
    assert api.call("missing_drives", {}) == {"drives": [SHARE]}
    desktop.connect("homenas.local", "My Music")
    assert api.call("missing_drives", {}) == {"drives": []}


def test_kde_connects_a_share_without_a_password_at_once(api, desktop):
    desktop.password = False
    assert api.call("connect_drive", {"drive": SHARE})["connected"] is True
    assert desktop.opened == []


def test_kde_connects_a_share_with_a_password_once_youve_signed_in(api, desktop):
    result = api.call("connect_drive", {"drive": SHARE})
    assert (result["connected"], result["step"], result["user"]) == (False, "user", "me") and desktop.opened == []
    result = api.call("connect_drive", {"drive": SHARE, "user": "nas me"})
    assert (result["connected"], result["step"]) == (False, "sign_in")
    assert desktop.opened == ["smb://nas%20me@HomeNAS.local/My%20Music"]
    desktop.signed_in = "nas%20me"
    assert api.call("connect_drive", {"drive": SHARE, "user": "nas me", "sign_in": False})["connected"] is True
    # After a restart KDE can still have the password: then it takes one press.
    desktop.computer()
    assert api.call("connect_drive", {"drive": SHARE})["connected"] is True
    assert len(desktop.opened) == 1


def test_kde_asks_for_your_name_even_when_youre_signed_in(api, desktop):
    desktop.signed_in = "me"
    assert api.call("connect_drive", {"drive": SHARE})["step"] == "user"
    assert api.call("connect_drive", {"drive": SHARE, "user": "me"})["connected"] is True and desktop.opened == []


def test_checking_before_signing_in_goes_back_a_step(api, desktop):
    result = api.call("connect_drive", {"drive": SHARE, "user": "me", "sign_in": False})
    assert (result["connected"], result["step"]) == (False, "user") and desktop.opened == []
    assert api.settings["share_users"] == {}  # only a name that worked is remembered


def test_other_linux_desktops_connect_a_share_by_opening_it(api, desktop, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    assert api.call("connect_drive", {"drive": SHARE})["step"] == "sign_in"
    assert desktop.opened == ["smb://HomeNAS.local/My%20Music"]
    assert api.call("connect_drive", {"drive": SHARE, "sign_in": False})["step"] == "connect"
    mount = "/run/user/1000/gvfs/smb-share:server=homenas.local,share=my%20music"
    desktop.computer(folders={"/run/user/1000/gvfs": [mount.rpartition("/")[2]], mount: ["Music"]})
    assert api.call("connect_drive", {"drive": SHARE, "sign_in": False})["connected"] is True
    assert len(desktop.opened) == 1


def test_a_desktop_whose_file_manager_cant_be_asked(api, desktop, monkeypatch):
    def dbus(*args):
        raise connect.NoSuchService("org.freedesktop.FileManager1")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "LXQt")
    monkeypatch.setattr(connect, "_dbus", dbus)
    assert api.call("connect_drive", {"drive": SHARE})["step"] == "sign_in"
    assert desktop.opened == ["smb://HomeNAS.local/My%20Music"]


@pytest.mark.parametrize("system, opened", [
    ("Darwin", "smb://HomeNAS/My%20Music"), ("Windows", "\\\\HomeNAS\\My Music")])
def test_finder_and_explorer_connect_a_share_by_opening_it(api, desktop, monkeypatch, system, opened):
    monkeypatch.setattr(connect, "SYSTEM", system)
    desktop.computer(system)
    assert api.call("connect_drive", {"drive": SHARE})["step"] == "sign_in"
    assert desktop.opened == [opened]


def test_a_nas_that_isnt_there(api, desktop):
    desktop.names = set()
    assert "HomeNAS isn't answering" in api.call("connect_drive", {"drive": SHARE})["error"]
    assert desktop.opened == []


def test_kde_without_what_it_needs(api, desktop, monkeypatch):
    desktop.kio_fuse = False
    assert "kio-fuse" in api.call("connect_drive", {"drive": SHARE})["error"]
    monkeypatch.setattr(connect, "IN_FLATPAK", True)
    assert "Flatpak" in api.call("connect_drive", {"drive": SHARE})["error"]


def test_a_usb_drive_is_yours_to_plug_in(api, desktop):
    usb = {"name": "MUSIC", "host": None, "root": "/run/media/me/MUSIC"}
    result = api.call("connect_drive", {"drive": usb})
    assert (result["connected"], result["step"]) == (False, "plug_in") and desktop.opened == []
    desktop.computer(folders={"/run/media/me/MUSIC": ["Album"]})
    assert api.call("connect_drive", {"drive": usb})["connected"] is True


def test_covers_show_up_once_the_drive_is_there(api, desktop, tmp_path, library):
    """TunesBack remembers which songs have no cover, and draws the cards without them."""
    share = tmp_path / "my nas"
    song = "file://localhost//HomeNAS/My%20Music/01.m4a"
    path = library("lib.xml", [track(i, f"Song {i}", plays=i, Location=song) for i in range(1, 9)])
    api.call("add_library", {"path": str(path)})
    api.call("analyze", {"end": api.store.readings()[0]["id"]})
    version = api.call("cards", {})["version"]
    assert api.call("artwork", {"locations": [song]}) == {"art": {song: None}}

    share.mkdir()
    (share / "01.m4a").write_bytes(b"")
    Image.new("RGB", (300, 300), "red").save(share / "cover.jpg")
    where = str(share).replace(" ", "\\040")
    desktop.computer(folders={str(share): ["01.m4a", "cover.jpg"]}, mounts=f"//homenas.local/My\\040Music {where} cifs ro 0 0\n")
    assert api.call("connect_drive", {"drive": SHARE})["connected"] is True
    assert api.call("artwork", {"locations": [song]})["art"][song].startswith("data:image/jpeg")
    assert api.call("cards", {})["version"] != version


def test_a_share_nothing_here_can_open(api, desktop, monkeypatch):
    def no_xdg_open(address):
        raise FileNotFoundError("xdg-open")
    monkeypatch.setattr(connect, "_dbus", lambda *args: (_ for _ in ()).throw(connect.NoSuchService("no file manager")))
    monkeypatch.setattr(connect.launch, "open_folder", no_xdg_open)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "sway")
    error = api.call("connect_drive", {"drive": SHARE})["error"]
    assert "smb://HomeNAS.local/My%20Music" in error and "sign in" in error


# --- a library that's on the drive itself ---

@pytest.fixture
def exports(tmp_path, library, monkeypatch):
    """The folder of two exports on a share that KDE shows."""
    run = tmp_path / "run"
    where = run / "kio-fuse-AbCd/smb/homenas.local/My Music/Exports"
    where.mkdir(parents=True)
    for year in (2024, 2025):
        library(f"run/kio-fuse-AbCd/smb/homenas.local/My Music/Exports/{year}.xml",
                [track(1, "Airbag", plays=year, Location=NAS_SONG)], datetime(year, 1, 1))
    monkeypatch.setattr(locations, "SYSTEM", "Linux")
    monkeypatch.setattr(locations, "runtime_dir", lambda: str(run))
    return where


def _new_login(exports):
    """KDE shows the share in another folder from now on, here with your user name in it. Returns the exports'."""
    share, run = exports.parents[0], exports.parents[4]
    now = run / "kio-fuse-EfGh/smb/me@homenas.local"
    now.mkdir(parents=True)
    share.rename(now / share.name)
    shutil.rmtree(run / "kio-fuse-AbCd")
    return now / share.name / exports.name


def _readings(api):
    return [(r["date"][:4], r["total_plays"]) for r in api.call("library", {})["readings"]]


def test_a_library_on_a_share_is_followed_when_kde_moves_it(api, exports):
    """KDE shows a share in a folder with a new name each time you log in."""
    source = api.call("add_library", {"path": str(exports)})["source"]
    now = _new_login(exports)
    assert api.call("refresh_readings", {}) == {"new": 0, "listens": 0, "problems": []}  # nothing read twice
    after = api.call("library", {})
    assert [(s["id"], s["path"]) for s in after["sources"]] == [(source["id"], str(now))]
    assert _readings(api) == [("2024", 2024), ("2025", 2025)]


def test_one_export_on_a_share_is_followed_too(api, exports):
    api.call("add_library", {"path": str(exports / "2025.xml")})
    now = _new_login(exports)
    assert api.call("refresh_readings", {})["problems"] == []
    assert api.call("library", {})["sources"][0]["path"] == str(now / "2025.xml")
    assert len(_readings(api)) == 1


def test_a_library_added_again_after_the_move_stays_as_it_is(api, exports):
    old = api.call("add_library", {"path": str(exports)})["source"]
    now = str(_new_login(exports))
    new = api.call("add_library", {"path": now})["source"]
    problem, = api.call("refresh_readings", {})["problems"]
    assert "Can't reach" in problem["error"]
    assert "connected already" in api.call("move_library", {"source_id": old["id"], "path": now})["error"]
    assert [s["path"] for s in api.call("library", {})["sources"]] == [str(exports), now] and new["id"] != old["id"]


def test_a_share_that_isnt_connected_yet_is_still_out_of_reach(api, exports):
    api.call("add_library", {"path": str(exports)})
    shutil.rmtree(_new_login(exports).parents[1])
    problem, = api.call("refresh_readings", {})["problems"]
    assert "Is the drive connected?" in problem["error"] and problem["missing"]
    assert len(_readings(api)) == 2


# --- Flatpak: a chosen folder comes as a stand-in, which only lasts as long as its drive stays put ---

@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    """stand_in(folder): the path the Flatpak is given for it."""
    real = {}
    monkeypatch.setattr(locations, "SYSTEM", "Linux")
    monkeypatch.setattr(locations, "runtime_dir", lambda: str(tmp_path / "run"))
    def getxattr(path, name):
        assert name == "user.document-portal.host-path"
        for given, folder in real.items():
            if str(path).startswith(given) and os.path.exists(path):
                return (folder + str(path)[len(given):]).encode()
        raise OSError("No data available")
    monkeypatch.setattr(locations.os, "getxattr", getxattr, raising=False)

    def make(folder, host_path=None):
        given = tmp_path / "run/doc" / f"{len(real):04x}" / folder.name
        given.parent.mkdir(parents=True)
        given.symlink_to(folder)
        real[str(given)] = host_path or str(folder)
        return given
    return make


def test_the_flatpak_keeps_the_real_folder_when_it_can_open_it(exports, stand_in):
    assert locations.real_path(str(stand_in(exports))) == str(exports)
    assert locations.real_path(str(exports)) == str(exports)


def test_the_flatpak_keeps_the_stand_in_when_it_cant(exports, stand_in):
    given = str(stand_in(exports, "/run/user/1000/kio-fuse-AbCd/smb/homenas.local/My Music/Exports"))
    assert locations.real_path(given) == given


def test_a_lost_stand_in_is_chosen_again_and_keeps_its_readings(api, exports, stand_in):
    host = "/run/user/1000/kio-fuse-{}/smb/homenas.local/My Music/Exports"
    given = stand_in(exports, host.format("AbCd"))
    source = api.call("add_library", {"path": str(given)})["source"]
    now = _new_login(exports)
    problem, = api.call("refresh_readings", {})["problems"]
    assert problem["missing"] and "Choose it again" in problem["error"] and str(given) not in problem["error"]

    again = str(stand_in(now, host.format("EfGh")))
    assert api.call("move_library", {"source_id": source["id"], "path": again})["source"]["path"] == again
    assert api.call("refresh_readings", {}) == {"new": 0, "listens": 0, "problems": []}
    assert _readings(api) == [("2024", 2024), ("2025", 2025)]


def test_the_folder_chosen_again_must_have_exports(api, exports, tmp_path):
    source = api.call("add_library", {"path": str(exports)})["source"]
    (tmp_path / "empty").mkdir()
    assert "no library exports" in api.call("move_library", {"source_id": source["id"], "path": str(tmp_path / "empty")})["error"]
    assert api.call("library", {})["sources"][0]["path"] == str(exports)
