# Troubleshooting

## Missing album covers

TunesBack reads the artwork that is embedded in your music files, as well as a file named `cover.jpg`, `folder.jpg` or `front.jpg` in the same folder. Artwork that iTunes downloaded with "Get Album Art" is stored in a separate location, which TunesBack does not read.

Files on a network drive require an active connection, and TunesBack shows the necessary steps. Paths are converted between systems, including network shares on Windows with or without a drive letter, GVFS and KIO mounts on Linux, and `/Volumes` on macOS.

## Other problems

1. Activate the **Dev space** in Settings, followed by **Dev space → Detailed logging**.
2. Reproduce the problem.
3. Attach the last part of the log file to an [issue](https://github.com/mooseses/TunesBack/issues/new/choose).

The log files are stored in the following folders:

| System | Folder |
|---|---|
| macOS | `~/Library/Logs/TunesBack/` |
| Windows | `%LOCALAPPDATA%\TunesBack\Logs\` |
| Linux | `~/.cache/TunesBack/logs/` |

## Complete reset

The command **Dev space → Start over** resets all settings and returns to the setup. Optionally, the command also removes your library from TunesBack.
