# Changelog

Each release's section here becomes its notes on GitHub (`packaging/release_notes.py`).

## 2.0.0b3

**TunesBack 2.0 Beta 3.** Linux downloads that work beyond Ubuntu, help when the drive your songs are on isn't connected, and a Services page for every app. Still a beta; please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### New

- **TunesBack notices when the drive your songs are on isn't connected**, instead of quietly leaving out their album covers, and helps you connect it: in set-up, and in a reminder when it opens. Your system asks for a network drive's password; TunesBack never sees it.
- **The Flatpak can read music on USB drives and network shares**, for their covers.

### Changed

- **Top songs and Most skipped** show three songs in Medium and Wide, and larger ones in Large. **Top albums** fills its Large tile with covers.
- **The Services page shows every app you've connected**, iTunes, foobar2000 and Rockbox included, and says when one couldn't be read. *Connect more…* adds others.
- **Set-up** shows the apps you can connect first, each app with its own logo. Adding another one later marks those you've connected already.

### Fixed

- **The AppImage starts on newer Linux systems** (Bazzite and Fedora 45 among them). It used to carry an older C++ runtime that kept the system's graphics drivers from loading, so it closed before showing a window. The Linux downloads now use the system's own C++, graphics, font and GTK libraries.
- **Last.fm, ListenBrainz and update checks work on every Linux system.** The downloads looked for the system's security certificates where Ubuntu keeps them, so on Fedora, Bazzite and others each connection failed as if you were offline.
- **Choosing a file or folder opens your desktop's own dialog in the Linux downloads**, with your bookmarks and network drives, instead of a plain one.
- **Wrapped shows the recap you just made.** After choosing another period, the page kept showing the previous recap's cards (saved images were right).
- **Your history stays when adding a library again goes wrong.** Choosing a library, export or player you already had while its file was damaged or empty removed it with everything read from it.
- **Spotify's two downloads no longer count twice.** Importing both the Account data and the Extended streaming history doubled the listens they share. Import either one again to clean up.
- **Rockbox:** listens aren't added again after your computer's time zone changes, and turning on logging no longer hides the plays counted before it.
- Tiles on the Overview look the same while you customize it. They used to get taller, and to change their layout when you pressed them.
- The previews in *Add widgets* show their covers, and no longer show some words twice.
- Links, the logs folder and *Restart now* work in the Linux downloads: other programs were started with TunesBack's own libraries, and the AppImage couldn't start itself again.
- Settings saved at the same moment no longer damage the settings file. If it's damaged anyway, it's kept as `settings.damaged.json`, and TunesBack starts with fresh settings instead of not at all.
- A library file caught half-written no longer stops the other libraries from being read, and a download cut off half-way is tried again. A cover cut off half-way no longer takes the others down with it.
- foobar2000 songs named after their file, because the drive wasn't connected, get their real names with the next export.
- Removing an account while it syncs can no longer put its listens in the next account you add.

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
