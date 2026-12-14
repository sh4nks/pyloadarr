# pyLoadarr

A fork of [pyLoad](https://github.com/pyload/pyload), the free and open-source download
manager written in pure Python, with a new web UI and a cleaned-up project setup.
Most of the changes in this fork are LLM-assisted. Feel free to use this fork but I
will not be adding features from other users. This just exists to satisfy my own needs.
The biggest changes are:

- Modern theme based on htmx
- A MediaLibrary addon that handles moving files
- A base64 decoder addon that decodes base64 links
- various QoL improvements that I wanted.

Everything below this is AI generated.

![The pyLoadarr dashboard with three active downloads](media/screenshot.png)

-   **Web interface:** manage downloads from your browser.
-   **Plugins:** hundreds of hosters, decrypters and addons (premium accounts, captcha
    services, extractors, notifications), kept in sync with upstream pyLoad.
-   **Media library:** finished downloads can be sorted into the folders of a media server
    such as Jellyfin, see [Media Library](#media-library).
-   **Runs anywhere:** Linux, macOS and Windows with Python 3.12+, or as a Docker image on
    a server or NAS.

## Quick Start

    docker run -d --name pyloadarr -p 8000:8000 -p 9666:9666 -v <USERDIR>:/config -v <STORAGEDIR>:/downloads --restart unless-stopped ghcr.io/sh4nks/pyloadarr:pyloadarr

Open http://localhost:8000 and sign in as `pyload` with the password `pyload`. The default
login opens nothing but a page that asks for a password of your own; the web interface is
available once you have chosen one.

pyLoadarr is not published on PyPI: `pip install pyload-ng` installs upstream pyLoad, not
this project. To run it from a checkout or to build the image yourself, see
[BUILD](BUILD.md).

## Docker

The image is `ghcr.io/sh4nks/pyloadarr`. The tags `pyloadarr`, `develop` and `main` are the
newest build of that branch; a version such as `1.1.0` is a release, and `latest` is the
newest final release.

    services:
      pyloadarr:
        image: ghcr.io/sh4nks/pyloadarr:pyloadarr
        container_name: pyloadarr
        volumes:
          - <USERDIR>:/config
          - <STORAGEDIR>:/downloads
        ports:
          - 8000:8000 # Web interface
          - 9666:9666 # Click 'N' Load
        restart: unless-stopped

[docker-compose.example.yml](docker-compose.example.yml) is a file to start from, with the
optional settings below as comments.

-   **Volumes:** `/config` holds user data and configuration, `/downloads` the downloads.
-   **User:** the container runs as user id 1000; add `--user <UID>:<GID>` to change that.
    The mounted folders have to be writable for that user. It has none of the groups your
    user has on the host: if a folder is writable for a group only, add that group with
    `--group-add <GID>` (`group_add` in Compose).
-   **Health check:** the image requests `http://127.0.0.1:8000/robots.txt` inside the
    container. If you change the port, turn on HTTPS or set a path prefix, the container
    is reported as unhealthy; create it with `--no-healthcheck` in that case.
-   **Environment:** variables that start with `PYLOADARR_` override Flask settings of the
    web interface. They are meant for facts about the deployment that pyLoadarr cannot
    know itself, for example `-e PYLOADARR_SESSION_COOKIE_SECURE=true` when a reverse
    proxy terminates HTTPS.
-   **Included tools:** `7z`, `unrar`, `ffmpeg` and `tesseract`.

## Media Library

The `MediaLibrary` addon moves finished downloads into the folders of a media server such
as Jellyfin. Switch it on under Settings, Plugins, `MediaLibrary` and set:

-   **Folder for series** and **Folder for movies:** where the files go. Both may be the
    same folder. A kind whose folder is empty stays in the download folder.
-   **Name of new season folders:** `Season 01`, `S01`, or `As in the file name` (`S02`
    for `Some.Show.S02E01`, `S2` for `Some.Show.S2.E1`).
-   **Move each episode once it is downloaded:** on by default. An episode is moved when
    its own download finishes, also while other links of its package are queued or the
    queue is paused. Other files, such as a subtitle with a link of its own, go along with
    the next episode; one that finishes after the last episode stays in the download
    folder. Switched off, a package is moved once every link in it is finished.

How it sorts a package:

-   **Series:** a name with a season marker (`S02E05`, `S2.E5`, `2x05`, `Staffel 2`) goes
    to `<series>/<season>/`. An existing series folder is reused if its name matches apart
    from case, punctuation and a year, an existing season folder if it has the same number
    (`S02`, `S2`, `Season 02`). Each file is placed by its own season.
-   **Movies:** everything else goes to `<Title> (<Year>)/`, with the video and its
    subtitles renamed like the folder. Without a year the folder gets the package name.
    A movie is always moved as a whole, once every link of its package is finished.
-   **Names** are read from the package name first and the video files second. Nothing is
    looked up online.
-   **Not moved:** archives, packages without a video file, files that already exist in
    the library, the files of links that are still downloading, and what an aborted
    download left behind (`.chunk0`, `.crypted` and the like).
-   **Archives:** a package with an archive among its links is moved as a whole. With the
    `ExtractArchive` addon on, files are moved after the extraction, and not at all when
    it failed. Switch off its "Move to trash instead delete", or extracted archives pile
    up in a trash folder that nothing empties.

When a move fails, for example because pyLoadarr may not write to the library, the error
is in the log and under "Recent activity" on the dashboard, and the files stay in the
download folder. Once the cause is fixed, open the package under "Downloads" and choose
"Move to library" under "More". The addon also logs an error when it is switched on, or a
library folder is changed, and it cannot write to that folder.

The addon needs "Create folder for each package" (Settings, General), which is the default.
In Docker, mount the library as well, writable for the container's user, for example
`-v <LIBRARYDIR>:/library`, and enter `/library` in the addon settings. If the library
belongs to a group of its own, see **User** under [Docker](#docker). A move between the
two mounts is a copy followed by a delete.

## API

pyLoadarr keeps pyLoad's REST API. Swagger UI is under `/api/`, the OpenAPI specification
under `/api/openapi.json`.

## Security

Normal users should **never** be granted the `SETTINGS` permission. The `SETTINGS` permission 
provides full control over all core and plugin configurations (including download locations, 
external scripts, proxies, and network settings) and must be reserved strictly for trusted 
administrators.

Please refer to [SECURITY](SECURITY.md) to read how to report a vulnerability.

## Contribute to pyLoadarr

Please refer to [CONTRIBUTING](CONTRIBUTING.md) to read the contribution guidelines.

## Licensing

You are allowed to use this software under the terms of the **GNU Affero
General Public License** as published by the Free Software Foundation;
either **version 3** of the License, or (at your option) any later version.

Please refer to [LICENSE](LICENSE.md) to read the project license.

## Credits

pyLoadarr is built on pyLoad. Please refer to [AUTHORS](AUTHORS.md) to know a bit more
about the people behind pyLoad.

---

###### © 2008-2026 pyLoad team
