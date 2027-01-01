# Sources

At the first launch, TunesBack asks which music apps you use and guides you through the setup of each app. Further sources can be added at any time under **Library → Add source** or **File → Add Source…**.

- [Two types of sources](#two-types-of-sources)
- [iTunes and Apple Music](#itunes-and-apple-music)
- [foobar2000](#foobar2000)
- [Rockbox](#rockbox)
- [Plex](#plex)
- [Last.fm](#lastfm)
- [ListenBrainz](#listenbrainz)
- [Spotify](#spotify)
- [Other apps](#other-apps)
- [The Services page](#the-services-page)

## Two types of sources

**Play counts.** Apps such as iTunes store the number of plays for each song, without the date of each play. TunesBack therefore records the state of such a library as a *reading*, and the comparison of two readings reveals what was played in between.

**Listens.** Services such as Last.fm store every play with its date and time. These sources additionally show when you listen, including hours, weekdays and streaks.

TunesBack reads from all sources and never modifies any of your accounts, players or libraries.

## iTunes and Apple Music

TunesBack locates the library on this computer or on a network drive and records a new reading each time the application opens. If the library is not located automatically, select the library file yourself. In iTunes and Music, the command **File → Library → Export Library** creates such a file. On Windows, the option **Edit → Preferences → Advanced → Share iTunes Library XML with other applications** ensures that the file remains up to date.

Older exports can be added as additional readings and extend your recap further into the past. Album covers originate from the song files. If these files are stored on a drive that is not connected, TunesBack assists you with the connection.

## foobar2000

The Playback Statistics component of foobar2000 counts the plays of each song. Export these statistics with **Library → Playback Statistics → Export statistics**, and select the exported file or a folder that contains several exports. Each export represents one reading. A new export from time to time, which may replace the previous file, allows TunesBack to compare the results.

The export contains file names instead of song titles. TunesBack consequently reads titles and artists from the tags of the files during the first import and stores the result. For files that are not available on this computer, the names of the files and folders are used instead.

## Rockbox

TunesBack recognizes a player as soon as it is connected, and reads up to three types of data that Rockbox can record:

| Data | Setting in Rockbox |
|---|---|
| Playback log | Rockbox 4: **Settings → Playback Settings → Logging** |
| Scrobbler log | The Last.fm Scrobbler plugin |
| Play counts in the database | **Settings → General Settings → Database → Gather Runtime Data** |

TunesBack stores the logged listens permanently. They consequently remain available after the plugin moves the log or after a desktop scrobbler clears the file, and a listen that appears in several logs is counted once. A player that provides only the database is treated like iTunes, with one reading per connection.

The clock of the player has no time zone, and its times are therefore interpreted in the time zone of this computer. Players without a clock record no times, and the recap does not include such listens. It is sufficient to open TunesBack with the connected player from time to time, and a different drive letter or mount point has no effect on the recognition of the player.

## Plex

Sign in on the website of Plex and choose your server. TunesBack reads the music that you played from this server in Plexamp or in any other Plex app, including the time of each play. The server must belong to you, and only your own plays are read, without those of the people who share the server.

Plays that Plex counted without a date, such as songs marked as played or plays from the time before the server recorded a history, are not included in the recap. TunesBack displays the number of such plays. The sign-in is stored on your computer and can be revoked in Plex under **Settings → Authorized Devices**.

## Last.fm

TunesBack requires your user name and a free [API key](https://www.last.fm/api/account/create), for which any application name is accepted. Release builds may already contain a key. Your profile must show your recent listening publicly.

The first import loads your complete history, with 200 scrobbles per request and a few requests per second. The import can be interrupted at any time and continues later. Each subsequent launch loads new scrobbles and examines the last two weeks again. As a result, scrobbles that arrive late, for example from an iPod, as well as corrected titles and deleted listens are taken into account.

## ListenBrainz

Only your user name is required. The synchronization follows the same principle as for Last.fm.

## Spotify

Request your **Extended streaming history** in the [privacy settings of Spotify](https://www.spotify.com/account/privacy/), and select the `.zip` file that Spotify sends after a few days. The "Account data" download is available sooner and is also supported, although this file covers only the last year. To update the source, add a newer download.

A listen is counted after 30 seconds, in accordance with the rule of Spotify. Podcasts and audiobooks are excluded.

## Other apps

The category **Others** supports every app that stores songs and plays in a file. TunesBack examines the usual locations of Strawberry, Clementine, Rhythmbox, Kodi, MusicBee, MediaMonkey, Navidrome and Jellyfin. For any other location, select the file yourself.

Apps that TunesBack does not know by name can also be read. Select a database or an exported `.xml`, `.json` or `.csv` file, and TunesBack determines which columns contain titles, artists and plays. Several songs are then shown for verification before anything is added. If a server has several users, TunesBack asks which user you are.

Navidrome and MediaMonkey record each listen and therefore also show when you listened. The remaining apps are treated like iTunes, with a new reading whenever the file changes. TunesBack works with a copy, and the original file of the app remains untouched.

## The Services page

The **Services** page lists every connected app with its current status. For libraries and players, the page shows the content and the time of the last reading. For accounts, the page shows the synchronization status, the extent of the imported history and the most recent synchronizations. The button **Connect more…** adds another source.
