# Building pyLoadarr

pyLoadarr is not published on PyPI. It runs from a checkout of this repository, described
here, or as a [Docker image](README.md#docker).

## Requirements

-   Python 3.12 or newer
-   [uv](https://docs.astral.sh/uv/)
-   Google Chrome, only for the tests of the web interface's scripts

## Install and Run

    uv sync --all-extras
    uv run pyloadarr

`--all-extras` installs the extra `plugins` (alias `all`): packages that several plugins
use. Leave the option out to install without them.

The Python package keeps upstream's name, `pyload`; the command is `pyloadarr`.
`uv run pyloadarr --help` lists its options, `-d` turns on debug mode.

Starting pyLoadarr creates these directories if they do not exist:

-   `~/Downloads/pyLoad`: downloads (`--storagedir`)
-   `~/.pyload`: user data and configuration (`--userdir`). On Windows it is
    `~\AppData\Roaming\pyLoad`.
-   `<TMPDIR>/pyLoad`: temporary files (`--tempdir`). `<TMPDIR>` is
    [platform-specific](https://docs.python.org/3/library/tempfile.html#tempfile.gettempdir).

`make help` lists shortcuts for the commands on this page.

## Tests

    uv run pytest

The checks to run before a pull request are listed in [CONTRIBUTING](CONTRIBUTING.md).

## Translations and Package

    uv run bin/build_locale.sh
    uv build

The first command builds the locale files (translations). Run it before the second, which
builds the package.

## Docker Image

    docker build -t pyloadarr .

Build arguments:

-   `PYTHON_VERSION`: the Python version of the base image, `3.14` by default.
-   `APT_PACKAGES`: the system packages installed into the image, by default `7zip`,
    `ffmpeg`, `tesseract-ocr` and `unrar`. `unrar` comes from Debian's non-free section.

Use the image as described in the [README](README.md#docker), with `pyloadarr` in place of
`ghcr.io/sh4nks/pyloadarr:pyloadarr`. Docker Compose can build it from the checkout:

    services:
      pyloadarr:
        image: pyloadarr
        build: <REPODIR>

`<REPODIR>` is the location of the checkout on the host machine.

## Release

A release is a git tag named `v<version>`. Pushing it makes the `Docker Image` workflow
publish the image as `ghcr.io/sh4nks/pyloadarr:<version>`.

1.  Set the new version. This updates `pyproject.toml` and `uv.lock`, which have to match
    because the image is built with `uv sync --locked`.

        uv version --bump minor

    `uv version <version>` sets an exact one, for example `uv version 1.1.0`.

2.  Commit both files and push the branch.

3.  Tag that commit and push the tag, and only that tag:

        git tag -a v1.1.0 -m "release pyLoadarr v1.1.0"
        git push origin v1.1.0

    `git push --tags` would also push the tags of upstream pyLoad, which a checkout with
    the `upstream` remote holds.

The image tag comes from the git tag, not from `pyproject.toml`, so keep the two equal. The
git tag has to be a [PEP 440](https://peps.python.org/pep-0440/) version with a leading
`v`. A final version such as `v1.1.0` also moves the image tag `latest`; a pre-release such
as `v1.2.0b1` does not.

Without a tag, every push to `pyloadarr`, `develop` or `main` publishes the image under the
name of that branch.

A package on the GitHub Container Registry is private when it is first published. To let
anyone pull the image, change its visibility in the package settings on GitHub.

## API Specification

The specification is parsed from the REST API implementation. A copy is kept in
`openapi-generator/openapi.json`; do not edit it by hand. After a change to the API,
regenerate it in place with:

    uv run pyloadarr --generate-api-spec

Client code can be generated from that file with the
[official OpenAPI code generator](https://github.com/OpenAPITools/openapi-generator). For
example, this command generates a client for Android with the dockerized generator:

```
docker run --rm -v "${PWD}:/local" openapitools/openapi-generator-cli generate \
  -i /local/openapi-generator/openapi.json \
  -g java \
  -o /local/openapi-generator/out \
  --additional-properties library=retrofit2,serializationLibrary=gson,openApiNullable=false,hideGenerationTimestamp=true,invokerPackage=org.pyload.android.openapi,apiPackage=org.pyload.android.openapi.api,modelPackage=org.pyload.android.openapi.models
```
