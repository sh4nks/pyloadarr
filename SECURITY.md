# Security Policy

pyLoadarr is a fork of [pyLoad](https://github.com/pyload/pyload). Where a report goes
depends on which code is affected.

## Supported Versions

Only the newest state of the `develop` branch receives security fixes.

## Reporting a Vulnerability

Please do not open a public issue for a vulnerability.

-   **Web interface, packaging and Docker image** (everything this fork changed): use
    **Report a vulnerability** on the **Security** tab of this repository. The report stays
    private until a fix is published.
-   **Plugins and core** (`src/pyload/plugins`, `src/pyload/core`): these come from pyLoad,
    so the vulnerability most likely exists there too. Report it to the pyLoad team as their
    [security policy](https://github.com/pyload/pyload/blob/main/SECURITY.md) describes,
    and mention it here as well if pyLoadarr needs the fix before the next merge.

If you are not sure which of the two applies, report it here.

## User Permissions & Scope

pyLoadarr keeps pyLoad's role and permission-based access control system.

Please note the following regarding user permissions:
- **`SETTINGS` Permission**: The explicit purpose and design of the `SETTINGS` permission is to grant users full ability to modify core and plugin configurations (such as download directories, external scripts, proxies, network options, etc.). Therefore, any report or issue demonstrating that a user with the `SETTINGS` permission can modify settings, or execute functionality governed by those settings, is **by design and is not considered a security vulnerability**.
- Normal or untrusted users must **never** be granted the `SETTINGS` permission. It should strictly be reserved for trusted administrators.
