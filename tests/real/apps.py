"""Other music apps, the real ones, playing real files: each function here has its app listen to an
album or so in a home of its own, and says where the app wrote that down.

The desktop apps come from Ubuntu's packages and run on a screen and a sound card that aren't there
(Xvfb, pulseaudio's null sink). Navidrome and Jellyfin run in Docker and are told of plays the way
their apps tell them.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from tests.real.songs import Tone, write_tones

ONE, TWO, THREE = (Tone(title, number=n, seconds=12) for n, title in enumerate(("One", "Two", "Three"), 1))
JOGA = Tone("Jóga", "Björk", "Homogenic", 2, 12, "Electronic", 1997)
DUET = Tone("Duet", "A feat. B", "Compilation", 1, 12, "Pop", 2001, "Various Artists")
TONES = [ONE, TWO, THREE, JOGA, DUET]


@dataclass
class Listened:
    file: Path  # where the app keeps it
    plays: dict[str, int]  # what it should say: title -> how often
    songs_at: str  # the music's folder, as the app sees it
    log: list[tuple[str, int]] = field(default_factory=list)  # and when, if it keeps that


def wait_until(what: str, ready: Callable[[], object], seconds: int = 60):
    for _ in range(seconds * 2):
        try:
            found = ready()
            if found:
                return found
        except (OSError, sqlite3.Error, ValueError):
            pass  # it isn't there yet
        time.sleep(0.5)
    raise RuntimeError(f"Waited {seconds} seconds for {what}")


# ---------- on a desktop ----------

class Desktop:
    """A home, screen, sound card and message bus for one app."""

    def __init__(self, folder: Path, display: int):
        self.home, self.music = folder / "home", folder / "music"
        run = folder / "run"
        self.home.mkdir(), run.mkdir(mode=0o700)
        self.log = open(folder / "app.log", "w")
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "DBUS_", "WAYLAND_"))}
        self.env = {**kept, "HOME": str(self.home), "XDG_RUNTIME_DIR": str(run), "DISPLAY": f":{display}", "LANG": "C.UTF-8",
                    "QT_QPA_PLATFORM": "xcb", "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus", "NO_AT_BRIDGE": "1"}
        self.running: list[subprocess.Popen] = []
        write_tones(self.music, TONES)

    def __enter__(self) -> "Desktop":
        self.start("Xvfb", self.env["DISPLAY"], "-screen", "0", "1200x800x24")
        self.start("dbus-daemon", "--session", "--nofork", f"--address={self.env['DBUS_SESSION_BUS_ADDRESS']}")
        wait_until("the desktop", lambda: Path(self.env["XDG_RUNTIME_DIR"], "bus").exists())
        self.start("pulseaudio", "--daemonize=no", "--exit-idle-time=-1", "-n", "-L", "module-null-sink", "-L", "module-native-protocol-unix")
        wait_until("sound", lambda: Path(self.env["XDG_RUNTIME_DIR"], "pulse", "native").exists())
        return self

    def __exit__(self, *_) -> None:
        for program in reversed(self.running):
            self.stop(program)
        self.log.close()

    def start(self, *command) -> subprocess.Popen:
        program = subprocess.Popen(list(map(str, command)), env=self.env, stdin=subprocess.DEVNULL, stdout=self.log,
                                   stderr=subprocess.STDOUT, cwd=self.home, start_new_session=True)
        self.running.append(program)
        return program

    def run(self, *command) -> None:
        subprocess.run(list(map(str, command)), env=self.env, stdin=subprocess.DEVNULL, stdout=self.log,
                       stderr=subprocess.STDOUT, cwd=self.home, timeout=30)

    def ask(self, *command) -> str:
        return subprocess.run(list(map(str, command)), env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, cwd=self.home, timeout=30).stdout.strip()

    def stop(self, program: subprocess.Popen) -> None:
        """Close an app as the desktop does when you log out."""
        for how in (signal.SIGTERM, signal.SIGKILL):
            if program.poll() is None:
                os.killpg(program.pid, how)
                try:
                    program.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    pass

    def file(self, tone: Tone) -> Path:
        return self.music / tone.path


def _query(file: Path, sql: str) -> list[tuple]:
    db = sqlite3.connect(f"file:{file}?mode=ro", uri=True, timeout=5)
    try:
        return db.execute(sql).fetchall()
    finally:
        db.close()


def _played(file: Path, sql: str, *titles: str) -> Callable[[], bool]:
    """Whether an app has counted these songs. `sql`: the titles of the songs it says were played."""
    return lambda: {title for title, in _query(file, sql)} >= set(titles)


def _qt_player(desk: Desktop, app: str, file: Path) -> Listened:
    """Strawberry, and Clementine that it came from."""
    first = desk.start(app)
    wait_until("its database", lambda: _query(file, "SELECT count(*) FROM directories"))
    time.sleep(2)
    desk.stop(first)
    db = sqlite3.connect(file)  # what choosing the music's folder in its settings does
    db.execute("INSERT INTO directories (path, subdirs) VALUES (?, 1)", (str(desk.music),))
    db.commit(), db.close()
    player = desk.start(app)
    wait_until("the songs", lambda: _query(file, "SELECT count(*) FROM songs")[0][0] == len(TONES))
    time.sleep(2)
    desk.run(app, "--load", *map(desk.file, (ONE, TWO, JOGA)))
    desk.run(app, "--play")
    wait_until("it to play", _played(file, "SELECT title FROM songs WHERE playcount > 0", "One", "Two"))
    desk.stop(player)
    return Listened(file, {"One": 1, "Two": 1}, str(desk.music))


def strawberry(desk: Desktop) -> Listened:
    return _qt_player(desk, "strawberry", desk.home / ".local/share/strawberry/strawberry/strawberry.db")


def clementine(desk: Desktop) -> Listened:
    return _qt_player(desk, "clementine", desk.home / ".config/Clementine/clementine.db")


def rhythmbox(desk: Desktop) -> Listened:
    for setting, value in (("locations", f"['{desk.music.as_uri()}']"), ("monitor-library", "true")):
        desk.run("gsettings", "set", "org.gnome.rhythmbox.rhythmdb", setting, value)
    desk.run("gsettings", "set", "org.gnome.rhythmbox.plugins", "active-plugins", "['mpris']")
    player = desk.start("rhythmbox")
    client = ("rhythmbox-client", "--no-start")
    playing = lambda: desk.ask(*client, "--print-playing-format", "%tt")
    wait_until("Rhythmbox", lambda: "rhythmbox" in desk.ask("playerctl", "--list-all"))
    time.sleep(6)  # it says nothing of having read the songs
    desk.run(*client, f"--play-uri={desk.file(ONE).as_uri()}")
    wait_until("it to play", lambda: playing() == "Three")  # it goes on through the album
    desk.run(*client, "--quit")  # it writes its file when it closes
    player.wait(timeout=20)
    return Listened(desk.home / ".local/share/rhythmbox/rhythmdb.xml", {"One": 1, "Two": 1}, str(desk.music))


def elisa(desk: Desktop) -> Listened:
    """KDE's player: one TunesBack hasn't been taught."""
    settings = desk.home / ".config" / "elisarc"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(f"[ElisaFileIndexer]\nRootPath[$e]={desk.music}\n")
    file = desk.home / ".local/share/elisa/elisaDatabase.db"
    player = desk.start("elisa", desk.file(ONE))
    wait_until("the songs", lambda: _query(file, "SELECT count(*) FROM Tracks")[0][0] == len(TONES))
    time.sleep(3)
    desk.run("playerctl", "play")
    wait_until("it to play", _played(file, "SELECT t.Title FROM Tracks t JOIN TracksData d ON d.FileName = t.FileName "
                                           "WHERE d.PlayCounter > 0", "One"))
    desk.stop(player)
    return Listened(file, {"One": 1}, str(desk.music))


def kodi(desk: Desktop) -> Listened:
    settings = desk.home / ".kodi" / "userdata"
    settings.mkdir(parents=True)
    (settings / "sources.xml").write_text(f"""<sources><music><default pathversion="1"></default><source><name>Music</name>
