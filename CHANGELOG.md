# Changelog

## 0.17.1 — beta (2026-12-09)

- **Text fits again.** The selected tab or button is drawn in bold, and bold text is wider, so with some desktop
  fonts the end was cut off ("Downloads 1", "Settin"). Those buttons now keep room for the bold text. The Settings
  section list widens for long names, long setting labels wrap, and "From your top 40 artists" in Discover fits.
- **"Likely unofficial" stands out**: an amber "Unofficial?" mark on the cover (a bootleg MusicBrainz knows about
  gets a red "Bootleg" mark), and the word is bold in the list. The tooltip says why, and that it's a guess.
- **It's right more often.** It's only a guess, used when MusicBrainz doesn't know the artist. Two changes:
  - A record released under another artist's name is no longer called unofficial. It's usually a record they
    feature on, a cover or a remix, so it now says "By <that artist>". It is still left out of the artist's own
    studio albums.
  - "Radio" or "FM" in a title no longer counts on its own ("Radio Ga Ga"). It counts only as "radio session",
    "radio broadcast", "live on … FM" and the like.
- **MusicBrainz finds artists who changed their name** by the old name too, so their releases can be checked
  instead of guessed. Artists already looked up are looked up again once.
- Library doctor no longer reports another artist's record as an unofficial release.

## 0.17.0 — beta (2026-12-09)

The last part of the new look.

- **Settings has its sections down the left**: Safe mode, Qobuz account, Downloads and tags, Library and Navidrome,
  Automation, App and tray, and About. Every setting is kept. Revert and Save are on only when something changed,
  and the bar under the page says which sections have unsaved changes. A wrong file-name format is shown in red on
  its own tab instead of in a pop-up. The "Don't save …" options now read the positive way ("Save cover.jpg"); the
  same values are saved. About shows both versions and where things are kept, with buttons to open those folders.
- **Album details** in Search: a cover beside the title, the facts (in your library or not, type, release date,
  label, genre, length, quality), Download this album, Open on Qobuz, Copy link and a Hide menu, then the track
  list (the first 10 tracks, with "Show all"). In Safe mode the tracks still load only when you press Load details.
- **Artist results**: each artist with a picture, the number of releases and, for artists you have, "2 of 6 studio
  albums in your library" with a small bar (from your last Missing albums check, so Qobuz isn't asked).
- **Covers show what the queue is doing**: "Waiting", "Downloading 36%" with a thin bar under the cover, or
  "Downloaded".

## 0.16.1 — beta (2026-12-09)

- **Every cover shows its quality** in a small badge on the picture: "16/44.1" for CD quality, "24/96" (in gold) for
  Hi-Res. Before, only Hi-Res albums said so, and a long second line could cut it off. The full quality is also in
  the cover's tooltip.

## 0.16.0 — beta (2026-12-09)

Finding more artists is easier.

- **Discover is always there**, in Safe mode too. Finding artists never asks Qobuz; only the buttons on an artist
  do, at Safe mode's pace.
- **Related artists also come from Deezer** (its public list of related artists: no account, no key). Discover no
  longer comes back empty when your Navidrome server has no Last.fm key. Choose the source in Settings →
  Navidrome: Navidrome and Deezer (the default), Navidrome only, or Deezer only. Deezer is sent only the artist names
  you look up; its answers are kept for two weeks.
- **Artists like…**: type any artist, in your library or not, and see who is like them that you don't have yet.
  **More like this** on any row hops on to the next artist; **← My suggestions** brings back your own list.
- **Similar artists** on an artist's page in Search opens Discover with artists like them.
- Without a Navidrome connection, Discover starts from the artist folders of your library folder.
- **The page follows the design**: artist pictures, how many fans each has on Deezer, who in your library points to
  them and a score. More like this, Search on Qobuz and Download latest album sit on the selected row; Hide is on
  the right-click menu, and Refresh sits on the right of the strip with the number of suggestions beside Discover.

## 0.15.0 — beta (2026-12-08)

The fourth part of the new look: the Library pages follow the design.

- **Each page's buttons sit on the right of the strip**, beside Ready to send, Missing albums, Problems and History,
  and each page name shows how many things are waiting there ("Missing albums 13").
- **Ready to send** shows each album with its cover, the artist under the title, where it goes ("B / Burial") and
  a short note ("New artist", "Incomplete download"). When the library already has the album, **Replace, Keep
  both and Don't send** are buttons on its row, with your copy's quality and the new one's. The amber button says
  how many albums will be sent, and the size beside it. "Change artist…" sits on the selected row (or double-click).
  Under the list: remove from the download folder after the copy is checked, and the bin of replaced copies.
