# Cortex OAuth — Independent Per-Surface Families

How an Empirica seat authenticates to **Cortex**, the proprietary serving layer
(`getempirica.com`). Empirica core is fully functional without Cortex; this
document covers the optional OAuth path that lights up the mesh.

> **Open-core boundary.** Cortex is proprietary and account-gated. Connecting
> requires a Cortex account, which is what the `empirica auth` verbs
> authenticate. The `auth` CLI surface states this in its help and docstrings.

---

## The model: one identity, many families (Option A)

A user has **one** Cortex identity (a single `sub`). Each *surface* that talks to
Cortex — the CLI, the `empirica serve` daemon, the Chrome extension — holds its
**own independent OAuth token family** (its own DCR client + access/refresh
token pair) under that one identity.

There is **no shared token** and **no CORS-locked bridge**. Surfaces do not read
each other's tokens.

**Why independent families, not one shared token.** Cortex rotates the refresh
token on every use and its reuse-detection **revokes the whole family** if two
processes present the same rotating credential. A single shared token therefore
forces a single-refresher bottleneck and a custody deadlock. But that constraint
is a property of *sharing one family*, not a Cortex limit — Cortex already runs
many concurrent families for one user under distinct clients. Giving each surface
its own family dissolves the deadlock: every surface refreshes only what it owns,
and no surface can revoke another's family.

The design was ratified as **"Option A"** (see the decision log). The earlier
daemon-brokered / shared-token design and the CORS-lock it required were
withdrawn as moot once independent families removed the need to share.

---

## Refresh custody: `refresh_owner`

Every stored family carries a `refresh_owner` field: `cli`, `daemon`, or
`extension`. **Exactly one process refreshes a given family** — the owner. All
other readers of that family are read-only.

`empirica auth login` assigns the owner by probing whether a serve daemon is
running:

```python
owner = "daemon" if _serve_daemon_running() else "cli"
```

- **`_serve_daemon_running()`** — best-effort GET to
  `http://127.0.0.1:{EMPIRICA_SERVE_PORT|8000}/api/v1/health`; `False` on any
  failure.
- **Daemon present** → `daemon`. The always-on `empirica serve` process is the
  sole refresher; the CLI and any other reader consume the daemon-kept token
  read-only. This is what lets the token stay warm **without a browser**: the
  daemon carries renewal even when no interactive shell is open.
- **Headless box** → `cli`. No competing refresher, so the CLI's own shell
  process refreshes its family on demand.

`cortex_bearer()` (the token accessor) refreshes **only when the caller owns the
family** (`owner == "cli"` on the CLI path); otherwise it reads the current token
without refreshing, so a non-owner can never trigger a rotation that
reuse-detection would punish.

### Dead credentials are suppressed, and the result says so

A token already known to be dead is not presented again. Cortex's 401 bodies
carry `credential_status` and `retry`; a terminal status
(`invalid_key` / `invalid_token` / `missing_credential`) is recorded by
`empirica/core/auth/credential_health.py`, and `cortex_bearer()` then skips that
token.

> **History (removed in 1.17.19, goal 739e47b2, 2026-11-26).** `cortex_bearer()`
> used to fall back to a static `cortex.api_key` / `CORTEX_API_KEY` when no OAuth
> token was usable. That fallback is gone: core no longer reads a Cortex api_key
> at all. A leftover key is ignored, `empirica doctor` warns about it and says to
> remove it, and any write of the `cortex:` block drops it.

Two things a reader debugging an unauthenticated seat needs:

- **A suppressed credential is not an absent one.** The result carries `reason`
  (`oauth token unusable (invalid_token) — re-authenticate with 'empirica auth login'`),
  distinct from the reason given when no token is configured. If you see the first,
  the seat HAS a token and it is dead; sign in again.
- **`auth login` is the escape path and needs no reset step.** Marks clear the
  moment `credentials.yaml` changes, so re-authenticating un-brickes the seat by
  writing the file.

