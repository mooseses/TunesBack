"""Plex Media Server, the official one, in Docker, with folders of made-up songs and films. It isn't signed in
to an account: it lets everyone on its network in (ALLOWED_NETWORKS), as someone's own server lets
its owner in."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

IMAGE = os.environ.get("PLEX_IMAGE", "plexinc/pms-docker:latest")
PORT = os.environ.get("PLEX_PORT", "32401")
NAME = "tunesback-plex"
# What a Plex app says about itself with every request.
PLAYER = {"X-Plex-Client-Identifier": "tunesback-tests", "X-Plex-Product": "Plexamp", "X-Plex-Device-Name": "Test",
          "X-Plex-Platform": "Linux", "X-Plex-Version": "1.0", "Accept": "application/json"}


def _docker(*command: str) -> str:
    done = subprocess.run(["docker", *command], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"docker {command[0]}: {done.stderr[-2000:]}")
    return done.stdout


class Server:
    url = f"http://127.0.0.1:{PORT}"

    def start(self, media: Path) -> None:
        self.media = media
        media.chmod(0o755)  # Plex runs as a user of its own
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
        _docker("run", "-d", "--name", NAME, "-p", f"127.0.0.1:{PORT}:32400", "-e", "ALLOWED_NETWORKS=0.0.0.0/0",
                # Online, it looks the songs up and changes their names. Offline, it asks for a decoder for each
                # of them, and waits five seconds for an answer: this one's a no, at once.
                "--dns", "127.0.0.1", "--dns-opt", "timeout:1", "--dns-opt", "attempts:1",
                "--add-host", "servers.plex.tv:127.0.0.1",
                "-e", "TZ=UTC", "-v", f"{media.resolve()}:/media:ro", IMAGE)
        for _ in range(120):
            try:
                if self.get("/identity")["MediaContainer"].get("machineIdentifier"):
                    self.get("/library/sections")
                    return
            except (OSError, ValueError):
                pass
            time.sleep(1)
        raise RuntimeError("Plex didn't start:\n" + _docker("logs", "--tail", "40", NAME))

    def stop(self) -> None:
        _docker("rm", "-f", "-v", NAME)

    def request(self, path: str, method: str = "GET", **params):
        query = urllib.parse.urlencode(params, safe="><")
        request = urllib.request.Request(self.url + path + ("?" + query if query else ""), headers=PLAYER, method=method)
        with urllib.request.urlopen(request, timeout=20) as r:
            body = r.read()
        return json.loads(body) if body.strip().startswith(b"{") else body

    def get(self, path: str, **params):
        return self.request(path, **params)

    def add_library(self, name: str, folder: str, films: bool = False) -> str:
        """A library of one folder in `media`. Returns its number."""
        kind, agent, scanner = ("movie", "tv.plex.agents.movie", "Plex Movie") if films else (
            "artist", "tv.plex.agents.music", "Plex Music")
        self.request("/library/sections", "POST", name=name, type=kind, agent=agent, scanner=scanner, language="en-US",
                     location=f"/media/{folder}")
        return next(s["key"] for s in self.get("/library/sections")["MediaContainer"]["Directory"] if s["title"] == name)

    def wait_for(self, section: str, items: int, films: bool = False) -> dict[str, dict]:
        """What's in a library, by title, once it's this many items."""
        for _ in range(180):
            found = self.items(section, films)
            if len(found) == items and all(t.get("duration") for t in found.values()):
                return found
            time.sleep(1)
        listed = [(t.get("title"), t.get("duration")) for t in self.listed(section, films)]
        raise RuntimeError(f"Plex has {listed} in library {section}, not {items} items\n{self.scanner_log()}")

    def scanner_log(self) -> str:
        """The end of what Plex wrote while it looked through the folders."""
        folder = "/config/Library/Application Support/Plex Media Server/Logs"
        return subprocess.run(["docker", "exec", NAME, "sh", "-c", f'cd "{folder}" && tail -n 60 *Scanner*.log'],
                              capture_output=True, text=True).stdout

    def listed(self, section: str, films: bool = False) -> list[dict]:
        return self.get(f"/library/sections/{section}/all", type=1 if films else 10)["MediaContainer"].get("Metadata", [])

    def items(self, section: str, films: bool = False) -> dict[str, dict]:
        return {t["title"]: t for t in self.listed(section, films)}

    def rename(self, section: str, track: dict, title: str) -> None:
        self.request(f"/library/sections/{section}/all", "PUT",
                     **{"type": 10, "id": track["ratingKey"], "title.value": title, "title.locked": 1})

    def forget_deleted(self, section: str, items: int) -> None:
        """Look at a library's folder again, until only this many items are left."""
        self.get(f"/library/sections/{section}/refresh")
        for _ in range(60):
            self.request(f"/library/sections/{section}/emptyTrash", "PUT")
            if len(self.items(section)) == items:
                return
            time.sleep(1)
        raise RuntimeError(f"Plex still has {len(self.items(section))} items in library {section}, not {items}")

    def remove_library(self, section: str) -> None:
        self.request(f"/library/sections/{section}", "DELETE")

    def play(self, track: dict, until: float = 1.0, steps: int = 4, pause: float = 1.0) -> tuple[int, int]:
        """Play a song as a Plex app reports it, until this share of it. Returns when it began and stopped.
        (In steps: Plex doesn't count a song someone skipped half of in one go.)"""
        began = int(time.time())
        common = {"ratingKey": track["ratingKey"], "key": track["key"], "duration": track["duration"]}
        for step in range(steps):
            self.get("/:/timeline", state="playing", time=int(track["duration"] * until * step / (steps - 1)), **common)
            time.sleep(pause)
        self.get("/:/timeline", state="stopped", time=int(track["duration"] * until), **common)
        return began, int(time.time())

    def mark_played(self, track: dict) -> None:
        """"Mark as played", or a play synced from elsewhere: Plex counts it, with no history."""
        self.get("/:/scrobble", key=track["ratingKey"], identifier="com.plexapp.plugins.library")
