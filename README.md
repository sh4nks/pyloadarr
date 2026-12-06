# pyLoadarr

A fork of [pyLoad](https://github.com/pyload/pyload), the free and open-source download
manager written in pure Python, with a new web UI and a cleaned-up project setup.

## Overview

pyLoadarr is a lightweight, pure-Python download manager with a modern web UI and pyLoad's
plugin ecosystem. It automates downloads from one-click hosters, cloud drives, and many
other sources; supports premium accounts, captcha-solving services, and link decryption;
and can run headless on servers, NAS devices, or desktops.

- Cross-platform: works on Linux, macOS, and Windows (Python 3.12+)
- Web interface: manage downloads from your browser
- Plugin-driven: hundreds of hosters, decrypters, and addons (notifications, schedulers,
  extractors, etc.), kept in sync with upstream pyLoad

The plan for this fork and how it stays close to upstream are described in
[ROADMAP](ROADMAP.md).

> **Note**:
> pyLoadarr is not published on PyPI. `pip install pyload-ng` installs upstream pyLoad,
> not this project.

## Quick Start

pyLoadarr is installed from a checkout of this repository with
[uv](https://docs.astral.sh/uv/):

    uv sync --all-extras

To start it, use the command:

    uv run pyload

The Python package and the command keep upstream's name, `pyload`.

## Usage

    usage: pyload [-h] [-d] [-r] [--storagedir STORAGEDIR] [--userdir USERDIR]
                  [--tempdir TEMPDIR] [--dry-run] [--daemon] [--version]

    The free and open-source Download Manager written in pure Python

    optional arguments:
      -h, --help                    show this help message and exit
      -d, --debug                   enable debug mode
      -r, --reset                   reset default username/password
      --storagedir STORAGEDIR       use this location to save downloads
      --userdir USERDIR             use this location to store user data files
      --tempdir TEMPDIR             use this location to store temporary files
      --dry-run                     test start-up and exit
      --daemon                      run as daemon
      --version                     show program's version number and exit

Starting pyLoadarr creates the following directories (if they don't exist already):

-   `~/Downloads/pyLoad`: where downloads will be saved.
-   `~/.pyload`: where user data and configuration files are stored.
-   `<TMPDIR>/pyLoad`: where temporary files are stored. `<TMPDIR>` is [platform-specific](https://docs.python.org/3/library/tempfile.html#tempfile.gettempdir).

> **Note**:
> On Windows, user data and configuration files are stored in the directory `~\AppData\Roaming\pyLoad`.

### Web Interface

Open your web browser and visit the url http://localhost:8000 to have access to
the web interface.

-   Default username: `pyload`.
-   Default password: `pyload`.

**It's highly recommended to change the default access credentials on first start**.

### Extra Dependencies

Extra dependencies are non-essential packages that enable additional features.

-   `plugins`: includes packages used by several plugins.
-   `all`: alias for `plugins`.

`uv sync --all-extras` installs them. To install without them, leave the option out:

    uv sync

## Docker

Build the image from a checkout of this repository:

    docker build -t pyloadarr .

### Create Container

    docker create --name=pyloadarr -p 8000:8000 -p 9666:9666 -v <USERDIR>:/config -v <STORAGEDIR>:/downloads --restart unless-stopped pyloadarr

> **Note**:
>
> Replace `<STORAGEDIR>` with the location on the host machine where you want that downloads will be saved.
>
> Replace `<USERDIR>` with where you want that user data files (configurations) are stored.
>
> The container runs as user id 1000, so both locations have to be writable for that user.

### Start Container

    docker start pyloadarr

### Stop Container

    docker stop pyloadarr

### Show Logs

    docker logs -f pyloadarr

### Docker Compose

    services:
      pyloadarr:
        image: pyloadarr
        build: <REPODIR>
        container_name: pyloadarr
        volumes:
          - <USERDIR>:/config
          - <STORAGEDIR>:/downloads
        ports:
          - 8000:8000 # Webinterface
          - 9666:9666 # Click 'N' Load
        restart: unless-stopped

> **Note**:
>
> Replace `<REPODIR>` with the location on the host machine where you have checked out this repository.

## Development

### Set up your development environment

* Clone the repository
* Install [uv](https://docs.astral.sh/uv/)
* Create the virtual environment and install pyLoadarr with all dependencies
```
uv sync --all-extras
```
* Run it in debug mode
```
uv run pyload -d
```
* To run the tests locally
```
uv run pytest
```

### Build Translations

Use the script `bin/build_locale.sh` to build the locale files (translations):

    uv run bin/build_locale.sh

Run it before building the package with `uv build`.

### API specification

pyLoadarr keeps pyLoad's REST API and its OpenAPI specification, visible via Swagger UI under the endpoint

    <pyload base url>/api/

The specification file itself is available under

    <pyload base url>/api/openapi.json

For reference, there is a local copy of the API specification in `openapi-generator/openapi.json`.
Based on this file, it is possible to generate client code with the [official OpenAPI code generator](https://github.com/OpenAPITools/openapi-generator).
For example, this command will generate a client for Android, using the dockerized generator:
```
docker run --rm -v "${PWD}:/local" openapitools/openapi-generator-cli generate \
  -i /local/openapi-generator/openapi.json \
  -g java \
  -o /local/openapi-generator/out \
  --additional-properties library=retrofit2,serializationLibrary=gson,openApiNullable=false,hideGenerationTimestamp=true,invokerPackage=org.pyload.android.openapi,apiPackage=org.pyload.android.openapi.api,modelPackage=org.pyload.android.openapi.models
```

The API specification is parsed from the REST API implementation.
The local `openapi.json` copy should not be edited manually.
Instead, if changes have been made to the API, re-generate the specification file by running

    uv run pyload --generate-api-spec

which will update the `openapi.json` file in place.

## Security

Normal users should **never** be granted the `SETTINGS` permission. The `SETTINGS` permission provides full control over all core and plugin configurations (including download locations, external scripts, proxies, and network settings) and must be reserved strictly for trusted administrators.

[SECURITY](SECURITY.md) is upstream pyLoad's security policy; its contact address belongs
to the pyLoad team.

## Licensing

You are allowed to use this software under the terms of the **GNU Affero
General Public License** as published by the Free Software Foundation;
either **version 3** of the License, or (at your option) any later version.

Please refer to [LICENSE](LICENSE.md) to read the project license.

## Credits

pyLoadarr is built on pyLoad. Please refer to [AUTHORS](AUTHORS.md) to know a bit more
about the people behind pyLoad.

<br />

---

###### © 2008-2026 pyLoad team
