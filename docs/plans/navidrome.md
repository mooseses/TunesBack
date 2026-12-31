# Plan: sign in to Navidrome

Status: on hold until someone who uses Navidrome can test it. Nothing is built yet.

**Goal:** connect a Navidrome server with its address, user name and password, and get every listen with its time,
new ones each time TunesBack opens. Today that takes the server's `navidrome.db` file, which is out of reach when
the server is another computer.

**Not in this plan:** Jellyfin, Emby and other Subsonic servers (none of them hands out a dated history); writing
anything to Navidrome; servers older than 0.64, which keep the history but don't share it. For those, the file under
**Others** stays.

## What was tried

Navidrome 0.66.0, built from source and played with, says:

| Question | Answer |
|---|---|
| Signing in | `POST /auth/login` with the password gives a session. After five tries in 20 seconds it answers 429 |
| How long that lasts | 48 hours after it was last used (the server's owner can change it). There is no lasting key for this: API keys only open the Subsonic API, which has no history |
| History | `GET /api/scrobble`: song id and second of each listen, paged, newest first if asked. Only the person's own, no administrator needed |
| Since when | Listens since the server was updated to 0.59; readable since 0.64 |
| Songs | `GET /api/song?_sort=play_count&_order=DESC`: names, album, length, genre, year and count, most played first |
| A song renamed or moved | Keeps its id; the history shows its new name |
| A file deleted | The song stays, marked missing. If the owner purges missing files, its listens go too |
| Covers | `/rest/getCoverArt`. Without a cover it sends a placeholder picture, which has no `ETag`; real covers do |
| Is it Navidrome? | `GET /rest/ping?f=json` says so, and which version, before any password is sent |

The new API that Navidrome is working on (`/api/v1`) has sign-ins that can be ended one by one. It's switched off by
default and has no history yet. Once it has, it replaces the password here.

## How it looks

**Connect more…** gets a Navidrome tile. **Others** keeps reading its file, for older servers.

```
  Connect Navidrome
  Every song you played, with the time you played it. TunesBack never changes anything there.

  Server address   [ nas:4533 or https://music.example.com ]
  User name        [                                       ]
  Password         [                                       ]
  [x] Stay signed in
      Your password is kept in this computer's password store.

  Back                                          Skip   [ Sign in ]
```

After that it's like Plex: the import with its progress, "N listens since …", and a line for plays Navidrome counted
without a time. On Services it's a card with **Sync now**, and **Sign in again** when it needs that.

## Decisions

1. **The password** goes into the system's password store (Windows Credential Manager, the macOS keychain, KWallet or
   GNOME Keyring) through the `keyring` package. It's never in TunesBack's own files. The session is, like Plex's.
   With **Stay signed in** off, or on a Linux without a password store, only the session is kept: whoever doesn't open
   TunesBack for two days signs in again.
   - *In TunesBack's own file instead:* works everywhere without a new package, but people use a password in more than
     one place, and the file ends up in backups. Rejected.
   - *Never keep it:* the least to go wrong, but most people would have to sign in nearly every time.
   - Cost: about 16 MB more in the Linux downloads (`cryptography`), one more permission for the Flatpak
     (`org.freedesktop.secrets`), and macOS probably asks to allow it again after each update, as the app isn't signed
     with a developer certificate (to be tried).
2. **The password only goes to Navidrome.** First the address has to answer as Navidrome. Without encryption, it has to
   be inside the home (`192.168.…`, `10.…`, `172.16–31.…`, this computer) or a Tailscale network (`100.64–127.…`); names
   are looked up first. Signing in doesn't follow redirects.
3. **An address without `https://`** is tried with it first, then without, if decision 2 allows that.
4. **The whole history is read at each sync**, like Plex's: it's small (about 80 bytes a listen) and renames are
   followed in all of it. Songs are read from the most played down to the first that was never played, and any in the
   history that are still missing by their id.
5. **A listen that's gone from Navidrome stays in TunesBack.** Nobody can delete a single listen there, so one that's
   gone means that its file was purged.
6. **The same account from its file:** if `navidrome.db` is already connected for this person (it has the same user id),
   recaps set to add sources up would count their listens twice. After the first sync TunesBack offers to remove the
   old one, and does nothing by itself.
7. **Times** are taken as Navidrome logs them, as when reading its file, so both agree to the second.

## Global constraints

- Only reads. The sign-in is the second request in TunesBack that isn't a GET; `tests/test_read_only.py` names it, and
  allows no third. It does move the "last login" date Navidrome shows its administrator.