Absent `credential_status` fields fail **open** — an older cortex, or a proxy that
ate the body, produces no verdict and nothing is marked. `expired_token` is never
marked; that path refreshes.

> The recording side is shipped and **not yet wired to a caller** — no request path
> currently reports its 401s into it, so no credential is marked in practice. It
> fails open, so behaviour is unchanged until a shared cortex request helper exists
> to route 401s through it.

---

## Several teams on one machine

A token acts as one user in one org, so a person in several teams holds several token sets. `cortex.oauth` stays where
it was and holds the **default** team's set: other tools read it directly (cortex-cli reads `cortex.oauth.access_token`),
so its path and fields do not change. Every other team's set lives at `cortex.orgs.<org_id>`, with the same fields. Each
block also records `org_id` and `org_name`, read from `/v1/users/me` at sign-in.

- **Where a sign-in goes.** `auth login` stores the new set as the default when there is none, when it is the same team,
  or when its org is unknown; beside it when the default is another team. A default from before orgs were recorded is
  asked once, with its own token, which team it is; one that cannot answer has a dead token and is replaced.
- **Which set a command uses.** With one sign-in, the old path, unchanged. With several, inside a practice (its
  `.empirica/project.yaml` `org_id`), that team's set when this machine holds one, otherwise the default. A listener
  (and each heartbeat, per practitioner) declares its practice (`mesh_endpoint.acting_for`) and is resolved through the registry, never by its working
  directory. `cortex_bearer(org_id=...)` is strict: no set for that org means no token, with the login to run.
  `logout --org` and `token --org` are strict too: a default that records no org is never taken for another one.
- **Renewal.** A refresh writes back into the block it read. The `empirica serve` daemon renews every daemon-owned set,
  each on its own.
- **Commands.** `auth login --org <org>` signs in to one team; `auth status` lists every team (`orgs`, the default
  marked); `auth logout --org <org>` and `auth token --org <org>` act on one team. `auth token` without `--org` on a
  machine holding several teams says on stderr which team's token it printed and which others exist (since 1.19.2;
  stdout stays the bare token, `--output json` carries `other_teams`, `--headers` stays silent).
- **Empirica Cortex only.** Several teams are read and stored only when the configured Cortex is https on
  `getempirica.com` or a subdomain (`CredentialsLoader.multi_team_allowed`); elsewhere `cortex.orgs` is ignored and a
  second team's sign-in replaces the default, as before (and says so when the replaced sign-in recorded another team). A sign-in to a different Cortex than the configured one never stores beside the default and clears the other teams' sign-ins, which belong to the Cortex being left. There is no override. Core is open source, so this
  is a bar rather than a lock. Since 1.17.11 each sign-in also checks a Cortex-signed seat assertion against a key pinned in core
  (`core/auth/seat_assertion.py`): one that fails, or names another org than the account acts in, refuses the sign-in before
  anything is stored; a Cortex without a signer still signs in and says it is unverified.

## `auth login` flow

`empirica auth login` runs an OAuth **authorization_code + PKCE** flow:

1. **DCR** — register (or reuse) a public client. The `redirect_uris` are a
   fixed loopback **port block** `127.0.0.1:43217–43224` (`LOOPBACK_PORTS`), not
   an ephemeral port, because Cortex matches `redirect_uri` by **exact string** —
   an ephemeral port would be rejected at authorize time. A free port in the
   block is bound for the callback listener.
