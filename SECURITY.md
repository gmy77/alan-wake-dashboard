# Security policy

## Supported version

Only the latest tagged release receives fixes.

## Local security model

- The HTTP server binds only to `127.0.0.1` and rejects non-local `Host` headers.
- Every `POST` endpoint requires the custom `X-AW: 1` header, so a random web
  page cannot submit changes to the local server.
- All writes go through a backup first and preserve unknown bytes of `config`.
- The game must be closed before `config`, `resolution.xml` or `keybinds.xml`
  are written.
- The server does not download anything, send telemetry or expose files outside
  the configured save/game folders.

Do not expose the dashboard port through a proxy, tunnel or firewall rule.

## Reporting a vulnerability

Open a GitHub Security Advisory for the repository. Do not publish a working
exploit in a public issue.