- The password is never logged, in an error message, in the library, in the settings or in the diagnostics.
- `PRIVACY.md` and `about.js` say where the password is, and that deleting TunesBack's folders leaves it there while
  removing the source doesn't. The change is announced in the release notes before it ships.
- Python 3.10 and 3.12; Windows, macOS, AppImage, Flatpak, Arch, Fedora.

## Tasks

Each one starts with its failing tests, and ends with the whole suite passing and a commit.

### 1. Read a server: `tunesback/sources/navidrome.py`

- `find_server(address: str) -> Server` (`url`, `version`): decisions 2 and 3. Raises `SourceError` with what's wrong.
- `sign_in(server: Server, user: str, password: str) -> dict`: the connection to keep (`url`, `user`, `user_id`,
  `session`, `cover_key`, `cover_salt`).
- `Navidrome(connection, password: Callable[[], Optional[str]], stop, remember)` with `newer`, `older` and `undated`,
  as `Plex` has them. A session that ran out is renewed with the password; without one, `SignedOut`.
- `cover_request(connection, location)` for `navidrome://<user id>/al-<album id>`.
- `sync_history(..., keep_gone=False)` in `plays.py`; decision 5 sets it.
- `Client.get` also hands over the answer's headers: each answer renews the session.
- Tests, against a new `tests/fake_navidrome.py`: `test_every_listen_with_its_time`, `test_more_than_a_page`,
  `test_a_renamed_song`, `test_a_song_that_was_never_counted`, `test_a_purged_song_keeps_its_listens`,
  `test_plays_without_a_time_are_counted`, `test_a_session_that_ran_out_is_renewed`,
  `test_a_changed_password_asks_to_sign_in_again`, `test_too_old_a_server_says_so`.

### 2. Keep the password: `tunesback/app/passwords.py`

- `save(account: str, password: str) -> bool` (False: there's no store), `load(account) -> Optional[str]`, `forget(account)`.
  No answer from the store within a few seconds counts as no store.
- Removing the source calls `forget`.
- Packaging: the dependency, PyInstaller's hidden imports, the Flatpak permission.
- Tests: `test_without_a_store_only_the_session_is_kept`, `test_removing_the_source_forgets_the_password`,
  `test_the_password_is_nowhere_in_the_app_folder` (searches every file, and the log, after a sync and a failed one).

### 3. Connect it: `api.py`, `artwork.py`, `recap.py`

- Action `connect_navidrome(address, user, password, stay_signed_in)`, returning what `connect_plex` does, plus
  `same_as` (the source of decision 6, if there is one).
- `artwork.PRIVATE_COVER` for both `plex://` and `navidrome://`. A picture without an `ETag` isn't a cover.
- `server_name()` gives the address's host: "Navidrome (nas)".
- Tests: `test_connect_and_sync`, `test_signing_in_again_keeps_the_source` (also at a new address),
  `test_a_placeholder_is_not_a_cover`, `test_the_same_account_from_its_file`.

### 4. The screens: `onboarding.js`, `services.js`, `brands.js`, `about.js`

- The form above, the offer of decision 6, **Sign in again** with the address and user name filled in.
- `python -m tests.fake_app` gets a Navidrome, with an address and password it prints.
- Browser tests: `test_connect_navidrome`, `test_a_wrong_password`, `test_navidrome_signs_in_again`; pictures of each
  screen at the smallest window size, light and dark.

### 5. The real one, and the words

- `tests/real/test_navidrome.py` in the nightly "Real services" run: the official container is played with, then signed
  in to, synced, renamed, and compared with what its own file says.
- README, CHANGELOG, metainfo, PRIVACY.md and the Privacy page.
- Tried on Windows, macOS, the AppImage and the Flatpak: is the password still known after a restart?

## Review focus

What's most likely to go wrong for someone, and the test that covers it:

1. **A server behind a sign-in page** (Authelia, Cloudflare Access) answers with a web page: say that there's no
   Navidrome to be seen at that address, and don't send the password. `test_a_web_page_is_not_navidrome` (task 1)
2. **An address with a path**, a slash at the end or `/app/` copied from the browser. `test_addresses_people_type` (task 1)
3. **`http://` to a public address:** refused before the password leaves. `test_no_password_without_encryption` (task 1)
4. **A locked KWallet** asks for its password while TunesBack starts: the sync waits, the window doesn't freeze.
   `test_a_store_that_does_not_answer` (task 2)
5. **Navidrome also sends its listens to Last.fm:** the same as with Plex, "Choose the sources" on the Library page
   covers it. `test_navidrome_and_lastfm_are_not_added_up` (task 3)
