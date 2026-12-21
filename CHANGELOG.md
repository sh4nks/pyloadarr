# Changelog

What changed in pyLoadarr since it was forked from pyLoad `develop` on 2026-12-05.

## 1.3.0 - 2026-12-21

### Added

- A link that is already in a list is added as skipped and names the package
- A link that was loaded before is added as skipped, with the day and the package
- Option "Skip links that are in a list or were loaded before" to turn that off
- "Loaded links" in the download settings counts the remembered links and forgets them
- `skip_duplicates` to add such links as they are (API method `add_package`)

### Changed

- Another spelling of a link (`http`, `www.`, an older URL form) is the same link
- A skipped link shows why next to its badge; "Unskip" removes the reason
- The log names the reason of a skipped download instead of a plugin
- "Add Package" asks about links that were loaded before, and not about skipped ones
- Deleting a link that was not loaded queues the link that was skipped for it

## 1.2.0 - 2026-12-15

### Added

- `Base64Links` addon that decodes base64 encoded links, also a text that holds several links
- "Recent activity" on the dashboard (`ActivityLog` addon), each entry linked to its package
- "Speed" tile on the dashboard with the time left and the last 30 minutes (`SpeedHistory` addon)
- Attention chips on the dashboard for failed and stopped packages and for accounts that are invalid, expired or about to expire
- Live updates over server-sent events, with slower polling while nothing is in work
- Offline page that reloads once the server answers again
- Favicon badge for a waiting captcha
- Progress, speed and time left of running downloads in the package lists
- State badges on a package row and a state filter for the lists
- Sorting the lists by name, size or progress
- Stop and Resume for links, packages and the downloads of the dashboard (API method `stop_files`)
- Unskip for skipped links (API method `unskip_files`)
- Selecting a link with a click and a range with shift+click
- "Add Package" asks about links that are already in a list
- "Delete Offline" for the offline links of a list
- Keyboard shortcuts: `a` for "Add Package", `/` for the search, `Delete` for the selection
- Archive passwords of `ExtractArchive` can be edited in the settings
- Number of online, offline and unknown links of a collected package
- "Move online links only" for a package of the Link Grabber that has online links and others
- `MegaCoNz`: the online check names the files of a folder link
- Header menu and a two-row status bar at the width of a phone

### Changed

- The collector page is called "Link Grabber", the queue page "Downloads"
- "Aborted" is called "stopped" and no longer counts as failed; "Restart Failed" leaves stopped links alone
- The less used actions of a package are in a "More" menu
- The limits, "Reconnect" and "Proxy" are in a menu of the status bar
- The Link Grabber has no "Extract" and no "Move to library", and "Restart" only for a link that went wrong
- "Skip" and "Unskip" are offered only where a selected link can take them
- Collected links are left as they are when pyLoad starts
- The link of a plugin that is marked broken fails instead of being aborted
- `MediaLibrary` logs every file it moved or skipped
- The numbers of the status bar have words ("1 active", "5 queued")
- An active download on the dashboard links to its package
- Merged pyLoad `develop` up to `d09c736c2`: the captcha frame, the login detection and the account info of `DdownloadCom`, and the symlink check of an extraction looks at the entries of the archive only

### Fixed

- A restarted link keeps its name
- The online check names a link that is skipped, failed or stopped
- `MegaCoNz`: what an interrupted download left behind no longer stops a restart
- `MegaCoNz`: a second link to a file that is in work is skipped
- `MegaCoNz`: one failed request no longer ends the online check of the other links
- No "Bad file descriptor" traceback when a browser leaves an open connection
- The page polls again when the event stream is open but brings nothing
- Only an admin can edit an archive password file other than the default one
- "Stop" is not offered for a link that is being processed, where it blocked the list
- A list says that it is empty whatever state is filtered
- A failed link and a file that was not moved are counted once in the recent activity
- The offline page does not reload itself when it was opened by its own address
- The browser keeps the styles and scripts it already has instead of loading them with every page
- The status bar and the dashboard overview no longer fail for a moment while a decrypter is finishing

## 1.1.0 - 2026-12-12

### Added

- "Stop Queue" in the status bar, which also says why the queue is paused
- Download limits in the status bar, changed in a dialog
- Skipping single links of a package, and selecting links to skip, restart or delete (API method `skip_files`)
- A package without a name is named after its first file
- "Move to library" button and `MediaLibrary.move_package` service to run a move again
- `MediaLibrary` reports a library folder that is missing or not writable
- `MegaCoNz`: the online check tells the name and size of public files

### Changed

- The plugin settings are grouped by plugin type
- `MediaLibrary` leaves the files of running downloads where they are
- Deleting a link removes the chunk files of its download
- `MegaCoNz`: a chunk that came short or lost its connection is loaded again, up to three times

### Fixed

- Deleting a running download no longer blocks the web UI
- A download thread that was told to stop gets no new job
- A skipped link leaves no partial files behind
- A package finishes again after one of its skipped links was restarted
- A link or package is deleted even when its partial files cannot be removed
- The pause for a full disk is recorded instead of guessed
- Links selected in other packages stay selected after an action on selected links
- `MegaCoNz`: a stopped download that went on ended as a shorter file marked finished
- `MegaCoNzFolder`: an empty folder says "Folder has no files" instead of a decrypt error

## 1.0.0 - 2026-12-11

### Added

- `nova` web UI, rendered on the server with Jinja and htmx, in a light and a dark colour scheme
- Dashboard with the progress of the queue, the size of the collector, the free space and the active downloads
- Status bar with pause, resume and abort all, and toggles for reconnect and proxy
- "Add Package" dialog with links, password, container upload and destination
- Queue and collector pages with package and link actions, reordering by buttons or drag, actions for a selection and a search
- Captcha dialog for text, positional, interactive and invisible captchas, with desktop notifications
- Settings page for core options, plugin options, accounts and users, with API keys and a path chooser
- Account page where every user changes the own password and manages the own API keys
- Log viewer with paging and a jump to a time
- File browser for the download folder, with download and delete
- Web app manifest with icons, keyboard and screen reader support
- `MediaLibrary` addon that moves finished downloads into the series and movie folders of a media server
- A password of your own has to be set on the first sign-in with the default login
- Five failed sign-ins within five minutes block further attempts
- Docker image on `ghcr.io/sh4nks/pyloadarr` with a health check and `unrar`, and an example `docker-compose` file

### Changed

- Renamed to pyLoadarr, the command is `pyloadarr`
- Packaging on `pyproject.toml` with uv, for Python 3.12 to 3.14
- ruff replaces black and pylint
- The `modern` and `pyplex` themes, the `/json` routes and the `webui.theme` option are gone
- No releases on PyPI
- A polled part of a page is answered with 304 when nothing changed
- The API answers a client mistake with 400 and a missing permission with 403
- The OpenAPI spec is version 3.1.1
- pyLoadarr exits when HTTPS is switched on but cannot be served, instead of falling back to HTTP
- The info page has no news feed and no social links

### Fixed

- `MegaCoNzFolder`: real file names and sizes, and the order of package name and folder
- Click'N'Load: URLs are no longer decoded twice, CRLF and blank lines are handled, the password is set on every package
- A file download does not follow a link out of the download folder
