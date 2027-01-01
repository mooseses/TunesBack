"""TunesBack only reads from Last.fm, ListenBrainz, Plex and the other services: it never scrobbles,
loves, deletes or edits anything there. Nor does it change anything on a network share. A bug on that
path would damage someone's history or music for good, so these tests fail as soon as code that could
write appears.

One request isn't a plain read: signing in to Plex starts with asking plex.tv for a code. It
belongs to nobody yet, and changes nothing of anyone's.

If writing back is ever added on purpose, it needs its own tests (against the fakes in
tests/fakes.py, which record any write in FakeService.writes) before these come off.
"""
import ast
import re
from pathlib import Path

import tunesback

PACKAGE = Path(tunesback.__file__).parent

# Calls on the services that change a user's data.
WRITE_ENDPOINTS = re.compile(
    r"track\.(scrobble|updateNowPlaying|love|unlove|removeScrobble|addTags|removeTag)"
    r"|auth\.(getSession|getMobileSession|getToken)|api_sig"
    r"|submit-listens|delete-listen|feedback/recording-feedback|/playlist/create"
    r"|:/(scrobble|unscrobble|rate|timeline|progress)|/refresh\b|/playlists|api/v2/(users|friends|home)",
    re.IGNORECASE)
# (file, what's asked for), as written there.
SIGN_IN = ("sources/plex.py", "PLEX_TV + 'api/v2/pins?strong=true'")


def sources():
    for path in sorted(PACKAGE.rglob("*.py")):
        yield path, path.read_text(encoding="utf-8")


def test_no_service_write_calls_are_named():
    found = [f"{path.relative_to(PACKAGE)}: {m.group()}"
             for path, text in sources() for m in WRITE_ENDPOINTS.finditer(text)]
    assert not found, found


def test_web_requests_only_get():
    """No request is built with a body or a method other than GET, except the one for a sign-in code."""
    found, sign_ins = [], 0
    for path, text in sources():
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name not in ("Request", "urlopen", "request", "HTTPConnection", "HTTPSConnection"):
                continue
            if node.args and (path.relative_to(PACKAGE).as_posix(), ast.unparse(node.args[0])) == SIGN_IN:
                sign_ins += 1
                continue
            for kw in node.keywords:
                if kw.arg == "data" or (kw.arg == "method" and not (
                        isinstance(kw.value, ast.Constant) and kw.value.value == "GET")):
                    found.append(f"{path.relative_to(PACKAGE)}:{node.lineno} {name}({kw.arg}=...)")
            if name == "urlopen" and len(node.args) > 1:
                found.append(f"{path.relative_to(PACKAGE)}:{node.lineno} urlopen with a body")
    assert not found, found
    assert sign_ins == 1


def test_the_http_client_only_has_get():
    from tunesback.sources.http import Client

    public = {name for name in vars(Client) if not name.startswith("_") and callable(getattr(Client, name))}
    assert public == {"get"}, f"new ways to call a service: {public - {'get'}}"


def test_shares_are_only_read():
    """Only shares.py talks to a share, through these functions, and opens files for reading."""
    found = {path.relative_to(PACKAGE).as_posix() for path, text in sources() if re.search(r"\bimport smb|\bfrom smb", text)}
    assert found == {"shares.py", "cards/selftest.py"}
    tree = ast.parse((PACKAGE / "shares.py").read_text(encoding="utf-8"))
    asked = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_ask"]
    assert {node.args[1].value for node in asked} == {"open_file", "listdir", "stat"}
    assert [kw.value.value for node in asked for kw in node.keywords if kw.arg == "mode"] == ["rb"]
    direct = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute) and ast.unparse(node.value) == "_client()"}
    assert direct == {"register_session"}
