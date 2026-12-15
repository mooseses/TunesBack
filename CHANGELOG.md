# Changelog

Each release's section here becomes its notes on GitHub (`packaging/release_notes.py`).

## 2.0.0b3

**TunesBack 2.0 Beta 3.** (In progress.)

### New

- **Covers for songs whose files are out of reach.** When a song's file has no cover or can't be found (a library on a NAS that isn't mounted, say), TunesBack looks the album up by artist and album name on Apple's iTunes Search. Only those two names are sent; turn it off in Settings (*Look up missing covers online*). The privacy policy lists Apple alongside the other services.

### Fixed

- **The AppImage starts on newer Linux systems** (Bazzite and Fedora 45 among them). It used to carry an older C++ runtime that kept the system's graphics drivers from loading, so it closed before showing a window. The Linux downloads now use the system's own C++, graphics, font and GTK libraries.

## 2.0.0b2

**TunesBack 2.0 Beta 2.** Two more places your listening lives, more tiles that fit the Medium size, and syncing that holds up when things change. Still a beta; please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### New

- **foobar2000:** add the XML from Library → Playback Statistics → Export statistics, one file or a folder of exports taken over time.
- **Rockbox players:** plug one in and TunesBack finds it, then reads its playback log, scrobbler log and database. Nothing on the player is changed. Listens from players without a clock are counted as undated and left out of the stats.
- **Medium tiles** for Top artist, album and song, the top lists, Genres, Listening Age, Release decades, Time of day, Day of the week and more. Only the month calendar still needs the largest size.

### Fixed

- An account synced while empty no longer loses its history when the first real import is stopped.
- Each sync looks at the last two weeks again, so late scrobbles show up and edits or deletions on the service are followed (never after a stopped or failed sync, and never more than a handful of listens at once).
- Songs match across services despite different quote styles, explicit tags, featured artists and "&"/"and" between names. Remasters, live versions and remixes stay separate.
- A rebuilt iTunes library no longer floods one period with a song's whole history.
- A track's cover comes from its newest listen, and the service's cover is used when the library's file is missing.
- The Overview no longer leaves holes between tiles.
- The Linux build runs on Fedora 45.

## 2.0.0b1

**TunesBack 2.0 Beta 1.** A rebuilt TunesBack: more sources, an Overview you arrange yourself, Wrapped cards, and a window that feels at home on each system. This is a beta, so expect rough edges; please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### New

- **More sources:** Last.fm and ListenBrainz (every scrobble, with when you played it) and Spotify's listening history download, alongside iTunes / Apple Music. Use them on their own or together, without counting the same listen twice.
- **When you listen:** listening by hour and weekday, month by month, your longest streak, busiest day and the artists you discovered (for sources with listening times).
- **Overview tiles:** widgets arranged like the Windows Phone Start screen (Medium, Wide and Large tiles); add, remove, resize and rearrange them.
- **Wrapped cards:** story or square images in several layouts and nine themes, with Shuffle, Mix and per-card editing.
- **Listening Age** has its own page, with the calculation explained using your own numbers. It's opt-in for the Overview and Wrapped.
- **Services page:** sync status, history imported and recent syncs for your accounts.
- **Native window styles:** the macOS sidebar and Liquid Glass controls on macOS Tahoe, Mica on Windows 11, a menu bar everywhere (the global menu on KDE Plasma).
- **Check for updates** from About TunesBack, and once a day on its own (you can turn that off in Settings), with an option to get beta versions.
- **Privacy policy:** TunesBack collects no data. It lists every online service TunesBack talks to, including GitHub for update checks.

### Downloads

- **Intel Macs** have their own download again (fixes [#5](https://github.com/mooseses/TunesBack/issues/5)).
- **Linux:** `.deb`, `.rpm`, Arch (`.pkg.tar.zst`), Flatpak and AppImage, plus a `.tar.gz`.
- **Windows:** a portable `.zip` next to the installer.
- The app icon is sized like other apps' in the Dock, taskbar and launchers (fixes [#6](https://github.com/mooseses/TunesBack/issues/6)).

### Changed

- The interface is now a web page in a native window (pywebview) instead of Flet, so it starts faster and looks the same everywhere.