- **The send preview is a plain list**: one entry per album, what is copied where, what goes to the bin. Library
  paths are shortened.
- **The library folder moved to Settings → Navidrome**, beside the other library settings.
- **History is a page** (it was a window): grouped by day, what happened, album, artist and status, with **Undo** and
  **Steps…** on the selected row.
- **Problems**: the problem without its rule number, the album with its cover, what was found with the fix under
  it. **Hide** (it was "Mark as exception") and **Open folder** on the selected row; Show hidden brings them back.
  Check on Qobuz, Save library report, **Fix N ticked** and Check again on the right. The rules show as one short
  line (R1 ✔ R2 ✔ R3 1 …).
- **Missing albums is one list**: each artist with whose list counts ("Wikipedia", "Qobuz's list", "edited by you"),
  "2 of 5" with a small bar, and what is downloading or waiting. Open an artist to see the missing albums with their
  year and quality, or "No Qobuz link yet". Tick an artist to tick all of theirs. Compare lists… and Open artist on
  the selected row, a filter for artist names, and "2 ticked, 1 Qobuz request" before you download.
- The MusicBrainz tick box moved from above the results to Settings → Studio albums.
- None of this adds Qobuz requests. 140 automatic tests.

## 0.14.0 — beta (2026-12-08)

The third part of the new look: the Search page now follows the design.

- **Artists, Albums, Tracks and Playlists are tabs** under the search field, with Show 50 and Favourites on the
  right. Picking a tab searches again for what is typed. Artists comes first, since that is how you search.
- **An artist's page has a proper heading**: the name large, "N of M studio albums in your library" under it, and
  Download discography and the amber **Download N albums** button beside it. Back and where you came from sit above.
- **The release types are buttons with counts** ("Studio albums 6", "Compilations 2"), instead of a row of tick
  boxes. Types with nothing in them don't show.
- **Wikipedia | Qobuz** for the studio-album list is a pair of buttons beside them, with **Compare lists…**.
  **Oldest | Newest** sits next to them while covers are shown.
- **The View menu** holds Covers or List and the filters you rarely change: Prefer explicit versions, Official
  releases only, Show releases I've hidden.
- **The details panel only opens when you pick something**, so the covers get the whole width. It can be closed
  with ✕, and holds Open on Qobuz and Copy links.
- **The page says what to do** before the first search, when nothing is found, and when the filters hide
  everything.
- The MusicBrainz note is one short line, and only when something is worth saying.
- Margins all round, a line under the results with how many are shown and a hint for what you are looking at.
- None of this adds Qobuz requests. 130 automatic tests.

## 0.13.0 — beta (2026-12-08)

The second part of the new look: the Downloads page.

- **The queue is a list in groups**: Failed, Downloading, Waiting, Stopped and Finished, each with its count.
  A download shows the album with the artist under it, the quality it asked for, and on the right how far it is
  ("36% · 04. Inertia Creeps"), that it failed, or how long it took.
- **What you can do with a download sits above the list** and only shows when it applies to the row you picked:
  Retry, Move up, Move down, Remove, plus Clear finished, Stop and Stop all. Right-click has the same.
  **Remove** now also works on finished and failed downloads, and **Pause after this download** is a tick box.
  Beside it the app says where the queue stands: "2 of 5, about 6 min left" or "Paused, 3 waiting".
- **Add links is a panel on the right** of the list: the box for links, Download, Paste, From a file…, then
  Quality and Save to. The other options are behind **More…**; while they are folded away a line says which of
  them are on ("Also on: no lyrics, 1 track at once (Safe mode)"), so nothing is switched on out of sight.
- **Questions from the downloader are answered under the log**, with **No** and **Yes** buttons and a field for
  any other answer, instead of in a window that blocked the app. The app still takes you to Downloads when a
  question comes, and tells you through the tray when the window isn't in front.
- **The log can be hidden** (Hide log, remembered). It opens by itself when the downloader asks something.
- **Beside Search, a short version of the queue** appears while anything is listed: what is downloading with
  its progress, what waits, what has ended, with Pause and Open. It only shows when the window is wide enough
  to leave the results whole.
- Starting Playlist sync or one of the Tools takes you to the Downloads list, where it runs.
- When Qobuz requests are paused or the account is blocked, a notice across the top of every page says so and
  holds the "I've been unblocked" button (it was a small label in the status bar).
- The positions of the dividers (list and log, list and Add links) are remembered.
- None of this adds Qobuz requests. 124 automatic tests.

## 0.12.0 — beta (2026-12-08)

The first part of the new look. Nothing about what the app does has changed; what you see and where things
are has.

