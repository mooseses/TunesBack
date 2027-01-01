# Changelog

Each release's section here becomes its notes on GitHub (`packaging/release_notes.py`).

## 2.0.1

**TunesBack 2.0.1.** A fix for Linux, and a version for the Microsoft Store.

### New

- **TunesBack is on its way to the Microsoft Store.** That version is the same app, except that the Store installs its updates, so it has no update check of its own. If you already use TunesBack on Windows, it picks up your library and settings.

### Fixed

- **Linux: TunesBack opens on systems without the `libxkbcommon-x11` library.** No window opened there. TunesBack now brings the library along, and uses it only where yours is missing.

### Privacy policy

- It now says that the Microsoft Store's version doesn't ask GitHub for updates. Nothing else changed.

## 2.0.0

**TunesBack 2.0.** The biggest update so far, rebuilt from the ground up: many more places your music comes from, an Overview you arrange yourself, and new Wrapped cards. It's free and open source, and your music and your history stay on your computer.

### New since 1.2

- **Much more than iTunes.** foobar2000, Rockbox players, Plex, Last.fm, ListenBrainz and Spotify's listening history download, next to iTunes and Apple Music. *Others* reads Strawberry, Clementine, Rhythmbox, Kodi, MusicBee, MediaMonkey, Navidrome and Jellyfin, or a file you exported from any other app.
- **Several sources in one recap.** Their plays add up, and a play that more than one of them noted counts once. If one of them doesn't have the period you chose, TunesBack says so.
- **No more exporting for every recap.** TunesBack notes your iTunes play counts each time it opens, and works out what you played in between. Your older exports still count: add them to go further back.
- **An Overview you arrange yourself,** from tiles in several sizes.
- **When you listen:** by hour and weekday, month by month, your longest streak, your busiest day and the artists you discovered, for sources that keep the time of each play.
- **New Wrapped cards:** several layouts for each, nine themes, Shuffle, and your own touch on every card, as a story (9:16), portrait (4:5) or landscape (4:3).
- **Listening age has a page of its own,** counts everything you've ever played, and explains itself with your own numbers.
- **Missing covers explained.** When the drive your songs are on isn't connected, TunesBack tells you and helps you connect it.
- **At home on every system:** Liquid Glass on macOS Tahoe, Mica on Windows 11, and the global menu on KDE Plasma.
- **More downloads:** Linux (`.deb`, `.rpm`, Arch, Flatpak and AppImage), and a portable version for Windows.
- **Update checks,** once a day, which you can turn off in Settings.

### Coming from 1.2

