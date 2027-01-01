<div align="center">
  <img src="./tunesback/assets/icon.png" alt="" width="96" height="96">

# TunesBack

**The replay statistics for the rest of us.**

A yearly recap of the music you own and the music you stream, created entirely on your computer.

[![Latest release](https://img.shields.io/github/v/release/mooseses/TunesBack?include_prereleases&label=download)](https://github.com/mooseses/TunesBack/releases)
[![Build](https://github.com/mooseses/TunesBack/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/mooseses/TunesBack/actions/workflows/build.yml)
[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)

[**Download**](#download) · [Website](https://mooseses.github.io/TunesBack/) · [Features](#features) · [Sources](#supported-sources) · [Documentation](#documentation) · [Privacy](PRIVACY.md)

</div>

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/readme/overview-dark.webp">
    <img src="./docs/readme/overview-light.webp" alt="The Overview of TunesBack, with listening time, plays, top albums, top artists, genres and the listening age" width="100%">
  </picture>
</p>

Streaming services summarize the year of their own listeners, whereas a personal library, an iPod or a combination of several apps usually receives no such summary. TunesBack closes this gap. The application reads your iTunes or Apple Music library, foobar2000, Rockbox players, Plex, Last.fm, ListenBrainz, Spotify and many other apps, and it presents your top songs, artists, albums and genres for any period. Several sources can be combined, and a listen that appears in more than one of them is counted once.

> [!NOTE]
> Version 2.0 is currently available as a release candidate. Please [report any problem](https://github.com/mooseses/TunesBack/issues/new/choose) that you encounter before the final release.

## Features

- **Overview.** Listening time, top lists, genres, release decades and listening habits appear as tiles, which can be moved, resized, added and removed.
- **Top charts.** Songs, albums, artists, genres, release years, new finds and skipped songs are ranked by plays or by listening time.
- **Any period.** A recap covers the current year, the previous year, the last 12 months, all time or a range of your own dates.
- **Listening habits.** Sources that record every listen also show your active hours and weekdays, your longest streak and the artists you discovered.
- **Native appearance.** TunesBack follows the design of macOS, Windows 11 and Linux desktops, in light and dark mode.

### Wrapped cards

Your results can be exported as images in portrait, landscape and story formats. Each card offers several layouts and nine themes, including a theme that derives its colors from the artwork of your top album.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/readme/wrapped-dark.webp">
    <img src="./docs/readme/wrapped-light.webp" alt="Five Wrapped cards: top artists, top albums, top song, summary and top genres" width="100%">
  </picture>
</p>

### Charts and listening age

The charts contain up to 100 entries with their album covers. The listening age identifies the five release years that dominate your entire history and [translates this era into an age](docs/how-it-works.md#listening-age).

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/readme/charts-dark.webp">
    <img src="./docs/readme/charts-light.webp" alt="Top charts, with the most played songs and their covers" width="49%">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/readme/age-dark.webp">
    <img src="./docs/readme/age-light.webp" alt="The listening age, with plays by release year" width="49%">
  </picture>
</p>

## Supported sources

| Source | Connection | Recorded data |
|---|---|---|
| iTunes and Apple Music | The library file on this computer or on a network drive | Play counts |
| foobar2000 | An export of the Playback Statistics component | Play counts |
| Rockbox | The player, connected to this computer | Every listen, or play counts |
| Plex | Sign-in on the website of Plex | Every listen |
| Last.fm | User name and a free API key | Every listen |
| ListenBrainz | User name | Every listen |
| Spotify | The streaming history that Spotify provides for download | Every listen |
| Navidrome and MediaMonkey | The database of the app | Every listen |
| Strawberry, Clementine, Rhythmbox, Kodi, MusicBee and Jellyfin | The library file of the app | Play counts |
| Other apps | A database, or an exported XML, JSON or CSV file | Depends on the file |

Play counts are compared over time: TunesBack records the state of the library whenever the application opens, and the difference between two states yields the plays in between. The [guide to all sources](docs/sources.md) describes the setup of each source in detail.

## Download

All versions are available on the **[Releases](https://github.com/mooseses/TunesBack/releases)** page.

| System | File |
|---|---|
| Windows 10 and 11 | `x64.exe`, or `x64-portable.zip` without installation |
| macOS, Apple silicon | `arm64.dmg` |
| macOS, Intel | `x86_64.dmg` |
| Debian, Ubuntu, Linux Mint | `.deb` |
| Fedora and related systems | `.rpm` |
| Arch Linux, Manjaro | `.pkg.tar.zst` |
| Any Linux distribution | `.flatpak` or `.AppImage` |

On macOS, the first launch requires a confirmation under **System Settings → Privacy & Security → Open Anyway**. The [installation guide](docs/installation.md) contains the commands for Linux, the system requirements and information on updates.

## Privacy

TunesBack collects no data and requires no account. Your library and your listening history remain on your computer. The application connects to the internet only to read the accounts that you add, to load their album covers and to check for updates. Moreover, every source is accessed in read-only mode, and your accounts, players and libraries are therefore never modified. The complete [Privacy Policy](PRIVACY.md) provides further details.

## Documentation

| Guide | Content |
|---|---|
| [Installation](docs/installation.md) | Packages, system requirements and updates |
| [Sources](docs/sources.md) | The setup of each music app and service |
| [How it works](docs/how-it-works.md) | Periods, the combination of sources, new finds and the listening age |
| [Troubleshooting](docs/troubleshooting.md) | Missing album covers, log files and a complete reset |
| [Development](docs/development.md) | Project structure, tests and releases |

## Building from source

TunesBack requires Python 3.10 or newer.

```bash
git clone https://github.com/mooseses/TunesBack.git
cd TunesBack
python3 -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install .                                      # Linux: pip install ".[qt]"
tunesback
```

The [development guide](docs/development.md) explains the web views of each system, the tests and the packaging.

## Credits

TunesBack is built with [pywebview](https://pywebview.flowrl.com/), [resvg](https://github.com/linebender/resvg) through [resvg-py](https://github.com/baseplate-admin/resvg-py), [Pillow](https://pillow.readthedocs.io/), [mutagen](https://mutagen.readthedocs.io/) and [python-dateutil](https://dateutil.readthedocs.io/), and on Linux additionally with [smbprotocol](https://github.com/jborean93/smbprotocol) and [jeepney](https://gitlab.com/takluyver/jeepney).

<details>
<summary>Typefaces and logos</summary>

- The typefaces [Figtree](https://github.com/erikdkennedy/figtree), [Instrument Serif](https://github.com/Instrument/instrument-serif), [Space Mono](https://github.com/googlefonts/spacemono) and [Anton](https://github.com/googlefonts/AntonFont) are licensed under the SIL Open Font License.
- Most logos of apps and services originate from [Simple Icons](https://simpleicons.org/) (CC0). The ListenBrainz logo was created by the [MetaBrainz Foundation](https://github.com/metabrainz/design-system) (CC BY-SA 4.0).
- The logos of [Rockbox](https://github.com/Rockbox/rockbox), [MediaMonkey](https://github.com/mediamonkeyserver/mms) and [Rhythmbox](https://gitlab.gnome.org/GNOME/rhythmbox) (GPL-2.0 or later), as well as [Navidrome](https://github.com/navidrome/navidrome), [Clementine](https://github.com/clementine-player/Clementine) and [Strawberry](https://github.com/strawberrymusicplayer/strawberry) (GPL-3.0), originate from the respective projects. The logo of MusicBee belongs to [MusicBee](https://www.getmusicbee.com/).
- All trademarks belong to their owners and serve only to identify the apps and services.

</details>

## License

TunesBack is published under the [GNU General Public License v3.0](LICENSE).
