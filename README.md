<div align="center">
  <img src="./tunesback/assets/icon.png" alt="TunesBack" width="112" height="112">

# TunesBack

**The replay statistics for the rest of us.**

A Wrapped-style recap for iTunes and Apple Music libraries, foobar2000, Rockbox players, Plex, Last.fm,
ListenBrainz and Spotify, worked out entirely on your computer.

[![Latest release](https://img.shields.io/github/v/release/mooseses/TunesBack?include_prereleases&label=download)](https://github.com/mooseses/TunesBack/releases)
[![Build](https://github.com/mooseses/TunesBack/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/mooseses/TunesBack/actions/workflows/build.yml)
[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)

**[Download](#download)** · [Website](https://mooseses.github.io/TunesBack/) · [Features](#features) · [Sources](#sources) · [How it works](#how-the-numbers-are-worked-out) · [Privacy](PRIVACY.md)

</div>

<p align="center">
  <img src="./docs/screenshots/overview-dark.jpg" alt="The Overview: tiles with listening time, plays, top artist, song and album, top artists and genres" width="100%">
</p>

> **TunesBack 2.0 is a release candidate:** if nothing serious turns up, it becomes the final version. It's a complete rewrite of 1.x, with more sources, an Overview you arrange
> yourself and shareable Wrapped cards. Please [report anything that looks wrong](https://github.com/mooseses/TunesBack/issues/new/choose).

## Why TunesBack?

Spotify has Wrapped and Apple Music has Replay. But if you keep your own music library, listen on an iPod,
or spread your listening over several apps, nobody tells you what your year sounded like.

TunesBack does. Point it at your iTunes or Apple Music library, foobar2000's playback statistics, a Rockbox
player, your Plex server, your Last.fm or ListenBrainz profile, or your Spotify history download, and it shows
your top songs, artists, albums and genres, when you listen, which era your music comes from, and turns it all into cards you can share. Use one source or combine them without counting the
same listen twice.

## Download

Get the latest version from **[Releases](https://github.com/mooseses/TunesBack/releases)**. Betas and release candidates are marked "Pre-release".

| System | File | |
|---|---|---|
| Windows 10 and 11 | `TunesBack-Windows-…-x64.exe` | Installer. `…-portable.zip` runs without installing |
| Mac with Apple silicon (M1 and later) | `TunesBack-macOS-…-arm64.dmg` | |
| Mac with an Intel processor | `TunesBack-macOS-…-x86_64.dmg` | |
| Debian, Ubuntu, Mint, Pop!_OS | `TunesBack-Linux-…-x86_64.deb` | `sudo apt install ./TunesBack-Linux-…-x86_64.deb` |
| Fedora and other RPM-based systems | `TunesBack-Linux-…-x86_64.rpm` | `sudo dnf install ./TunesBack-Linux-…-x86_64.rpm` |
| Arch, Manjaro, EndeavourOS | `TunesBack-Linux-…-x86_64.pkg.tar.zst` | `sudo pacman -U ./TunesBack-Linux-…-x86_64.pkg.tar.zst` |
| Any Linux, sandboxed | `TunesBack-Linux-…-x86_64.flatpak` | `flatpak install --user ./TunesBack-Linux-…-x86_64.flatpak` |
| Any Linux | `TunesBack-Linux-…-x86_64.AppImage` | Make it executable (`chmod +x`) and run it. Also as a `.tar.gz` |

- **Which Mac?** Apple menu → About This Mac: "Chip: Apple M…" is Apple silicon, "Processor: Intel…" is Intel.
- **macOS, first launch:** the app isn't notarized yet, so macOS asks first. Open **System Settings → Privacy & Security** and choose **Open Anyway**.
- **Linux:** every package brings its own Qt, so it doesn't depend on your system's web view. It needs glibc 2.35 or newer (Ubuntu 22.04, Debian 12, Fedora 36 and later). The Flatpak uses Flathub's `org.freedesktop.Platform` 26.08 runtime. On KDE, a Flatpak can't see the network drives your system connects, so if your library or songs are on one, TunesBack signs in to it itself: press **Connect** and enter the user name and password you have there.
- **Updates:** TunesBack checks GitHub once a day and offers new versions; you can also use **About TunesBack → Check for Updates**. Betas and release candidates are offered to people who already use one, or to anyone who turns on **Settings → Get beta versions**.

## Features

### Your stats, for any period

- **Overview:** listening time, plays, new finds, skips, your top artist, song and album, top lists, genres,
  release decades, when you listen and more, as tiles you arrange like the Windows Phone Start screen.
  **Customize** lets you drag them around, make them Medium, Wide or Large, remove them and add others.
- **Top charts:** songs, albums, artists, genres, release years, new finds and skipped songs, 10 to 100 rows,
  with album art.
- **Any period, from any of your sources:** this year, last year, the last 12 months, all time or your own dates.
  The calendar button at the top of each page changes both.
- **When you listen** (for sources that log every listen): by hour and weekday, month by month with your top
  artist, your longest streak, busiest day and the artists you discovered.
- **Hours, minutes or days, by plays or by time:** the **View** button at the top right switches both.

<p align="center">
  <img src="./docs/screenshots/charts.jpg" alt="Top charts" width="49%">
  <img src="./docs/screenshots/age.jpg" alt="Listening age" width="49%">
</p>

### Wrapped cards

<p align="center">
  <img src="./docs/screenshots/wrapped.jpg" alt="The Wrapped view with a deck of cards" width="100%">
</p>

- Story (1080 × 1920), portrait (1080 × 1350) or landscape (1440 × 1080) images of your top songs, #1 song, top albums, top artists,
  genres, minutes listened, a summary and, with listening dates, the listening clock, your year in months,
  your streak and discoveries.
- Each card has two or three **layouts** (a list, a spotlight, a receipt, a vinyl record, a calendar…) and nine
  **themes**, including **Cover**, which takes its colours from your top album's artwork.
- **Shuffle** gives every card its own layout and theme; **Undo** takes it back. Click a card to choose its
  design, hide it, or save just that one.
- Long titles shrink and wrap before they're cut short, and titles in other scripts (Japanese, Korean,
  Cyrillic, Arabic…) use a font installed on your computer.

### Listening Age

The era you keep coming back to: from everything you've ever played, TunesBack finds the five release years you played
most and works out how old you'd be if you were 18 in the middle of them. Its own page
explains it with your own numbers, and it only appears on the Overview or in Wrapped if you choose. [How it's calculated](#listening-age-1).

### At home on every system

- **macOS:** a native sidebar (Liquid Glass on macOS Tahoe), the macOS menu bar, and controls to match.
- **Windows 11:** Mica behind the window, TunesBack's own title bar (or the system's), slim auto-hiding scrollbars.
- **Linux:** the global menu on KDE Plasma, or a menu bar in the title bar that Alt shows and hides.
- Light and dark, or following the system. Keyboard shortcuts for every view.

### Private

TunesBack collects no data: no account, no analytics, no tracking. Your library and listening history stay on
your computer. It only goes online to read the accounts you connect, fetch album covers for them, and check for
updates. See the [Privacy Policy](PRIVACY.md).

## Sources

The first time you open TunesBack, it asks which music apps you use and sets each one up. Add more later from
**Library → Add source** or **File → Add Source…**.

**iTunes / Apple Music.** iTunes keeps a running play count per song, not a history, so TunesBack takes a
*reading* of your library each time it opens and compares readings to see what you played in between. It
finds the library on this computer or a network drive; otherwise point it to the file (in iTunes or Music:
**File → Library → Export Library**). Album covers come from the song files, so if those are on a drive that isn't
connected, TunesBack helps you connect it. Older exports can be added as extra readings to go further back. On
Windows, *Edit → Preferences → Advanced → Share iTunes Library XML with other applications* keeps the file
up to date.

**foobar2000.** foobar2000's Playback Statistics count plays per song. Export them with **Library →
Playback Statistics → Export statistics** and choose the file, or a folder you save exports into. Like iTunes,
each export is a reading: export again now and then (over the same file is fine) and TunesBack compares them.
The export names files rather than songs, so TunesBack reads titles and artists from the files' tags the first
time (from their names and folders when a file isn't on this computer) and remembers them.

**Rockbox.** Connect the player and TunesBack finds it. It reads, and never changes, three things a Rockbox
player can keep: the **playback log** (Rockbox 4: *Settings → Playback Settings → Logging*), the
**scrobbler log** the Last.fm Scrobbler plugin writes, and the **database's play counts** (*Settings → General
Settings → Database → Gather Runtime Data*). Logged listens are kept by TunesBack, so they stay after the
plugin moves the log or a desktop scrobbler empties it, and a listen found in several logs counts once. A
player with only its database works like iTunes, with a reading each time it's connected. The player's clock
has no time zone, so its times are taken to be in this computer's; players without a clock log no times, and
those listens are left out. Open TunesBack with the player plugged in now and then; it finds it again on
another drive letter or mount point.

**Last.fm.** Your user name and a free [API key](https://www.last.fm/api/account/create) (any app name works;
release builds may include one). The first import fetches your whole history (200 scrobbles a request, a few requests a
second); you can stop at any time and it carries on later. After that, each launch fetches what's new and checks
the last two weeks again, which picks up listens scrobbled late (an iPod's, once it's plugged in) and titles
corrected or listens deleted on Last.fm. Your profile's recent listening must be public.

**ListenBrainz.** Just your user name. Syncs work the same way as Last.fm's.

**Plex.** Sign in on Plex's own page and choose your server. TunesBack reads the music you played from it, in
Plexamp or any other Plex app, with the time of each play. It has to be a server you own, and only your own plays
are read, not those of the people you share it with. Plays that Plex only counted ("Mark as played", or from
before the server kept a history) have no date, so they're left out, and TunesBack says how many there are. The
sign-in is kept on your computer; Plex lists it under *Settings → Authorized Devices*, where you can end it.

TunesBack only reads from these services: it never scrobbles, edits or deletes anything on your accounts.

**Spotify.** In [Spotify's privacy settings](https://www.spotify.com/account/privacy/), request your **Extended
streaming history** (it can take a few days), then choose the `.zip` Spotify sends you. The quicker "Account
data" download works too, with your last year. A listen counts from 30 seconds on, like on Spotify; podcasts
and audiobooks are left out. Add a newer download to update.

**Others.** For any app that keeps your songs and plays in a file. TunesBack looks in the usual places for
Strawberry, Clementine, Rhythmbox, Kodi, MusicBee, MediaMonkey, Navidrome and Jellyfin; otherwise choose the file.
It can also read apps it has never heard of: point it to a database, or an exported `.xml`, `.json` or `.csv`, and
it works out which columns hold titles, artists and plays, then shows you a few songs to check before anything is
added. On a server several people use, you say who you are. Apps that log each listen (Navidrome, MediaMonkey) show
when you listened; the rest work like iTunes, with a reading whenever their file changes. TunesBack reads a copy
and never touches the app's own file.

The **Services** page shows every app you've connected and how it's doing: what's in a library or player and when
it was last read, or an account's sync status, how much history is imported and its recent syncs. **Connect more…**
adds another.

## How the numbers are worked out

### Choosing sources and a period

The **Library** page and the calendar button show what each source has on one timeline, with the period you chose
over it. Tick the sources the recap should use; ones you connect later are included until you untick them.

Not every source has every period. An account or a player's log has each listen from the day it began. An iTunes or
foobar2000 library only has its readings, and a Spotify download ends when you asked for it. When a source you ticked
doesn't have the whole period, TunesBack says so before you make the recap, shows the gap, and offers the dates your
sources do have. A library is counted between its two readings closest to the period's ends; if that
takes in time outside the period, that part of its line is yellow. When they say
nothing about the period (most of the time between them lies outside it), the recap leaves the library out. A dot on
the calendar button means the recap you're looking at has such a gap.

### Combining sources

Plays from different apps add up. The same play noted by several of them counts once:

- **Sources that log every listen** (Last.fm, ListenBrainz, Spotify, Plex, a Rockbox player's log) are compared play by
  play: the same song at the same time is one listen, so Spotify scrobbling to Last.fm doesn't count twice.
- **Play counts** (iTunes, foobar2000) don't say when each play was. If you use one together with Last.fm or
  ListenBrainz, TunesBack asks whether that app sends its plays there. If it does, each song counts once, from the
  source with more plays; if it doesn't, they add up.
- **The same library twice** (two exports of it, or a library you moved from one app to another with its play
  counts) counts once.

Songs are matched across sources by title and main artist, ignoring case, accents and the way services spell
the rest differently: curly or straight quotes, an "[Explicit]" tag, featured artists in the title or the artist
("Song (feat. X)", "Artist feat. X") and "&", "and" or "," between names ("A & B", "A, B"). Remasters, live
versions, remixes and edits count as different songs. Rankings still show names as the source wrote them, and
duos like "Simon & Garfunkel" stay together.

Sources that log listens borrow genre, release year, length and artwork from your iTunes library when a song
is in it, so genres and Listening Age work for them too. Their artwork comes from the music file when it's
there, otherwise from the service's cover. Last.fm doesn't record song lengths, so for songs
that aren't in your library, listening time uses an average length and is marked as estimated.

### New finds

- **Last.fm, ListenBrainz, Plex and Spotify:** a song whose first play ever falls in the period. **Discoveries** do
  the same for artists, once there's at least a month of history before the period.
- **iTunes, foobar2000 and a Rockbox database:** a song added to your library during the period and played. TunesBack matches songs between readings by
  iTunes' **Persistent ID**, which survives renaming, moving and re-tagging; if IDs changed (a rebuilt
  library), it falls back to title, artist and album when that's unambiguous, then to the same looser matching as
between sources. A track the library says was added before the period but that still can't be matched is left
out of the period, rather than counting its whole history in it.

### Listening Age

It's about everything you've ever played in all of your sources, whatever period your recap covers, so it gets
better with each one you add.

1. Add up all of your plays by each song's release year.
2. Slide a five-year window over those years and find the window with the most plays: your era.
3. Assume you were 18 in the middle of it: **Listening Age = this year − (middle of your era − 18)**.

For example, an era of 2010–2014 has its middle in 2012, so you'd have been born in 1994 and your Listening
Age in 2025 is 31. A Listening Age below your real age means you lean towards newer music; above it, older.
The code is in `tunesback/stats/listening_age.py`.

## Troubleshooting

**Album art is missing.** TunesBack reads artwork embedded in your music files (or a `cover.jpg`,
`folder.jpg` or `front.jpg` next to them). Artwork iTunes downloaded with "Get Album Art" is stored elsewhere
and can't be read. Files on a network share need it to be connected: TunesBack shows you how. TunesBack converts paths
between systems: UNC paths on Windows, GVFS and KIO mounts on Linux, `/Volumes` on macOS.

**Something else looks wrong.** Turn on the **Dev space** in Settings, then **Dev space → Detailed logging**,
reproduce the problem and attach the end of the log to an [issue](https://github.com/mooseses/TunesBack/issues/new/choose).
Logs are in:

- macOS: `~/Library/Logs/TunesBack/`
- Windows: `%LOCALAPPDATA%\TunesBack\Logs\`
- Linux: `~/.cache/TunesBack/logs/`

**Starting over.** **Dev space → Start over** resets every setting and returns to set-up, optionally
forgetting your library too.

## Building from source

Requires Python 3.10 or newer.

```bash
git clone https://github.com/mooseses/TunesBack.git
cd TunesBack
python3 -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install .            # on Linux: pip install ".[qt]" for the Qt web view
tunesback
```

TunesBack opens in a native window using the system's web view (WebView2 on Windows, WebKit on macOS, Qt
WebEngine or WebKitGTK on Linux), or in your browser if there isn't one (`tunesback --browser`). On KDE
Plasma, use your distribution's PyQt6 WebEngine packages (in a venv made with `--system-site-packages`) for the
global menu on Wayland.

### Development

```bash
pip install -e ".[dev]"
pytest                                  # the tests
tunesback --browser --debug             # in a browser tab, with detailed logging
pyinstaller packaging/tunesback.spec    # the app, in dist/
```

No Last.fm, ListenBrainz or Spotify account, Plex server or Rockbox player? `python -m tests.fake_app` runs TunesBack
against fake services in a throwaway home (add `--window` for the desktop window). Set-up finds a test iTunes
library and a fake Rockbox player on its own; use "demo" as the Last.fm and ListenBrainz user name, and the
Spotify folder and foobar2000 export it prints. Signing in to Plex works by itself after a moment, and Others finds a Strawberry library. `tests/test_e2e.py` clicks through the same
thing in a browser: install `playwright` and run `playwright install chromium` to include it in `pytest`.

`tests/test_sync_properties.py` syncs many made-up histories with Hypothesis (stopping, failing and resuming at
random), and `tests/test_changes.py` covers what changes after a sync: spellings that differ between services, a
retagged or rebuilt library, covers that break. A known gap gets an `xfail(strict=True)` test (listed by
`pytest -rx`) until it's fixed. `tests/test_read_only.py` fails if code that could write to a service appears: TunesBack only reads.

`tests/players.py` writes Rockbox drives and foobar2000 exports byte for byte as the real ones are written (the
database in every version and byte order), and plays the scrobbler plugin and a desktop scrobbler.
`tests/test_players.py` walks players through rotated, moved, uploaded and deleted logs, a rebuilt database and
random histories (Hypothesis), checking that every listen counts once and that nothing on the player changes.
`tests/databases.py` does the same for other apps' libraries, known and unknown, with a drawer of files that
aren't music libraries at all, which `tests/test_others.py` makes sure are turned away.

`tests/real/` has no stand-ins: Rockbox's simulator, ListenBrainz's own server, the official Plex server,
Strawberry, Clementine, Rhythmbox, Kodi, Elisa, Navidrome and Jellyfin play real files, and TunesBack has to agree
with them about what was played. Covers and a library are read from a real Samba share. The **Real services** workflow runs them every night and before each release,
along with a public history read from Last.fm itself (when there's a `LASTFM_API_KEY` secret).

```
tunesback/
  sources/     iTunes libraries, foobar2000 statistics, Rockbox players, other apps' files; Last.fm, ListenBrainz, Plex and Spotify listens
  library.py   TunesBack's store: library readings and every listen (SQLite)
  recap.py     a report from any mix of sources over a period
  stats/       period activity, rankings, Listening Age, when you listen
  cards/       Wrapped cards: SVG canvas, text fitting, fonts, themes, layouts
  art/         finding music files and their artwork
  app/         the local API server, settings, window, menus, macOS integration
  web/         the interface (plain HTML, CSS and JavaScript; no build step)
  updates.py   checking GitHub for new versions
packaging/     PyInstaller spec, icons, Linux packages and Flatpak, release notes, smoke tests
```

The interface talks to a small JSON API on `127.0.0.1` that needs a per-launch token, so other websites can't
reach it. Release builds can include a Last.fm API key from the `LASTFM_API_KEY` repository secret; from
source, set `TUNESBACK_LASTFM_API_KEY`.

### Releasing

Bump the version in `pyproject.toml` and `tunesback/__init__.py`, add its section to `CHANGELOG.md`, then
run the **Build** workflow on `main` with **Publish a release** ticked (or push a tag like `v2.0.0-beta.2`).
It builds every download, tests the Linux packages on Fedora and Arch, and publishes the release with notes
from the changelog and checksums. Pre-release versions are published as pre-releases.

## Credits

- [pywebview](https://pywebview.flowrl.com/) for the native window, [resvg](https://github.com/linebender/resvg)
  (via [resvg-py](https://github.com/baseplate-admin/resvg-py)) to draw cards, [Pillow](https://pillow.readthedocs.io/),
  [mutagen](https://mutagen.readthedocs.io/) and [python-dateutil](https://dateutil.readthedocs.io/). On Linux also
  [smbprotocol](https://github.com/jborean93/smbprotocol) and [jeepney](https://gitlab.com/takluyver/jeepney).
- Typefaces under the SIL Open Font License: [Figtree](https://github.com/erikdkennedy/figtree),
  [Instrument Serif](https://github.com/Instrument/instrument-serif), [Space Mono](https://github.com/googlefonts/spacemono)
  and [Anton](https://github.com/googlefonts/AntonFont).
- App and service logos from [Simple Icons](https://simpleicons.org/) (CC0); the ListenBrainz logo is by the
  [MetaBrainz Foundation](https://github.com/metabrainz/design-system) (CC BY-SA 4.0). The logos of
  [Rockbox](https://github.com/Rockbox/rockbox), [MediaMonkey](https://github.com/mediamonkeyserver/mms), [Rhythmbox](https://gitlab.gnome.org/GNOME/rhythmbox)
  (all GPL-2.0+), [Navidrome](https://github.com/navidrome/navidrome), [Clementine](https://github.com/clementine-player/Clementine)
  and [Strawberry](https://github.com/strawberrymusicplayer/strawberry) (all GPL-3.0) come from their own projects;
  MusicBee's is [its own](https://www.getmusicbee.com/). The marks belong to their owners and only name the apps
  and services.

## License

[GPL-3.0](LICENSE).
