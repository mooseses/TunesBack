# Development

## Building from source

TunesBack requires Python 3.10 or newer.

```bash
git clone https://github.com/mooseses/TunesBack.git
cd TunesBack
python3 -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install .                                      # Linux: pip install ".[qt]" for the Qt web view
tunesback
```

TunesBack opens in a native window with the web view of the system: WebView2 on Windows, WebKit on macOS, and Qt WebEngine or WebKitGTK on Linux. If no web view is available, the application opens in your browser, which corresponds to the command `tunesback --browser`. On KDE Plasma, the global menu on Wayland requires the PyQt6 WebEngine packages of your distribution and a virtual environment that was created with `--system-site-packages`.

## Common commands

```bash
pip install -e ".[dev]"
pytest                                  # run the tests
tunesback --browser --debug             # open in a browser tab, with detailed logging
pyinstaller packaging/tunesback.spec    # build the application in dist/
```

## Running with test services

The command `python -m tests.fake_app` starts TunesBack with simulated services in a temporary home folder, and the option `--window` opens the desktop window. No account, Plex server or Rockbox player is therefore required.

- The setup locates a test iTunes library, a simulated Rockbox player and a Strawberry library automatically.
- The user name for Last.fm and ListenBrainz is "demo".
- The Spotify folder and the foobar2000 export are printed in the terminal.
- The sign-in to Plex completes after a moment.

## Tests

| Files | Scope |
|---|---|
| `tests/test_e2e.py` | The complete application in a browser. The tests require `playwright` and `playwright install chromium` |
| `tests/test_sync_properties.py` | Random listening histories, generated with Hypothesis, whose synchronization stops, fails and resumes at random |
| `tests/test_changes.py` | Changes after a synchronization, such as different spellings, a retagged or rebuilt library, and missing covers |
| `tests/test_read_only.py` | The guarantee that TunesBack only reads: the test fails if code that could write to a service is added |
| `tests/test_players.py` | Rockbox players with rotated, moved, uploaded and deleted logs, and with a rebuilt database. Every listen must count once, and the content of the player must remain unchanged |
| `tests/test_others.py` | Libraries of other apps, known and unknown, as well as files that are not music libraries and must be rejected |
| `tests/real/` | Real software instead of simulations |

The modules `tests/players.py` and `tests/databases.py` generate the data for these tests. The former writes Rockbox drives and foobar2000 exports byte for byte in the original format, in every version and byte order of the database, and simulates the scrobbler plugin as well as a desktop scrobbler.

A known gap receives a test with `xfail(strict=True)` until the problem is solved, and `pytest -rx` lists all such tests.

The tests in `tests/real/` use the simulator of Rockbox, the server of ListenBrainz, the official Plex server, Strawberry, Clementine, Rhythmbox, Kodi, Elisa, Navidrome and Jellyfin. These apps play real files, and TunesBack must report the same plays. Covers and a library are additionally read from a real Samba share. The **Real services** workflow runs these tests every night and before each release, together with a public history from Last.fm if the secret `LASTFM_API_KEY` is available.

## Project structure

```
tunesback/
  sources/     iTunes libraries, foobar2000 statistics, Rockbox players, files of other apps;
               Last.fm, ListenBrainz, Plex and Spotify listens
  library.py   the store of TunesBack: library readings and every listen (SQLite)
  recap.py     a report from any combination of sources over a period
  stats/       period activity, rankings, listening age, listening habits
  cards/       Wrapped cards: SVG canvas, text fitting, fonts, themes, layouts
  art/         locating music files and their artwork
  app/         the local API server, settings, window, menus, macOS integration
  web/         the interface (plain HTML, CSS and JavaScript, without a build step)
  updates.py   checking GitHub for new versions
packaging/     PyInstaller spec, icons, Linux packages, Flatpak and snap, release notes, smoke tests
```

The interface communicates with a small JSON API on `127.0.0.1`. The API requires a token that is created at each launch, and other websites consequently have no access.

Release builds can include a Last.fm API key from the repository secret `LASTFM_API_KEY`. When TunesBack runs from source, the environment variable `TUNESBACK_LASTFM_API_KEY` serves the same purpose.

## Pictures

The pictures in the README show the real application with a demo library. The following commands create the library and the pictures:

```bash
python packaging/demo/build_demo.py demo
python packaging/demo/readme_pictures.py demo docs/readme
```

## Releases

1. Change the version in `pyproject.toml` and `tunesback/__init__.py`.
2. Add the corresponding section to `CHANGELOG.md`.
3. Run the **Build** workflow on `main` with the option **Publish a release**, or push a tag such as `v2.0.0-rc.1`.
4. Open the draft of the new version in Partner Center, and submit the draft to the Microsoft Store.

The workflow builds every download, tests the Linux packages on Fedora and Arch Linux, and publishes the release with checksums and with notes from the changelog. Pre-release versions are published as pre-releases.

After a stable release, `.github/workflows/stores.yml` passes the version on to the following destinations. Each destination requires a secret of the repository and is omitted while the secret is missing. Once the secret is available, the job can be run again from the page of the workflow run.

| Destination | Secrets | Origin of the value |
|---|---|---|
| Flatpak repository on the website | `FLATPAK_GPG_KEY` | The private key that signs the repository, see below |
| Copr (Fedora) | `COPR_WEBHOOK` | The address for a custom webhook from the settings of the Copr project, followed by `tunesback/` |
| Snap Store | `SNAPCRAFT_STORE_CREDENTIALS` | The output of `snapcraft export-login --snaps=tunesback --acls=package_access,package_push,package_update,package_release -`, which expires and must then be created again |
| winget | `WINGET_TOKEN` | A classic personal access token of GitHub with the scope `public_repo` |
| Microsoft Store | `AZURE_AD_TENANT_ID`, `AZURE_AD_APPLICATION_CLIENT_ID`, `AZURE_AD_APPLICATION_SECRET`, `SELLER_ID` | [The instructions of Microsoft](https://learn.microsoft.com/windows/apps/publish/msstore-dev-cli/github-actions) |

The following commands create the key for the Flatpak repository and display the value of the secret. The key must be kept in a safe place as well, since a different key would require every user to add the repository again.

```bash
gpg --batch --passphrase '' --quick-generate-key TunesBack ed25519 sign never
gpg --armor --export-secret-keys TunesBack
```

Without the secrets for the Microsoft Store, the package is available as the artifact **Microsoft-Store-v…** on the page of the workflow run, and can be uploaded in Partner Center. The snap is available as the artifact **snap**.

The package for the Microsoft Store is not part of the release, since Windows installs the file only after Microsoft has signed it. The identity of the package in `packaging/windows_store.py` corresponds to the values in Partner Center. As the Store installs the updates of this version, TunesBack performs no update check when it runs from the package.
