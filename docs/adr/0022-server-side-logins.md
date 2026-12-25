# 0022. Logins kept on the server, and a demo without sign-up

- Status: accepted
- Date: 2026-12-25

Changes ADR 0004 (the cookie held the user id) and ADR 0020 (proxy addresses, demo accounts).

## Context

The login cookie held the user id and was valid for 14 days. Logging out only cleared it in that browser: a copy kept working, and nothing could end it. There was no way to change a password. The public demo also let anyone create a real account on a throwaway server.

## Decision

- **One row per login** (`login_sessions`). The cookie carries a random token; the database keeps its SHA-256 and the last visit. Logging out deletes the row, so copies of the cookie stop working. A login ends 14 days after the last visit.
- **Password change** on the account page. It asks for the current password, is limited to 8 tries in 15 minutes, and logs out all other devices. Logging out the others is also possible on its own.
- **No sign-up and no real CGM account in demo mode**, so the public demo cannot hold real health data.
- **`X-Forwarded-For` is read from the end.** Each proxy appends the address it saw, so the first entry is whatever the caller sent. `GBA_PROXY_HOPS` says how many proxies there are.
- **Docker listens on this computer only** unless `GBA_BIND` says otherwise, and Compose refuses to start without a `GBA_SECRET_KEY`. Before, it used a key that is public on GitHub on a port open to the network.
- **Integrity checksums** for HTMX and Plotly. The Tailwind CDN sends no CORS header, so a browser cannot check it.

## Consequences

- Everyone has to log in once after the update.
- One more small query per page.
- There is still no password reset by e-mail: the app sends no e-mail.
- Tailwind stays the one unchecked script until its CSS is built into the project. That would also allow a full script policy.

## Alternatives considered

- **A version number on the user, raised on logout:** no table, but logging out one device would log out all.
- **Shorter cookies:** a copy would still work until it expires.