- **A bar at the top instead of eight tabs.** The search field is always there, with **Find**, **Downloads**,
  **Library** and the Settings button beside it. Each place has its pages on a strip underneath:
  - Find: Search, and Discover when Safe mode is off.
  - Downloads: Downloads (links, options, the queue and the log) and Playlist sync.
  - Library: Ready to send, Missing albums (was Complete my artists) and Problems (was Library doctor).
  - Settings: Settings and Tools (was Library tools).
- **A Qobuz link typed or pasted into the search field is queued as a download** instead of searched for.
- **Album covers.** Album results and artist pages show covers in a grid, grouped by type (Studio albums,
  Live albums, Compilations, EPs…), oldest or newest first. Albums that aren't in your library are greyed and
  carry a tick box: tick the ones you want and press **Download N albums**. A click shows the album's details,
  Ctrl- and Shift-click pick several, a double-click downloads, and right-click has the same menu as before.
  **List** (beside the order) brings back the table with every column; the choice is remembered. The covers are
  the same number of image downloads as the small pictures in the list were, just a larger size.
- An artist's page shows the name large, with "N of M studio albums in your library" under it.
- **Light and dark theme** in the app's own colours, following your desktop, or fixed in Settings → App → Theme.
  One amber button per screen marks the main action.
- **Downloads are visible from anywhere**: the count sits beside "Downloads" in the bar and the status bar says
  what is downloading. The queue and the log are on the Downloads page. If qobuz-dl asks a question, the app
  takes you there.
- The status bar only speaks up about what is out of the ordinary: it says "Safe mode off" rather than
  "Safe mode".
- Keyboard: **Ctrl+1 … Ctrl+4** go to Find, Downloads, Library and Settings (was Ctrl+1 … Ctrl+8 for the tabs).
- Fixed: switching Safe mode on while looking at Discover left you on Settings instead of Search.
- None of this adds Qobuz requests. 114 automatic tests.

## 0.11.0 — beta (2026-11-26)

- **Correct a studio-album list yourself.** In Compare (Library health → Complete my artists, and Search) you can
  now **Add album…**, **Remove from list**, **Put back…**, **Use another Wikipedia page…** and **Undo my changes**
  for an artist. Your corrections are kept per artist and used everywhere the list is: the counts in Complete my
  artists, the Release column and the "N of M" count in Search, and Discover's latest album. An artist Wikipedia
  has no list for can get one made of albums you add.
- **Export missing…** (Complete my artists) saves the missing albums of the selected artists, or of every artist
  shown, as a CSV or text file.
- **Queue control**: **Retry** a failed or stopped download, move waiting jobs **↑ / ↓**, and **Pause after this
  job** (also on right-click). The order is remembered when you close the app.
- Under the hood: the Search tab's code is split into smaller files, and the in-app updater, list corrections,
  export and queue are covered by automatic tests (106 in all).
- None of this adds Qobuz requests.

## 0.10.1 — beta (2026-11-15)

- **Safe mode, on by default** (Settings → Qobuz contact), to keep Qobuz traffic to the minimum. While it's on:
  the Discover tab is hidden; *Check on Qobuz* and *Load Qobuz data* are off; Qobuz requests are spaced 3 seconds
  apart; the album details panel loads only when you press *Load details*; Qobuz link look-ups are limited to 5
  per click; downloads run one at a time with at least 2 seconds between tracks. The status bar shows "Safe mode".

## 0.10.0 — beta (2026-11-07)

Much less contact with Qobuz, after Qobuz blocked the account:
- **Qobuz is only contacted when you act.** The Library doctor scan, the Library report, Complete my artists,
  Discover and the background check make no Qobuz request.
- **Complete my artists** compares your library with **Wikipedia's** studio-album lists. A missing album's Qobuz
  link is looked up when you click Download. **Check on Qobuz…** runs the Qobuz-based checks (Hi-Res / explicit
  available, missing tracks, covers) for the artists you select, within a daily limit (0 by default = off).
- **Discover** reads similar artists from your **Navidrome** server (Last.fm) instead of Qobuz. The Qobuz
  similar-artist and featured-album calls, and the Qobuz featured lists, are gone.
- **Automation trimmed** to what is local: send finished downloads, the background library check, wrong-letter
  folder moves. New-release downloads, favourites downloads, the weekly pick and automatic covers were removed.
- **Hard stop**: if Qobuz answers "account blocked" (`USER_BLOCKED`), 403 or 429, the app stops every Qobuz
  request, shows "Qobuz paused", asks before queueing a download and remembers it across restarts until you press
  *I've been unblocked*.
- Compare no longer asks Qobuz by itself (*Load Qobuz data* does, when pressed).

