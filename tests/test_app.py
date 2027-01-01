import json
import os
import sys
import threading
import time

import pytest

from tunesback.app import api as api_module
from tunesback.app import launch
from tunesback.app.api import Api
from tunesback.app.menu import SEPARATOR, menu_for, menu_json
from tunesback.app.settings import Settings, where_it_is


def test_menu_has_no_stray_separators_and_hides_quit_on_macos():
    for platform in ("windows", "linux", "macos"):
        for _, entries in menu_for(platform):
            assert entries and entries[0] is not SEPARATOR and entries[-1] is not SEPARATOR
            assert all(not (a is SEPARATOR and b is SEPARATOR) for a, b in zip(entries, entries[1:]))
    commands = lambda p: {i["command"] for m in menu_json(p) for i in m["items"] if i}
    assert "quit" in commands("windows") and "quit" not in commands("macos")


def test_the_stores_version_has_no_update_check_in_its_menu():
    commands = lambda menu: [i["command"] for m in menu for i in m["items"] if i]
    assert "check_updates" in commands(menu_json("windows"))
    store = menu_json("windows", from_store=True)
    assert set(commands(menu_json("windows"))) - set(commands(store)) == {"check_updates"}
    assert all(m["items"][0] and m["items"][-1] for m in store)


def test_menu_shortcuts_are_unique():
    shortcuts = [i["shortcut"] for m in menu_json("linux") for i in m["items"] if i and i["shortcut"]]
    assert len(shortcuts) == len(set(shortcuts))


def test_title_bar_setting(tmp_path):
    settings = Settings(tmp_path / "s.json")
    assert settings["title_bar"] == "custom"
    assert settings.update({"title_bar": "native"})["title_bar"] == "native"
    assert settings.update({"title_bar": "fancy"})["title_bar"] == "native"


def test_window_actions_without_a_window(tmp_path):
    api = Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")
    assert api.call("window_info", {}) == {"window": None}
    assert "error" in api.call("window_minimize", {})
    assert "error" in api.call("restart", {})
    assert api.call("state", {})["desktop"] is False