2. **Client reuse guard (the client_id-reuse trap fix).** Login reuses the
   stored `client_id` **only when the stored family is the CLI's own**
   (`refresh_owner` in `cli`/`daemon`). Over a *foreign* or unknown-owner block
   (e.g. the extension's), it registers its **own** client instead — otherwise
   the incoming id would always equal the stored one and the one-family
   replace-guard could never fire, minting the CLI's tokens under another party's
   client (two clients presenting one rotating family → Cortex revokes it).
3. **Authorize** — the browser is opened to the authorize URL. **The URL is
   always printed to stderr first** (see *Browserless boxes* below). With
   `--invite <token or link>`, the invite rides this request as `invite=`;
   Cortex redeems it in its callback once Google has verified the email, and
   refuses the sign-in (`access_denied`) rather than signing in to another org.
   With `--org <id, slug or name>`, `org=` rides the same request and Cortex
   signs in as the person's user in that org with no picker, refusing a
   non-member. The sign-in then reports the org it joined, read from `/v1/users/me`.
   With `--remote` (the browser is on another machine, e.g. over SSH) no
   loopback port is bound: the redirect is Cortex's page `<issuer>/v1/oauth/code`,
   which shows `<code>#<state>`. The CLI prints the URL, reads the pasted line
   (or the address-bar URL), checks the state against the one it sent, and
   exchanges the code with the same redirect and its PKCE verifier, which never
   leaves the terminal. A stored client lists only the loopback block, so the first
   remote login registers its own client with both and records that it did
   (`client_code_page`); later sign-ins reuse it. Over SSH (or on Linux with no
   display, or in a tmux session attached over SSH) `--remote` is chosen by itself and
   said on stderr; `--local` keeps the local browser.
4. **Callback** — the loopback listener receives the code (validating `state`);
   the code is exchanged for the token set at the token endpoint, with a fresh
   nonce; the seat assertion that comes back is verified (see above).
5. **Persist** — `save_cortex_oauth(...)` writes the family (access + refresh
   token, `expires_at`, `token_endpoint`, `client_id`, `refresh_owner`).
6. **Verify at the consumer surface** — a real `/v1/users/me` call is made with
   the new token only. "Stored" is not "works"; a token that persists but fails
   an authenticated call must not be trusted.

### Browserless boxes (WSL2, headless, containers)

`login()` prints the authorize URL to **stderr** *before* attempting to open a
browser, then fires the opener best-effort in a daemon thread. This is
load-bearing:

- A box that cannot open a browser (WSL2 with Windows-interop off, a headless
  server, a container) would otherwise **hang silently** until timeout with
  nothing on screen — the URL was previously only in the return value, printed
  after the callback.
- **Never gate on the opener's result:** `webbrowser.open` returns `True` for a
  `BROWSER='echo %s'` shim, and `webbrowser.get()` *raises* on a genuinely
  browserless box. Printing unconditionally sidesteps both.
- stderr (not stdout) keeps `auth login --output json` parseable.

The user pastes the printed URL into any reachable browser; on WSL2 the loopback
callback returns via `localhostForwarding`. (That forwarding hop is
environment-dependent and must be verified per box, not assumed.)

---

## The daemon refresh loop

`empirica serve` runs `_oauth_refresh_loop` as a background thread (started in the
ASGI lifespan; interval from `EMPIRICA_SERVE_OAUTH_REFRESH_SEC`, default **300s**;
`<=0` disables it). Each tick:

- Skips unless the stored family's `refresh_owner == "daemon"` (a `cli`/absent
  family is the headless-fallback case its own shell refreshes).
- Skips if there is no refresh token.
- Calls `cortex_access_token(refresh=..., leeway_s=300.0)` — refreshes only when
  the token is within 5 minutes of expiry, and persists the rotated set.
- Fail-open: a refresh error logs and retries next tick; it never crashes the
  daemon.

**Effect:** the short-lived access token (≈24 h) is silently rotated ~5 minutes
before each expiry, indefinitely, with no browser — as long as the daemon stays
alive. The 24 h `expires_at` is the *access* token's life by design, not a
re-login cadence; the long-lived refresh token is what renews it.

---

## Storage & normalization

Families live in `~/.empirica/credentials.yaml` under `cortex.oauth`. The
`credentials_loader`:

- **One-family merge guard:** `save_cortex_oauth` **replaces** the oauth block
  when the incoming `client_id` differs from the stored one — the file holds one
  family (one dict), so a different client is a different family, not a merge.
- **Epoch normalization (the ms/s trap):** `expires_at` is normalized to
  **seconds** at write, at read, and in `_expires_at` (`v / 1000.0 if v > 1e11
  else v`). A value bridged in JavaScript milliseconds, read as seconds, becomes
  a year ~58,600 — permanently "valid", never refreshed, silently dead at the
  24 h mark. Defense-in-depth at every layer.
- **Concurrent-write reload:** the loader tracks the credentials file mtime and
  reloads on change, so the always-on daemon sees a concurrent `auth login`
  write without a restart.

---

## `auth status` and `logout`

`auth status` reports the seat's credential state: oauth token validity and
refresh custody, without a network call. `auth status --org-profile` (1.20.1) also reads
the org profile Cortex serves in `/v1/users/me` (`org_profile`, or null). `logout` revokes the refresh token and drops the oauth block;
`empirica auth login` signs the seat in again.

> **History (removed in 1.17.19, goal 739e47b2, 2026-11-26).** `auth status` used
> to report api_key presence and a "retirement-ready" verdict, and `logout` left
> the api_key in place as a fallback. Core no longer uses a Cortex api_key, so
> both lines are gone.

### Retiring a stored bearer from `~/.claude.json`

An MCP connector that stores `headers.Authorization` in `~/.claude.json` holds a credential that a key rotation
signs out. `headersHelper` with `empirica auth token --headers` presents the seat's own OAuth token, fresh, on every
connection, so nothing is stored:

- `empirica auth token --headers` prints `{"Authorization": "Bearer ..."}` and nothing else on stdout; on failure
  it prints nothing there and exits 1. It honours refresh custody like `auth token`.
- `empirica auth connectors` lists the connectors that store a static header (names, scopes and hosts, never a
  value) and changes nothing. `--name <connector> --apply` switches the ones you named, only if the URL is `https`
  on a host that is yours (the seat's cortex or `*.getempirica.com`) and the seat has a valid OAuth token now. It
  writes a 0600 backup first, aborts without clobbering if Claude Code writes the file meanwhile, leaves a connector
  that already has its own `headersHelper` alone, and warns if the file is group- or world-readable.
- `empirica doctor` lists connectors that still store a literal bearer ("No MCP connector stores a static
  Authorization header"). A value that is only `${VAR}` is not stored and is not listed.

The backup keeps the old header: delete it when you no longer need it, because it is the one place that header
still lives.

---

## Failure modes worth knowing

| Symptom | Cause |
|---|---|
| Token "valid" but never refreshes, dies at 24 h | ms-vs-seconds `expires_at` (fixed by normalization) |
| Whole family suddenly revoked | two processes refreshed one shared family (Cortex reuse-detection) — the reason for independent families |
| `auth login` hangs with nothing on screen | browserless box, URL not surfaced (fixed by the stderr print) |
| CLI mints tokens under the extension's client | client_id-reuse trap (fixed by the owner-scoped reuse guard) |
| Daemon serves a stale token after a concurrent login | loader not reloading on mtime change (fixed by the mtime reload) |

---

## Code map

- `empirica/core/auth/cortex_oauth.py` — `login()`, DCR, PKCE, loopback,
  `cortex_bearer()`, `_serve_daemon_running()`, `_expires_at()`.
- `empirica/config/credentials_loader.py` — `save_cortex_oauth`, the one-family
  merge guard, `_as_epoch_seconds`, mtime reload.
- `empirica/api/serve_app.py` — `_oauth_refresh_loop`, the daemon refresh tick.
- `empirica/cli/command_handlers/auth_commands.py` — `login`/`status`/`logout`
  handlers and the rung-4 `/v1/users/me` verification.
