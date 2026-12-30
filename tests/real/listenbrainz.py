"""ListenBrainz's own server, a released version, in Docker (tests/real/listenbrainz.compose.yml)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

COMPOSE = Path(__file__).with_name("listenbrainz.compose.yml")
PORT = os.environ.get("LISTENBRAINZ_PORT", "18103")
IMAGE = "metabrainz/listenbrainz"


def newest_release() -> str:
    """The latest release on Docker Hub, e.g. v-2026-12-23.0."""
    with urllib.request.urlopen("https://auth.docker.io/token?service=registry.docker.io"
                                f"&scope=repository:{IMAGE}:pull", timeout=30) as r:
        token = json.load(r)["token"]
    request = urllib.request.Request(f"https://registry-1.docker.io/v2/{IMAGE}/tags/list?n=10000",
                                     headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as r:
        tags = json.load(r)["tags"]
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400))
    dated = [m for m in (re.fullmatch(r"v-(\d{4}-\d\d-\d\d)\.(\d+)", t) for t in tags) if m and m[1] <= today]
    return max(dated, key=lambda m: (m[1], int(m[2])))[0]


class Server:
    api = f"http://127.0.0.1:{PORT}/1/"

    def __init__(self):
        self.version = os.environ.get("LISTENBRAINZ_TAG") or newest_release()

    def compose(self, *command: str) -> str:
        done = subprocess.run(["docker", "compose", "-p", "tunesback-listenbrainz", "-f", str(COMPOSE), *command],
                              env={**os.environ, "LISTENBRAINZ_TAG": self.version, "LISTENBRAINZ_PORT": PORT},
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"docker compose {command[0]}: {done.stderr[-2000:]}")
        return done.stdout

    def start(self) -> None:
        self.compose("up", "-d", "--quiet-pull")
        for _ in range(120):
            if self.count("nobody", missing=404) == 404:
                return
            time.sleep(1)
        raise RuntimeError("ListenBrainz didn't start:\n" + self.compose("logs", "--tail", "40", "api"))

    def stop(self) -> None:
        self.compose("down", "--volumes")

    def sign_up(self, name: str) -> str:
        """A new user. Returns their token, which scrobblers submit listens with."""
        code = ("import sys; from listenbrainz.webserver import create_app, db_conn; from listenbrainz.db import user\n"
                "app = create_app()\n"
                "with app.app_context():\n"
                "    user.create(db_conn, abs(hash(sys.argv[1])) % 10**6, sys.argv[1], 'test@example.org')\n"
                "    print('token', user.get_by_mb_id(db_conn, sys.argv[1])['auth_token'])\n")
        out = self.compose("exec", "-T", "api", "python3", "-c", code, name)
        return re.search(r"^token (\S+)", out, re.M)[1]

    def submit(self, token: str, listens: list[dict], kind: str = "import") -> None:
        """Submit listens as a scrobbler does. They're stored a moment later."""
        for start in range(0, len(listens), 500):
            request = urllib.request.Request(
                self.api + "submit-listens", json.dumps({"listen_type": kind, "payload": listens[start:start + 500]}).encode(),
                {"Authorization": f"Token {token}", "Content-Type": "application/json"})
            while True:
                try:
                    with urllib.request.urlopen(request, timeout=30) as r:
                        assert json.load(r) == {"status": "ok"}
                    break
                except urllib.error.HTTPError as e:
                    if e.code != 429:
                        raise
                    time.sleep(int(e.headers.get("X-RateLimit-Reset-In") or 1))

    def stored(self) -> int:
        """How many listens are stored, of all users, asked of the database (the API remembers its answer a while)."""
        out = self.compose("exec", "-T", "db", "psql", "-U", "postgres", "-At", "-d", "listenbrainz_listens",
                           "-c", "SELECT count(*) FROM listen")
        return int(out)

    def wait_for(self, listens: int, seconds: int = 60) -> None:
        for _ in range(seconds * 2):
            if self.stored() >= listens:
                return
            time.sleep(0.5)
        raise RuntimeError(f"{self.stored()} of {listens} listens were stored")

    def count(self, name: str, missing=None):
        try:
            with urllib.request.urlopen(f"{self.api}user/{name}/listen-count", timeout=5) as r:
                return json.load(r)["payload"]["count"]
        except urllib.error.HTTPError as e:
            return missing if e.code == 404 else None
        except OSError:
            return None