- Install it over 1.2; on Windows, the installer removes the old version's files. The first start takes you through choosing your music apps, because 1.2 didn't remember your library.
- Your listening age may differ from the one in 1.2, which looked at the period you chose.
- TunesBack now goes online for the accounts you connect, for their covers and to check for updates. It still collects nothing. The [privacy policy](https://github.com/mooseses/TunesBack/blob/main/PRIVACY.md) lists everything it connects to.

### Good to know

- foobar2000, MusicBee and MediaMonkey are read from the files they write, and haven't been tried with the real apps yet. If yours looks wrong, please [say so](https://github.com/mooseses/TunesBack/issues/new/choose).

What changed during the betas is in the [changelog](https://github.com/mooseses/TunesBack/blob/main/CHANGELOG.md).

## 2.0.0rc2

**TunesBack 2.0 Release Candidate 2.** Fixes for what turned up in the first one, two of them for Windows. If nothing serious turns up now, this becomes 2.0. Please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### Fixed

- **Windows: the portable version opens its own window.** Unzipped from a download, it could open in your web browser instead, because Windows marks such files as coming from the internet and .NET, which draws the window, refused them.
- **Windows: songs on a drive with a letter of its own are found**, such as a network share that Windows shows as `T:`. TunesBack only looked at the share's network address, so it said that the drive wasn't connected, and album covers were missing.
- **The Overview's listening age is back in its tile.** While it asked whether to show your age there, it sat in the top left corner of the window.
- **The Overview's bar charts are to scale:** release decades, time of day, day of the week and month by month. Their tallest bars were squeezed to about the same height.
- **TunesBack's icon on Wrapped cards** no longer has a thin black edge around its corners.

## 2.0.0rc1

**TunesBack 2.0 Release Candidate 1.** Music on a network drive, also in the Flatpak on KDE, and Wrapped cards with options. The betas end here: if nothing serious turns up, this becomes 2.0. Please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### New

- **Network drives work in the Flatpak on KDE:** press *Connect*, enter the user name and password you have on the drive once, and album covers and a library on it are read from there, also after you restart. A Flatpak can't see the drives KDE connects, so TunesBack opens this one itself. It only ever reads from it. Everywhere else your system connects the drive, as before.
- **Wrapped cards have options.** Open a card to find the ones of its layout: the artist and album on the *Receipt* of your top songs, the size of the cover on the *Vinyl* of your #1 song (up to the whole record), and the numbers on the covers of your top albums' *Grid*. Shuffle keeps them.
- **Cards for posts, in portrait (4:5) and landscape (4:3),** each with layouts of its own. Portrait fills the most of a phone's feed; landscape fits the thumbnails that feeds make of a picture, so the title isn't cut off. They replace Square, and a deck that was square is now in portrait.

### Fixed

- **A library on a network drive keeps working after you log in again on KDE.** KDE gives the drive a new address at each login, and TunesBack kept looking at the old one. It now follows the drive, and reads the library as soon as you've connected it.
- **In the Flatpak**, a library on a network drive or a USB drive could show "Couldn't be read" for good. TunesBack now remembers where it really is. A library this already happened to has a *Choose again* button, which keeps your readings.
- **Skip connecting a drive in set-up and TunesBack now says why covers are missing**, on every page, with a button to connect it. Before, it only did so after a restart.
- **Wrapped cards, every layout looked over:**
  - Lists stay together instead of being spread over the whole card: top songs, top albums and new artists.
  - *Billboard* starts higher, and the genres in *Words* no longer sit right under the title.
  - In *Calendar* of your year in months, artists were printed over the number of plays.
  - The hours around the listening clock, and the years of the listening age's *Timeline*, ran into the margins.
  - A long name no longer makes the ones ranked below it look bigger, and no longer pushes the number of plays off its line.
  - Each card says which period it's about; the clock, the streak calendar and the summary didn't.
  - "1 artist", not "1 artists".
- Two changes to a Wrapped card right after each other could lose one of them.

### Changed

- **The [privacy policy](https://github.com/mooseses/TunesBack/blob/main/PRIVACY.md) now covers network drives** that TunesBack signs in to itself (only the Flatpak on KDE does): your user name and password stay on this computer, the password encrypted with a key from your system's password store, and are only used to sign in to that drive. Remove the last library that uses the drive and they're deleted. The Flatpak needs one more permission for it, to find the drive by its name on your network.
- The Flatpak uses the current Freedesktop runtime, 26.08. The one it used before no longer gets fixes.

## 2.0.0b4

**TunesBack 2.0 Beta 4.** Plex, and a way in for every other music app. Still a beta; please [report what you find](https://github.com/mooseses/TunesBack/issues/new/choose).

### New

- **Plex:** sign in on Plex's own page and choose your server. TunesBack reads the music you played from it, in Plexamp or any other Plex app, with the time of each play. It has to be a server you own, and only your own plays are read.
- **Others:** connect any app that keeps your songs and plays in a file. TunesBack finds Strawberry, Clementine, Rhythmbox, Kodi, MusicBee, MediaMonkey, Navidrome and Jellyfin by itself. For an app it doesn't know, choose its database or an exported `.xml`, `.json` or `.csv`: it works out what's in it and shows you a few songs to check first. It reads a copy and never touches the app's own file. This replaces every "Coming Soon" tile.
- **Rockbox:** set-up shows you to plug the player in, and moves on by itself when it's there.
- **Choose which sources a recap uses:** any mix of them, on the Library page or from the calendar button at the top, which now changes the period and the sources without leaving the page you're on.
- **TunesBack tells you when a source doesn't have the period you chose**, for example when your iTunes exports stop in October. A timeline shows what each source has, and one click switches to the dates they share. Until now the recap quietly used whatever readings were closest.

### Changed

- **Plays from different sources add up**, and a play that several of them noted counts once. TunesBack used to ask whether your sources "record the same listening" and, unless you changed it, only counted each song from the source with the most plays: with iTunes and Spotify, for example, the plays of one of them went missing. Now it works that out by itself, and asks one thing only when it can't know: whether iTunes or foobar2000 sends its plays to Last.fm or ListenBrainz. Recaps of several sources can show more plays than before.
- **Listening age is about everything you've ever played**, in all of your sources, instead of the recap's period. Yours may change.
- **The Listening age page is simpler, with a new animation:** your music rises by release year, the five years you play most light up, and there's your age, with one sentence on why. It plays once, and TunesBack remembers the result; *Replay* shows it again. How it's calculated is folded underneath.
- **The Library page is new:** one timeline of your sources with the recap to make from them. Reading, syncing and removing them is on the Services page.
- An iTunes or foobar2000 library whose readings are mostly from outside the period is left out of a recap of several sources, instead of counting plays from another time.
- **The [privacy policy](https://github.com/mooseses/TunesBack/blob/main/PRIVACY.md) now covers Plex:** what's sent to plex.tv and to your server, that the sign-in stays on this computer, and how to end it. Nothing changes if you don't connect Plex.
- The welcome screen has its first headline back.

### Fixed

- **Listening age** no longer asks you to calculate it again each time TunesBack opens, or counts years that are still to come in your era.
- **Rockbox:** listens are dated when the song started, not when it ended. Those from earlier betas are corrected once, the next time TunesBack opens. Two songs logged in the same second no longer count as one.
- **ListenBrainz:** listens in the same second no longer go missing, or get removed by a later sync, when one page of your history ends between them.
- **Spotify:** downloads from before 2023 (`endsong_0.json`), and ones zipped again on a Mac, are read instead of turned away.

### Tested against the real thing

Every night, and before each release, TunesBack now reads what Rockbox, ListenBrainz's own server, Plex, Strawberry, Clementine, Rhythmbox, Kodi, Elisa, Navidrome and Jellyfin wrote after playing real files. MusicBee and MediaMonkey haven't been tried with the real apps yet, so please say if yours looks wrong.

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
