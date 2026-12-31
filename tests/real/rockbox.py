"""Rockbox's own simulator as a music player: the real firmware, compiled for this computer, playing
real files on a pretend iPod, pressed by xdotool. Its logs and database are what a player writes.

Needs a checkout of https://github.com/Rockbox/rockbox (ROCKBOX_SOURCE), gcc, libsdl2-dev, Xvfb and
xdotool. The build is kept in ROCKBOX_BUILD.

One thing isn't like a player: the clock. A player has no time zone and writes its wall clock time as
if it were UTC (firmware/libc/mktime.c); the simulator uses this computer's mktime(), which knows the
zone. The two agree in UTC, so the simulator runs there, and tests/test_players.py covers the zones.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

WINDOW = "iPod Video"
# What someone who wants their listening recorded turns on, and starting in the music's folder.
CONFIG = """play log: on
gather runtime data: on
start in screen: files
start directory: {folder}
show files: all
repeat: off
volume: -40
"""


def build(source: Path, out: Path) -> tuple[Path, Path]:
    """Compile the simulator and the database tool, once. Returns their folders."""
    folders = []
    for kind, target, made in (("s", "fullinstall", "simdisk/.rockbox/rockbox-info.txt"), ("d", "all", "database.ipodvideo")):
        folder = out / f"build-{kind}"
        if not (folder / made).exists():
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / "build.log", "w") as log:
                run = lambda *command: subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=log,
                                                      stderr=subprocess.STDOUT, check=True)
                run(str(source.resolve() / "tools" / "configure"), "--target=ipodvideo", f"--type={kind}")
                run("make", f"-j{os.cpu_count() or 2}")
                if target != "all":
                    run("make", target)
        folders.append(folder)
    return folders[0], folders[1]


class Player:
    """A pretend iPod with Rockbox on it. `root` is its drive."""

    def __init__(self, builds: tuple[Path, Path], root: Path):
        self.simulator, self.database_tool = builds
        self.root = root
        shutil.copytree(self.simulator / "simdisk", root, dirs_exist_ok=True)
        self.said = root.parent / f"{root.name}.out"
        self._running = None

    def scan_music(self) -> None:
        """Make the database, as Database → Initialize Now does."""
        subprocess.run([str(self.database_tool / "database.ipodvideo")], cwd=self.root, check=True,
                       capture_output=True)

    def switch_on(self, folder: str) -> None:
        (self.root / ".rockbox" / "config.cfg").write_text(CONFIG.format(folder=folder))
        self._running = subprocess.Popen(
            [str(self.simulator / "rockboxui"), "--nobackground", "--root", str(self.root)], cwd=self.simulator,
            env={**os.environ, "TZ": "UTC", "SDL_AUDIODRIVER": "dummy"},
            stdout=open(self.said, "w"), stderr=subprocess.STDOUT)
        for _ in range(60):
            found = subprocess.run(["xdotool", "search", "--name", WINDOW], capture_output=True, text=True).stdout.split()
            if found:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("The simulator didn't open a window")
        size = -1
        while size != (size := self.said.stat().st_size):  # its logo is up while it's still starting
            time.sleep(2)
        subprocess.run(["xdotool", "windowfocus", found[0]], check=True)
        time.sleep(0.5)

    def press(self, *keys: str) -> None:
        for key in keys:
            subprocess.run(["xdotool", "keydown", key], check=True)
            time.sleep(0.12)  # Rockbox looks at its buttons a few times a second
            subprocess.run(["xdotool", "keyup", key], check=True)
            time.sleep(0.25)

    def select(self, name: str) -> float:
        """Choose a file in the folder shown (sorted as Rockbox does). Returns when."""
        folder = self.root / self._start_folder().strip("/")
        names = sorted((p.name for p in folder.iterdir()), key=str.casefold)
        self.press(*["Down"] * names.index(name))
        opened = "Read metadata for "
        before = self.said.read_text(errors="replace").count(opened)
        for _ in range(3):  # on a busy computer it can miss a key
            self.press("Return")
            pressed = time.time()
            if not name.endswith(".mp3"):
                return pressed
            while time.time() < pressed + 3:
                started = self.said.read_text(errors="replace").split(opened)[1:][before:]
                if started:
                    if not started[0].splitlines()[0].endswith("/" + name):
                        raise RuntimeError(f"{started[0].splitlines()[0]} started, not {name}")
                    return pressed
                time.sleep(0.05)
        raise RuntimeError(f"{name} didn't start")

    def wait_until_logged(self, name: str, seconds: float = 20) -> float:
        """Wait until the player logs this file, which it does when it ends. Returns when it did."""
        for _ in range(int(seconds * 20)):
            if any("elapsed" in line and line.rstrip().endswith("/" + name)
                   for line in self.said.read_text(errors="replace").splitlines()):
                return time.time()
            time.sleep(0.05)
        raise RuntimeError(f"{name} wasn't logged")

    def _start_folder(self) -> str:
        config = (self.root / ".rockbox" / "config.cfg").read_text()
        return next(line.split(": ", 1)[1] for line in config.splitlines() if line.startswith("start directory"))

    def run_scrobbler(self) -> None:
        """Run Rockbox's Last.fm Scrobbler plugin, which writes the logs into .scrobbler.log."""
        plugins = self.root / ".rockbox" / "rocks" / "apps"
        for config in plugins.glob("lastfm_scrobbler*.cfg"):
            config.unlink()
        self.switch_on("/.rockbox/rocks/apps/")
        self.select("lastfm_scrobbler.rock")
        time.sleep(2)
        self.press("Up", "Return")  # its menu's last line, Export
        for _ in range(60):
            if (self.root / ".scrobbler.log").exists():
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("The plugin exported nothing")
        time.sleep(2)
        self.switch_off()

    def switch_off(self) -> None:
        """Rockbox writes what it still has to write, as when a player is switched off."""
        if self._running:
            self._running.terminate()
            try:
                self._running.wait(timeout=10)
            except subprocess.TimeoutExpired:  # a plugin's screen doesn't listen
                self._running.kill()
            self._running = None
