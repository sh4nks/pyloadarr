# Security Policy

pyLoadarr is a fork of [pyLoad](https://github.com/pyload/pyload). Where a report goes
depends on which code is affected.

## Supported Versions

Only the newest state of the `pyloadarr` branch receives security fixes.

## Reporting a Vulnerability

-   **Web interface, packaging and Docker image** (everything this fork changed): open an
    [issue](https://github.com/sh4nks/pyloadarr/issues) in this repository. The fork has no
    private channel for reports, so an issue is public from the start.
-   **Plugins and core** (`src/pyload/plugins`, `src/pyload/core`): these come from pyLoad,
    so the vulnerability most likely exists there too. Do not open a public issue for it.
    Report it to the pyLoad team as their
    [security policy](https://github.com/pyload/pyload/blob/main/SECURITY.md) describes,
    and mention here that pyLoadarr needs the fix once it is published.

If you are not sure which of the two applies, report it to pyLoad.

## User Permissions & Scope

pyLoadarr keeps pyLoad's role and permission-based access control system.

Please note the following regarding user permissions:
- **`SETTINGS` Permission**: The explicit purpose and design of the `SETTINGS` permission is to grant users full ability to modify core and plugin configurations (such as download directories, external scripts, proxies, network options, etc.). Therefore, any report or issue demonstrating that a user with the `SETTINGS` permission can modify settings, or execute functionality governed by those settings, is **by design and is not considered a security vulnerability**.
- Normal or untrusted users must **never** be granted the `SETTINGS` permission. It should strictly be reserved for trusted administrators.
