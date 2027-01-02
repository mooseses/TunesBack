# Installation

All versions are available on the [Releases](https://github.com/mooseses/TunesBack/releases) page. Beta versions and release candidates carry the label "Pre-release".

| System | File | Installation |
|---|---|---|
| Windows 10 and 11 | `TunesBack-Windows-…-x64.exe` | Open the installer. The file `…-portable.zip` runs without installation |
| macOS, Apple silicon (M1 and later) | `TunesBack-macOS-…-arm64.dmg` | Open the image and move TunesBack to the Applications folder |
| macOS, Intel processor | `TunesBack-macOS-…-x86_64.dmg` | Open the image and move TunesBack to the Applications folder |
| Debian, Ubuntu, Linux Mint, Pop!_OS | `TunesBack-Linux-…-x86_64.deb` | `sudo apt install ./TunesBack-Linux-…-x86_64.deb` |
| Fedora and other RPM-based systems | `TunesBack-Linux-…-x86_64.rpm` | `sudo dnf install ./TunesBack-Linux-…-x86_64.rpm` |
| Arch Linux, Manjaro, EndeavourOS | `TunesBack-Linux-…-x86_64.pkg.tar.zst` | `sudo pacman -U ./TunesBack-Linux-…-x86_64.pkg.tar.zst` |
| Any Linux distribution, sandboxed | `TunesBack-Linux-…-x86_64.flatpak` | `flatpak install --user ./TunesBack-Linux-…-x86_64.flatpak` |
| Any Linux distribution | `TunesBack-Linux-…-x86_64.AppImage` | Make the file executable with `chmod +x`, then open the file. A `.tar.gz` archive is also available |

## macOS

The menu **Apple → About This Mac** shows which file is suitable. "Chip: Apple M…" refers to Apple silicon, and "Processor: Intel…" refers to an Intel processor.

The application is not yet notarized by Apple, and macOS therefore asks for a confirmation at the first launch. Open **System Settings → Privacy & Security** and select **Open Anyway**.

## Linux

Every package contains its own version of Qt and is thus independent of the web view of your system. The packages require glibc 2.35 or newer, which corresponds to Ubuntu 22.04, Debian 12, Fedora 36 and later versions. The Flatpak uses the `org.freedesktop.Platform` 26.08 runtime from Flathub.

On KDE Plasma, a Flatpak has no access to the network drives that the system connects. If your library or your songs are stored on such a drive, TunesBack signs in directly: select **Connect**, and enter your user name and password for the drive.

## Updates

TunesBack checks GitHub for new versions once a day. A manual check is available under **About TunesBack → Check for Updates**. Beta versions and release candidates are offered to users who already run such a version, and to users who activate **Settings → Get beta versions**. The AppImage additionally contains the information that [AppImageUpdate](https://github.com/AppImageCommunity/AppImageUpdate) requires. This tool downloads only the parts of a new version that have changed.
