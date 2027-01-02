# TunesBack Privacy Policy

*Effective January 1, 2027*

## Your music is nobody's business but yours.

**TunesBack collects no data.** None. No account, no analytics, no ads, no tracking, no "anonymous usage statistics". There isn't even a TunesBack server for anything to be sent to.

### Everything happens on your computer

TunesBack reads your music library and listening history, works out your stats and draws your Wrapped cards right here. What it remembers (your sources, your listens and your settings) is saved in TunesBack's own folders on this computer, and nowhere else.

### We don't collect anything

Not your library, not your listening history, not how you use the app, not crash reports. Nothing reaches us, because there's nothing for it to reach.

### Online features: you're in charge

TunesBack uses the network only for features that need it:

- **Last.fm**: to read your scrobbles with the user name (and API key) you give it, and to fetch album covers.
- **ListenBrainz**: to read your listens, with album covers from the Cover Art Archive.
- **Plex**: to sign you in on plex.tv and find your server there, then to read what you played, and album covers, from the server itself. The sign-in is kept on this computer, and is only ever sent to Plex and to your server.
- **Your network drive**: to read album covers, and your library if it's there. Usually your system connects the drive, and TunesBack never sees your password. Only the Flatpak on KDE and the snap have to sign in themselves: TunesBack then keeps your user name and password on this computer, the password encrypted with a key from your system's password store, and only uses them to sign in to that drive.
- **GitHub**: to see whether there's a newer TunesBack, once a day and when you press Check for Updates. Nothing about you is sent; turn the daily check off in Settings. The versions from the Microsoft Store and the Snap Store don't ask: the stores update them.

These requests go straight from your computer to those services. Like any website, they can see things such as your IP address and what was asked for, and their own privacy policies decide what happens next. **TunesBack can't control what they collect**, so please read their policies before you connect:

- [Last.fm Privacy Policy](https://www.last.fm/legal/privacy)
- [MetaBrainz Privacy Policy](https://metabrainz.org/privacy) (ListenBrainz and the Cover Art Archive)
- [Spotify Privacy Policy](https://www.spotify.com/legal/privacy-policy/)
- [Plex Privacy Policy](https://www.plex.tv/about/privacy-legal/)
- [GitHub General Privacy Statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement) (update checks)

Spotify is different: TunesBack never connects to it, and only reads the download you choose. Spotify's policy covers what it keeps and what it put in that download.

### Sharing is your call

Wrapped cards are saved only where you save them. Once you post them, what happens next is up to you and the place you post them.

### Take it all back

Remove a source on the Services or Library page and TunesBack deletes what it imported from it, and how it signed in, including to a network drive that no other source uses. (Plex keeps its side of a sign-in until you remove TunesBack under Settings → Authorized Devices there.) To erase everything, quit TunesBack and delete its folders (the Dev space lists where they are).

### If this ever changes

Any change to this policy will be announced in the release notes before it ships. Questions? [Ask on GitHub](https://github.com/mooseses/TunesBack/issues).

*You can also read this policy in the app: on the welcome screen, and in About TunesBack.*