<path pathversion="1">{desk.music}/</path><allowsharing>true</allowsharing></source></music></sources>""")
    switches = {"services.webserver": "true", "services.webserverport": "8089", "services.webserverauthentication": "false"}
    (settings / "guisettings.xml").write_text('<settings version="2">' + "".join(
        f'<setting id="{k}">{v}</setting>' for k, v in switches.items()) + "</settings>")
    player = desk.start("kodi", "--standalone")

    def ask(method: str, **params):
        return _http("http://127.0.0.1:8089/jsonrpc", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).get("result")

    songs = lambda: {s["label"]: s["playcount"] for s in (ask("AudioLibrary.GetSongs", properties=["playcount"]) or {}).get("songs", [])}
    wait_until("Kodi", lambda: ask("JSONRPC.Ping") == "pong")
    ask("AudioLibrary.Scan", directory=f"{desk.music}/")
    wait_until("the songs", lambda: len(songs()) == len(TONES))
    ask("Player.Open", item={"file": str(desk.file(ONE))})
    wait_until("it to play", lambda: songs()["One"] == 1)
    [file] = (settings / "Database").glob("MyMusic*.db")
    desk.stop(player)
    return Listened(file, {"One": 1}, str(desk.music))


DESKTOP = {"strawberry": strawberry, "clementine": clementine, "rhythmbox": rhythmbox, "elisa": elisa, "kodi": kodi}


# ---------- on a server ----------

_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http(url: str, data=None, method: Optional[str] = None, **headers):
    request = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), method=method,
                                     headers={"Content-Type": "application/json", **headers})
    with _direct.open(request, timeout=20) as answer:
        body = answer.read()
    return json.loads(body) if body[:1] in (b"{", b"[") else body


class Container:
    def __init__(self, image: str, folder: Path, port: int, *options: str):
        self.name = f"tunesback-{image.split('/')[-1].split(':')[0]}"
        self.url = f"http://127.0.0.1:{port}"
        self.music = folder / "music"
        write_tones(self.music, TONES)
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
        started = subprocess.run(["docker", "run", "-d", "--name", self.name, "--user", f"{os.getuid()}:{os.getgid()}",
                                  "-p", f"127.0.0.1:{port}:{port}", *options, image], capture_output=True, text=True)
        if started.returncode:
            raise RuntimeError(started.stderr[-2000:])

    def __enter__(self) -> "Container":
        return self

    def __exit__(self, kind, error, _) -> None:
        if error:
            said = subprocess.run(["docker", "logs", "--tail", "60", self.name], capture_output=True, text=True)
            error.args = (f"{error}\n{said.stdout}{said.stderr}",)
        subprocess.run(["docker", "stop", "-t", "15", self.name], capture_output=True)
        subprocess.run(["docker", "rm", "-f", "-v", self.name], capture_output=True)


def navidrome(folder: Path) -> Listened:
    (folder / "data").mkdir()
    with Container("deluan/navidrome:latest", folder, 4533, "-v", f"{folder}/music:/music:ro", "-v", f"{folder}/data:/data") as server:
        wait_until("Navidrome", lambda: _http(f"{server.url}/ping") is not None)
        _http(f"{server.url}/auth/createAdmin", {"username": "tester", "password": "pw"})

        def ask(method: str, **params) -> dict:
            query = urllib.parse.urlencode({"u": "tester", "p": "pw", "v": "1.16.1", "c": "tests", "f": "json", **params})
            return _http(f"{server.url}/rest/{method}?{query}")["subsonic-response"]

        ids = lambda: {s["title"]: s["id"] for s in ask("search3", query="", songCount=20)["searchResult3"].get("song", [])}
        ask("startScan", fullScan="true")
        songs = wait_until("the songs", lambda: len(ids()) == len(TONES) and ids())
        now = int(time.time())
        log = [("Jóga", now - 86_400), ("One", now - 7200), ("One", now - 3600)]
        for title, at in log:
            ask("scrobble", id=songs[title], time=at * 1000, submission="true")
    return Listened(folder / "data" / "navidrome.db", {"One": 2, "Jóga": 1}, "/music", log)


def jellyfin(folder: Path) -> Listened:
    for name in ("config", "cache"):
        (folder / name).mkdir()
    with Container("jellyfin/jellyfin:latest", folder, 8096, "-v", f"{folder}/music:/media:ro", "-v", f"{folder}/config:/config",
                   "-v", f"{folder}/cache:/cache") as server:
        url, device = server.url, 'MediaBrowser Client="tests", Device="tests", DeviceId="t1", Version="1"'
        ready = lambda: _http(f"{url}/Startup/Configuration", {
            "UICulture": "en-US", "MetadataCountryCode": "US", "PreferredMetadataLanguage": "en"}) is not None
        wait_until("Jellyfin", ready, 120)
        wait_until("its first user", lambda: _http(f"{url}/Startup/User"))
        _http(f"{url}/Startup/User", {"Name": "tester", "Password": "pw"})
        _http(f"{url}/Startup/Complete", {}, "POST")
        user = _http(f"{url}/Users/AuthenticateByName", {"Username": "tester", "Pw": "pw"}, Authorization=device)
        signed_in = {"Authorization": f'{device}, Token="{user["AccessToken"]}"'}
        # It looks for music as soon as it starts, and forgets about a folder that's added meanwhile.
        idle = lambda: all(t["State"] == "Idle" for t in _http(f"{url}/ScheduledTasks", **signed_in) if t["Key"] == "RefreshLibrary")
        time.sleep(1)
        wait_until("it to look around", idle)
        # Not online: it would look the songs up and could change their names.
        _http(f"{url}/Library/VirtualFolders?name=Music&collectionType=music&refreshLibrary=true",
              {"LibraryOptions": {"EnableInternetProviders": False, "PathInfos": [{"Path": "/media"}]}}, "POST", **signed_in)
        items = lambda: _http(f"{url}/Items?userId={user['User']['Id']}&recursive=true&includeItemTypes=Audio", **signed_in)["Items"]
        titled = lambda: {i["Name"]: i["Id"] for i in items()}
        songs = wait_until("the songs", lambda: {t.title for t in TONES} <= titled().keys() and titled(), 120)
        for title in ("One", "One", "Jóga"):
            playing = {"ItemId": songs[title], "PositionTicks": 0, "PlaySessionId": "x"}
            _http(f"{url}/Sessions/Playing", playing, **signed_in)
            _http(f"{url}/Sessions/Playing/Stopped", {**playing, "PositionTicks": 118_000_000}, **signed_in)
        counted = lambda: {i["Name"]: i["UserData"]["PlayCount"] for i in items()}
        wait_until("it to count", lambda: (counted()["One"], counted()["Jóga"]) == (2, 1))
    return Listened(folder / "config" / "data" / "jellyfin.db", {"One": 2, "Jóga": 1}, "/media")


SERVERS = {"navidrome": navidrome, "jellyfin": jellyfin}


def listen(app: str, folder: Path, display: int = 79) -> Listened:
    """Have an app play some songs, then close it."""
    if app in SERVERS:
        return SERVERS[app](folder)
    if not shutil.which(app):
        raise RuntimeError(f"{app} isn't installed")
    with Desktop(folder, display) as desk:
        try:
            return DESKTOP[app](desk)
        except RuntimeError as e:
            desk.log.flush()
            raise RuntimeError(f"{e}\n{Path(desk.log.name).read_text(errors='replace')[-3000:]}") from e