## 0.9.9 — beta (2026-10-28)

- The **Studio albums: Qobuz | Wikipedia** box and **Compare…** also appear on ordinary album searches. They are
  about the artist with the most results in the list; at most 5 artists per list are looked up on Wikipedia.

## 0.9.8 — beta (2026-10-28)

- **Studio albums from Qobuz or Wikipedia**, per artist or for everyone (Settings → Studio albums), with a
  side-by-side Compare view. Used by Complete my artists, Search artist pages and Discover. Wikipedia language:
  English, Portuguese, Spanish, French or German.

## 0.9.7 — beta (2026-10-28)

- New **Discover** tab: artists you don't have, similar to the ones you own, with Dismiss. (It first used Qobuz's
  similar-artist data; 0.10.0 moved it to Navidrome.)

## 0.9.6 — beta (2026-10-21)

- **Faster**: a finished download re-reads only the download history, not the whole library; the Library tab scans
  the download folder in the background and skips it when nothing changed; album details and covers are kept on
  disk.
- **Keyboard shortcuts** (list in Library tools), and **paste or drop links** anywhere to queue them.
- **Send to library by itself** (opt-in): albums new to the library go without the preview, with the same
  checksums and History.
- **Background check** (opt-in) every 6, 12 or 24 hours.
- Status colours follow a light or dark theme; the queue shows an overall bar with a time estimate and how long
  each job took; album details show whether you own the album and each track's quality.

## 0.9.5 — beta (2026-10-18)

The library rules (see RULES.md):
- The Library doctor now checks five written rules — **R1 one copy, R2 best quality, R3 explicit, R4 location,
  R5 one album in Navidrome** — and shows a line with how many albums break each one.
- New checks: **R1 duplicates** (fix keeps the best copy, moves the others to the bin) and **R4 wrong letter**
  (fix moves the artist folder to the right letter; refuses if one is already there). Both can be undone.
- "Ignore" is now **Mark as exception**; choosing *Keep both* when sending records an R1 exception.
- Better matching with Qobuz: joined artists ("Neil Young • Crazy Horse") are looked up one by one, qualifiers
  like "(Radio Edit)" are tried without, and releases by a different artist with the same title are rejected.
  On a real 4,856-album library this raised albums matched on Qobuz from 80% to 93%.
- Editions (deluxe, remaster…) count as one album; language versions, live recordings and volumes don't.
- R5 no longer reports unrelated artists who share a song title (cover versions): 28 → 9, all genuine.
- Sending shows each stage: **Copying** a file, then **Checking** it as it's read back from the share.

## 0.9.4 — beta (2026-10-18)

Safe writes to the library:
- **Library guard**: the first time, you confirm the library folder and the app places a hidden marker there.
  Without the marker (e.g. the share isn't mounted) the app refuses to write.
- **Preview** of every step before sending albums or fixing problems.
- **Checksums**: every file copied to the library is read back from the share and compared (SHA-256).
  A mismatch stops that album and leaves no bad file behind.
- **History with Undo** (Library tab → History): every change is recorded. Undo restores replaced copies,
  overwritten files, tags and downloads; files you edited since are left alone and reported.
- Nothing is deleted outright any more: replaced files go to the hidden bin, sent downloads to the desktop
  Trash, and tracks removed by Playlist sync to the bin/Trash. Emptying the bin is the one permanent step.

## 0.9.3 — beta (2026-10-18)

- New: **Library report** (Library health tab, or `qobuz-dl-gui --report`). Measures the library against the
  rules using Navidrome as the source of truth — % of albums recognised as owned, duplicates, CD-or-lower with
  Hi-Res available, clean copies with an explicit version, folders out of place, split albums — and writes CSV
  lists plus a random spot-check sample. Read-only: nothing in the library is changed.

## 0.9.2 — beta (2026-10-15)

- Fixed: albums whose names carry a tag suffix such as `[2023, WEB]` weren't recognised as already in the library (✔ marks, warnings, Library doctor, Complete my artists)

## 0.9.1 — beta (2026-10-15)

- Fixed: the app didn't start (the update-check code was attached to the wrong tab)

## 0.9.0 — beta (2026-10-15)

First public build, for testing before 1.0.

- Search with release type, official-release check (MusicBrainz), edition, explicit, quality and "already have it" columns; filters and hidden releases/labels
- Downloads with per-download options, queue remembered between launches, tray icon and notifications
- Library tab: send albums to `Letter/Artist/Album`, replace lower-quality copies (hidden bin), verified copies
- Library health: Library doctor and Complete my artists
- Navidrome connection (library data, rescan after sending)
- Update checks for qobuz-dl and this app