def test_the_log_folder_is_shown_where_other_programs_find_it(tmp_path, monkeypatch):
    """Windows keeps what the Microsoft Store's version writes in a folder of its own, which only
    TunesBack itself sees in the usual place. A link stands in for that here."""
    (tmp_path / "package" / "Logs").mkdir(parents=True)
    (tmp_path / "package" / "Logs" / "tunesback.log").touch()
    try:
        (tmp_path / "usual").symlink_to(tmp_path / "package", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    monkeypatch.setattr(api_module, "log_dir", lambda: tmp_path / "usual" / "Logs")
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert where_it_is(tmp_path / "usual" / "Logs") == tmp_path / "usual" / "Logs"  # elsewhere, a folder is where it says
    monkeypatch.setattr("platform.system", lambda: "Windows")
    opened = []
    monkeypatch.setattr(launch, "open_folder", opened.append)
    api = Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")
    there = os.path.realpath(tmp_path / "package" / "Logs")
    assert api.call("state", {})["log_dir"] == there
    api.call("open_logs", {})
    assert opened == [there]
    api.store.close()


def test_relaunch_command(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["tunesback", "--debug"])
    assert launch.relaunch_command() == [sys.executable, "-m", "tunesback", "--debug"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert launch.relaunch_command() == [sys.executable, "--debug"]


def test_an_appimage_restarts_from_its_file(monkeypatch, tmp_path):
    """The program inside an AppImage is on a mount that goes away when it closes."""
    mount = tmp_path / ".mount_TunesB"
    monkeypatch.setattr(sys, "argv", ["tunesback", "--debug"])
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(mount / "usr" / "lib" / "tunesback" / "TunesBack"))
    monkeypatch.setenv("APPDIR", str(mount))
    monkeypatch.setenv("APPIMAGE", "/home/me/TunesBack.AppImage")
    assert launch.relaunch_command() == ["/home/me/TunesBack.AppImage", "--debug"]
    # Started from some other AppImage (a file manager, say), it isn't one itself.
    monkeypatch.setenv("APPDIR", str(tmp_path / ".mount_Files"))
    assert launch.relaunch_command() == [sys.executable, "--debug"]


# ---------- starting other programs ----------

@pytest.fixture
def bundle(monkeypatch, tmp_path):
    """TunesBack as its Linux downloads run: PyInstaller points programs at the libraries in the
    bundle. Returns run(action, **args): what the program that action started got from it."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux only")
    inside = tmp_path / "TunesBack" / "_internal"
    seen = tmp_path / "seen.json"
    tools = tmp_path / "bin"
    tools.mkdir()
    program = f"""#!{sys.executable} -I
import json, os, sys
with open({str(seen)!r} + ".part", "w") as f:
    json.dump({{"args": sys.argv[1:], "env": dict(os.environ)}}, f)
os.replace({str(seen)!r} + ".part", {str(seen)!r})
"""
    for name in ("xdg-open", "TunesBack.AppImage"):
        (tools / name).write_text(program)
        (tools / name).chmod(0o755)
    monkeypatch.setattr(sys, "argv", ["tunesback"])
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(inside), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "TunesBack" / "TunesBack"))
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("LD_LIBRARY_PATH", str(inside))
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setenv("QT_PLUGIN_PATH", str(inside / "PyQt6/Qt6/plugins"))
    monkeypatch.setenv("XDG_DATA_DIRS", f"{inside}/share:/usr/share")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    api = Api(Settings(tmp_path / "s.json"), thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")

    class Window:
        def close(self):
            pass

    def run(action, **args):
        api.window = Window() if action == "restart" else None
        result = api.call(action, args)
        assert "error" not in result, result
        for _ in range(200):
            if seen.exists():
                return json.loads(seen.read_text())
            time.sleep(0.05)
        pytest.fail(f"{action} started nothing")

    run.tools = tools
    yield run
    api.store.close()


@pytest.mark.parametrize("action, args", [("open_website", {}), ("open_logs", {}),
                                          ("open_url", {"url": "https://www.last.fm/api/account/create"}), ("restart", {})])
def test_other_programs_dont_get_the_bundled_libraries(bundle, monkeypatch, action, args):
    monkeypatch.setenv("APPDIR", os.path.dirname(sys.executable))
    monkeypatch.setenv("APPIMAGE", str(bundle.tools / "TunesBack.AppImage"))
    # pywebview's, for TunesBack's window. A browser made with Qt would stop asking before a page may use the camera.
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--use-fake-ui-for-media-stream")
    env = bundle(action, **args)["env"]
    assert "LD_LIBRARY_PATH" not in env and "QT_PLUGIN_PATH" not in env
    assert "QTWEBENGINE_CHROMIUM_FLAGS" not in env
    assert env["XDG_DATA_DIRS"] == "/usr/share"


def test_other_programs_get_your_own_choices_back(bundle, monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/mine/lib")
    monkeypatch.setitem(launch.AT_START, "QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --use-fake-ui-for-media-stream")
    opened = bundle("open_url", url="https://listenbrainz.org/")
    assert opened["args"] == ["https://listenbrainz.org/"]
    assert opened["env"]["LD_LIBRARY_PATH"] == "/opt/mine/lib"
    assert opened["env"]["QTWEBENGINE_CHROMIUM_FLAGS"] == "--disable-gpu"


# ---------- settings ----------

def test_settings_saved_at_once_are_all_kept(tmp_path):
    """The window saves its size while the page saves a choice: the file has both, and is whole."""
    path = tmp_path / "s.json"
    settings = Settings(path)
    for i in range(60):
        start = threading.Barrier(2)

        def save(changes):
            start.wait()
            settings.update(changes)

        username = "x" * (i * 40 % 700)
        threads = [threading.Thread(target=save, args=(c,)) for c in
                   ({"window_size": [1000 + i, 700]}, {"lastfm_api_key": username})]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        kept = Settings(path)
        assert kept["window_size"] == [1000 + i, 700] and kept["lastfm_api_key"] == username


@pytest.mark.parametrize("damaged", ['{"lastfm_api_key": "KEY", "setup_d', "[]", "null"])
def test_a_damaged_settings_file_is_set_aside(tmp_path, damaged):
    path = tmp_path / "s.json"
    path.write_text(damaged)
    settings = Settings(path)
    assert settings["setup_done"] is False
    settings.update({"theme": "dark"})
    assert Settings(path)["theme"] == "dark"
    assert (tmp_path / "s.damaged.json").read_text() == damaged  # what was in it can still be looked up


def test_pre_2_snapshot_folder_is_adopted(tmp_path, library):
    from datetime import datetime
    from .conftest import track
    folder = library("2024.xml", [track(1, "A", plays=2)], datetime(2024, 1, 1)).parent
    settings = Settings(tmp_path / "s.json")
    settings.update({"last_folder": str(folder)})
    api = Api(settings, thumbnail_dir=tmp_path / "t", store_path=tmp_path / "l.sqlite")
    assert settings["setup_done"] is True
    assert len(api.call("library", {})["readings"]) == 1
