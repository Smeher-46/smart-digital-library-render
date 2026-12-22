# Smart Digital Library — Backend (Phase 4)

FastAPI + SQLAlchemy + Pydantic API for the Smart Digital Library Android app.
SQLite works out of the box for local development; PostgreSQL is used when
`DATABASE_URL` points at it. All API routes live under `/api/v1` (except
`GET /health`). Interactive docs are at `/docs` once the server is running.

Phase 2 adds Alembic migrations, refresh-token rotation with reuse
detection, logout, and password reset by e-mail. Phase 3 adds book-cover
uploads with public read-only serving, printing-document uploads with an
authenticated owner/admin download, and production HTTPS preparation
(reverse-proxy examples in `deploy/`). Phase 4 adds self-service
account deletion (hard delete) for Google Play compliance. Earlier API
contracts are unchanged; Phase 3 response changes are additive only
(see "Uploads (Phase 3)").

## Run locally

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # placeholders only — edit locally, never commit secrets
alembic upgrade head        # create/upgrade the database schema
python seed.py              # sample catalogue (idempotent)
uvicorn app.main:app --reload --port 8000
```

Then open <http://localhost:8000/docs> or check <http://localhost:8000/health>.
From the Android emulator, the host machine is reachable at `http://10.0.2.2:8000`.

Seed demo accounts are created **only** when `SEED_ADMIN_EMAIL` /
`SEED_ADMIN_PASSWORD` (and/or `SEED_USER_EMAIL` / `SEED_USER_PASSWORD`) are set
in the environment — see `.env.example`. Use local-development-only passwords.
Without them, `seed.py` loads the catalogue only; register normally via the API.

## Database migrations (Alembic)

Migrations are the production path for schema changes and the source of
truth for the database structure (`schema.sql` is a reference copy of the
PostgreSQL DDL). Revisions:

| Revision | Contents |
| --- | --- |
| `0001_phase1` | All Phase 1 tables |
| `0002_auth_tokens` | `refresh_tokens` and `password_reset_tokens` (Phase 2) |
| `0003_printing_files` | Nullable printing-upload metadata columns on `printing_requests` (Phase 3) |

```bash
alembic upgrade head        # apply all migrations
alembic current             # show the database's current revision
alembic downgrade -1        # roll back one revision
alembic downgrade base      # drop everything the migrations created
alembic check               # fail if models and migrations have drifted
alembic revision --autogenerate -m "describe the change"   # new migration
```

The database URL is read from the application settings (`DATABASE_URL`
environment variable / `.env`) by `alembic/env.py`; credentials are never
stored in `alembic.ini`. For a one-off run against another database:
`alembic -x db_url=<url> upgrade head`.

**Existing development databases** created by the app's startup
`Base.metadata.create_all` have the tables but no Alembic version record,
so `alembic upgrade head` would try to recreate them and fail. Either
delete the throwaway dev database and run `alembic upgrade head`, or tell
Alembic the schema is already current:

```bash
alembic stamp head          # only if the existing tables match the models
```

Note that a Phase 1 auto-created database lacks the two Phase 2 tables, so
for those, stamp `0001_phase1` and then `alembic upgrade head` to add them
properly. Startup auto-create is kept as a development convenience only:
it creates missing tables but never alters existing ones, and it is not a
substitute for migrations in production.

### PostgreSQL

Set `DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/smart_library`
in `.env` (real credentials only in the real environment, never in version
control), create the empty database, then run `alembic upgrade head`. The
same migrations run unchanged on PostgreSQL and SQLite.

## Authentication lifecycle (Phase 2)

- **Login** returns `{access_token, refresh_token, token_type: "bearer"}`.
  The access token is a short-lived JWT used as `Authorization: Bearer …`.
  The refresh token is an opaque random string; only its SHA-256 hash is
  stored in `refresh_tokens`, grouped by a `family_id` per login session.
- **Refresh** (`POST /api/v1/auth/refresh`) rotates: the presented refresh
  token is revoked and a new access + refresh pair in the same family is
  returned. Clients must always store the newest refresh token.
- **Reuse detection:** presenting an already-revoked refresh token (for
  example a rotated one replayed by an attacker) returns 401 and revokes
  **all** of that user's refresh tokens, forcing every session to sign in
  again. Unknown or expired tokens also return 401, with the same body.
- **Logout** (`POST /api/v1/auth/logout`) revokes the presented refresh
  token. It is idempotent and always returns `200 {"detail": "Logged out"}`,
  whether or not the token existed. Access tokens are stateless and are
  simply discarded by the client; they expire on their own.
- **Password reset:** `POST /api/v1/auth/password-reset/request` always
  returns the same generic 200 response whether or not the e-mail is
  registered (no account enumeration). If the account exists, a
  single-use, hashed-at-rest token (default 60 minutes) is e-mailed; the
  token never appears in an API response. Requesting a new reset
  invalidates earlier outstanding tokens. `POST
  /api/v1/auth/password-reset/confirm` with `{token, new_password}` sets
  the password (same 8–128 character policy as registration), consumes the
  token, and revokes all refresh tokens. Invalid/expired/used tokens
  return 400.
- **Password change** (`POST /api/v1/auth/password/change`, authenticated,
  `{current_password, new_password}`) also revokes all refresh tokens.

### Token lifetimes

| Setting | Default | Notes |
| --- | --- | --- |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` (24 h) | Phase 1 default kept so existing clients that do not yet refresh keep working. **Production should set 30–60** now that refresh rotation exists; shortening it is a deliberate, documented behaviour change for clients. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Each rotation issues a token with a fresh lifetime. |
| `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` | `60` | Single-use. |

### Password-reset e-mail (mailer)

Delivery is pluggable (`app/services/mailer.py`), selected by environment:

| Configuration | Behaviour |
| --- | --- |
| `MAILER=smtp` with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS` | Production: sends via SMTP (STARTTLS when `SMTP_USE_TLS=true`). Setting `SMTP_HOST` without `MAILER` also selects SMTP. |
| `MAILER=console` or `PASSWORD_RESET_DEV_CONSOLE=true` | **Local development only:** logs the reset token/link to the server console so the flow can be completed without a mail server. Never enable in production. |
| Neither configured | No e-mail is sent; a warning is logged (without the token) and the API still answers generically. Password reset will not work for users until a mailer is configured. |

`PASSWORD_RESET_LINK_BASE` optionally turns the e-mailed token into a link
(`<base>?token=…`), e.g. a web reset page or an app deep link. Without it,
the e-mail contains the token as a code to paste into the app.

## Account deletion (Phase 4)

| Endpoint | Notes |
| --- | --- |
| `POST /api/v1/auth/delete-account` | Authenticated; body `{"current_password": "…"}`. Returns `200 {"detail": "Your account has been deleted."}` |

This is a POST rather than `DELETE /api/v1/auth/me` because DELETE
request bodies are dropped by some clients/proxies and need
workarounds in Retrofit; the contract mirrors
`POST /api/v1/auth/password/change`, including its wrong-password
behaviour. Clients should confirm with the user, ask for the current
password, call this endpoint, then discard all stored tokens and
return to the sign-in screen. There is no undo and no grace period.

Responses:

| Status | Meaning |
| --- | --- |
| `200` | Account deleted; body `{"detail": "Your account has been deleted."}` |
| `400` | `{"detail": "Current password is incorrect"}` — account completely untouched |
| `401` | Missing/invalid/expired access token |
| `409` | Deletion blocked (see rules below) — account completely untouched |
| `422` | Missing or empty `current_password` |

Rules that block deletion with 409:

- **Active borrowings:** while any book is still on loan, deletion is
  refused (`"You still have N borrowed book(s) to return. Please
  return all borrowed books before deleting your account."`), so
  library stock is never stranded with a deleted account. Return the
  books first, then delete.
- **Last admin:** the last remaining admin cannot delete their own
  account (`"You are the last admin, so your account cannot be
  deleted. Appoint another admin first."`), so the library is never
  left without an administrator. Non-last admins may self-delete
  like any other user.

On success the account is **hard-deleted in one database
transaction** — nothing is soft-deleted or anonymised-and-retained:

| Data | What happens |
| --- | --- |
| User row (e-mail, name, password hash, role) | Deleted; the e-mail address can immediately be registered again as a fresh account |
| Refresh tokens (all sessions) | Deleted outright, not merely revoked |
| Password-reset tokens | Deleted |
| Favourites | Deleted |
| Notifications | Deleted |
| Borrowing history (returned loans) | Deleted; no borrowing record is retained |
| Printing requests | Rows deleted, and uploaded document files removed from `UPLOAD_DIR/printing/` |
| Book covers the user uploaded as an admin | Kept — they belong to the catalogue, not the user, and contain no personal data |

Uploaded printing files are removed from disk **after** the database
transaction commits: if the transaction fails and rolls back, the
account and its documents are intact and the user can retry. If a
file removal itself fails after the commit, the account is already
gone; the failure is logged for manual clean-up of the orphaned file.

Afterwards, signing in with the old credentials fails (401),
outstanding refresh tokens are rejected (401), and outstanding access
tokens are rejected immediately (401) because the auth dependency
loads the user from the database on every request. No schema change
was needed for Phase 4, so there is no new migration.

## Uploads (Phase 3)

Uploaded files live under `UPLOAD_DIR` (default `backend/uploads/`,
gitignored) in `covers/` and `printing/` subdirectories, created on
demand. Stored filenames are server-generated UUIDs — the client's
filename is never used as a filesystem path.

### Book covers

| Endpoint | Notes |
| --- | --- |
| `POST /api/v1/books/{id}/cover` | Admin only; multipart form field `file`. Returns `200` `BookOut` with `cover_url` = `/media/covers/<uuid>.<ext>` |
| `DELETE /api/v1/books/{id}/cover` | Admin only; returns `200` `BookOut` with `cover_url: null` and deletes the stored file |
| `GET /media/covers/{filename}` | Public, read-only. Strict UUID filename pattern, correct image `Content-Type`, `X-Content-Type-Options: nosniff`, sandbox CSP, immutable caching. No directory listing, no traversal |

- JPEG, PNG and WebP only. The filename extension, the declared
  Content-Type and the file's magic bytes must all agree; SVG, HTML,
  executables, scripts and mismatched declarations are rejected (415).
- Size limit `MAX_COVER_UPLOAD_BYTES` (default 5 MiB), enforced while
  streaming; oversize uploads get 413 and leave no partial file.
- Replacing a cover deletes the previous local file; deleting a book
  (or clearing/replacing `cover_url` via `PUT`) also removes it.
  External cover URLs (e.g. seeded Open Library covers) are never
  treated as local files.
- Clients should resolve the relative `cover_url` against the API
  base URL. Seeded books use Open Library covers by ISBN (see below)
  until an admin uploads a cover, which replaces the URL.

### Printing documents

| Endpoint | Notes |
| --- | --- |
| `POST /api/v1/printing/upload` | Authenticated; multipart `file` (required), `pages` (required int), `copies` (int, default 1), `document_name` (optional; defaults to the sanitised original filename). Returns `201` `PrintingOut` |
| `GET /api/v1/printing/{id}/file` | Owner or admin only (other users 403; missing request or no attached file 404). Always an `attachment` download with a sanitised filename, `nosniff` and `Cache-Control: private, no-store` — never inline |
| `POST /api/v1/printing` · `GET /api/v1/printing/me` | Unchanged Phase 1 JSON endpoints; responses now also carry the file fields below |

`PrintingOut` gains additive fields: `file_name` (sanitised original
filename), `file_content_type`, `file_size` (bytes) and `has_file`
(boolean). They are `null`/`null`/`null`/`false` for requests created
through the JSON endpoint. The stored on-disk filename is never
exposed; download through `GET /api/v1/printing/{id}/file` when
`has_file` is true.

- PDF, JPEG, PNG and WebP only, validated like covers (extension +
  declared type + magic bytes must agree). **DOC/DOCX are rejected:**
  DOCX is a ZIP container that cannot be validated safely from magic
  bytes alone (archive-member inspection, zip bombs, macros), and DOC
  is a legacy OLE format. Ask users to export Word documents to PDF.
- Size limit `MAX_PRINT_UPLOAD_BYTES` (default 20 MiB), streamed with
  the same 413/no-partial-file behaviour as covers.
- Metadata is stored on `printing_requests` (`file_stored_name`,
  `file_name`, `file_content_type`, `file_size`; Alembic `0003`).

### Seed covers

`seed.py` sets each seeded book's `cover_url` to Open Library's cover
service by ISBN (`https://covers.openlibrary.org/b/isbn/<isbn>-L.jpg?default=false`).
The seeded ISBNs are real, checksum-valid ISBN-13s for well-known
editions, and Open Library (Internet Archive) is a stable, reputable
source. `default=false` returns 404 instead of a blank placeholder
image when no cover exists, so the app can show its own placeholder.
This is demo data only: re-running the seed backfills a missing cover
but never overwrites an existing `cover_url`, and an admin upload
replaces the seeded URL permanently.

## Production / HTTPS preparation

The API itself speaks plain HTTP on localhost; TLS is terminated by a
reverse proxy. Worked examples with the placeholder domain
`library.example.com` are in `deploy/`:

- `deploy/Caddyfile.example` — Caddy (automatic Let's Encrypt),
  25 MB request-body limit, security headers, proxy to uvicorn.
- `deploy/nginx.conf.example` — nginx + certbot-style certificates,
  HTTP→HTTPS redirect, `client_max_body_size 25m`, security headers.

Keep the proxy body-size limit at or above `MAX_PRINT_UPLOAD_BYTES`
plus multipart overhead, and never expose `UPLOAD_DIR` as static
files — printing documents are private and must go through the
authenticated download endpoint.

Production environment checklist:

- [ ] `SECRET_KEY` set to a long random value via the environment
      (never committed); rotating it invalidates access tokens.
- [ ] `DATABASE_URL` pointing at PostgreSQL; run
      `alembic upgrade head` before starting the new version.
- [ ] `ACCESS_TOKEN_EXPIRE_MINUTES=30`–`60` (refresh rotation covers
      the rest); `REFRESH_TOKEN_EXPIRE_DAYS` reviewed.
- [ ] `TRUSTED_HOSTS=library.example.com` (your real domain; enables
      the Host-header allow-list) and `CORS_ORIGINS` limited to your
      real web origin(s) — no localhost/emulator origins.
- [ ] `MAILER=smtp` with real `SMTP_*` values so password reset works;
      never `MAILER=console` in production.
- [ ] `UPLOAD_DIR` on a persistent volume outside the code tree,
      writable only by the app user, included in backups (covers and
      printing documents are not in the database).
- [ ] uvicorn bound to `127.0.0.1` behind the proxy with
      `--proxy-headers --forwarded-allow-ips=127.0.0.1`; only the
      proxy's 80/443 ports are public.
- [ ] Seed accounts (`SEED_*`) unset, or set only long enough to
      create the first admin and then removed/rotated.
- [ ] Consider disabling `/docs` in production or restricting it at
      the proxy.

## Environment variables

See `.env.example` for placeholders. Summary:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy URL; SQLite by default, PostgreSQL in production |
| `SECRET_KEY` | JWT signing secret (real value only via the environment) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access-token lifetime (see above) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh-token lifetime |
| `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` | Reset-token lifetime |
| `CORS_ORIGINS` | Comma-separated allowed origins |
| `TRUSTED_HOSTS` | Comma-separated Host allow-list; empty disables it (local dev). Set your domain in production |
| `UPLOAD_DIR` | Upload storage directory (`covers/` + `printing/` inside); relative paths resolve against `backend/` |
| `MAX_COVER_UPLOAD_BYTES` | Book-cover size cap (default 5242880 = 5 MiB) |
| `MAX_PRINT_UPLOAD_BYTES` | Printing-document size cap (default 20971520 = 20 MiB) |
| `MAILER` | `smtp`, `console` (dev only), or empty |
| `PASSWORD_RESET_DEV_CONSOLE` | Explicit opt-in for the dev console mailer |
| `PASSWORD_RESET_LINK_BASE` | Optional reset link/deep-link base |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` / `SMTP_USE_TLS` | SMTP delivery settings |
| `SEED_ADMIN_*` / `SEED_USER_*` | Optional local-dev seed accounts (seed.py only) |

## Test

```bash
python -m pytest -q
```

Tests use a throwaway SQLite database and cover health, register/login/me,
auth-required (401), book search and ISBN lookup, borrow/return availability,
favourites, admin-only 403s, printing requests, notifications, refresh-token
rotation and reuse revocation, logout, password reset (generic response,
single-use, expiry, invalidation) and change, and Alembic upgrade/downgrade
against a temporary database. Phase 3 tests
(`tests/test_uploads_phase3.py`) cover cover upload/serving/replace/delete,
type and magic-byte rejection, oversize limits, printing upload metadata,
download authorisation (owner/admin/other), the unchanged JSON printing
endpoint, and migration `0003` upgrade from `0002`, fresh-head and
downgrade. Phase 4 tests (`tests/test_account_deletion_phase4.py`)
cover wrong-password and blocked deletions leaving the account intact,
the full deletion cascade verified in the database (including the
printing file's removal from disk), old credentials/tokens being
rejected, e-mail reuse, active-borrowing and last-admin 409s, and a
non-last admin deleting their own account. Upload tests use a
temporary `UPLOAD_DIR`; they never write into the repository's
`uploads/`. Reset tokens are captured through an
in-memory mailer injected in tests; the API never exposes them.

## API summary

| Method & path | Notes |
| --- | --- |
| `POST /api/v1/auth/register` | `{email, password, full_name}` → 201 user (role `user`) |
| `POST /api/v1/auth/login` | `{email, password}` → `{access_token, refresh_token, token_type: "bearer"}`; 401 on bad credentials |
| `POST /api/v1/auth/refresh` | `{refresh_token}` → new `{access_token, refresh_token, token_type}`; 401 if invalid/expired/reused |
| `POST /api/v1/auth/logout` | `{refresh_token}` → 200 `{"detail": "Logged out"}` (idempotent) |
| `POST /api/v1/auth/password-reset/request` | `{email}` → always 200 generic `{"detail": …}` |
| `POST /api/v1/auth/password-reset/confirm` | `{token, new_password}` → 200 `{"detail": …}`; 400 invalid/expired/used token; 422 weak password |
| `POST /api/v1/auth/password/change` | Authenticated; `{current_password, new_password}` → 200; 400 wrong current password |
| `POST /api/v1/auth/delete-account` | Authenticated; `{current_password}` → 200 `{"detail": "Your account has been deleted."}`; 400 wrong password; 409 active borrowings or last admin (Phase 4) |
| `GET /api/v1/auth/me` | Current user (JWT bearer) |
| `GET /api/v1/books?search=&category_id=&available_only=` | Search matches title/author/ISBN; optional `limit`/`offset` |
| `GET /api/v1/books/{id}` · `GET /api/v1/books/isbn/{isbn}` | 404 if absent |
| `POST/PUT/DELETE /api/v1/books[/{id}]` | Admin only; delete is refused (400) while copies are on loan |
| `GET /api/v1/categories` · `POST /api/v1/categories` | POST is admin only |
| `POST /api/v1/borrowings` | `{book_id}`; 400 if no copies available; 14-day loan |
| `POST /api/v1/borrowings/{id}/return` | Restores availability |
| `GET /api/v1/borrowings/me` · `GET /api/v1/borrowings/history` | Both return the full list (active + returned), newest first |
| `POST/DELETE /api/v1/favourites/{book_id}` · `GET /api/v1/favourites` | POST returns the book; GET returns books |
| `GET /api/v1/resources` · `GET /api/v1/bundles` · `GET /api/v1/things` | Seeded catalogue extras |
| `POST /api/v1/books/{id}/cover` · `DELETE /api/v1/books/{id}/cover` | Admin only; multipart `file` upload / cover removal (Phase 3) |
| `GET /media/covers/{filename}` | Public read-only cover image (Phase 3; outside `/api/v1`) |
| `POST /api/v1/printing` · `GET /api/v1/printing/me` | Status starts as `pending`; responses include `file_name`/`file_content_type`/`file_size`/`has_file` |
| `POST /api/v1/printing/upload` | Multipart document upload (PDF/image) + `pages`/`copies`/`document_name` (Phase 3) |
| `GET /api/v1/printing/{id}/file` | Owner/admin attachment download (Phase 3) |
| `GET /api/v1/notifications` · `POST /api/v1/notifications/{id}/read` | Per-user; a welcome notification is created on registration |
| `GET /api/v1/admin/users` · `GET /api/v1/admin/stats` | Admin only |
| `GET /health` | `{"status": "ok"}` |

Errors use FastAPI's standard shape: `{"detail": "..."}` with 400/401/403/404/409
as appropriate, and 422 for validation failures. All endpoints except
register, login, refresh, logout, password-reset request/confirm,
`/health`, and public cover images (`GET /media/covers/...`) require a
JWT bearer token.

## Structure

```
app/
  main.py          FastAPI app, CORS, router mounting, /health
  core/            config (env settings) and security (bcrypt, JWT,
                   opaque-token generation/hashing)
  db/              declarative base and engine/session
  models/          SQLAlchemy models (incl. refresh/reset token tables)
  schemas/         Pydantic request/response schemas (the API contract)
  services/        auth_tokens (refresh/reset lifecycle), mailer
                   (SMTP / dev console / null), uploads (Phase 3 file
                   validation and storage)
  api/             routers: auth (incl. account deletion), books
                   (incl. cover upload),
                   borrowings, favourites, catalogue
                   (resources/bundles/things), printing (incl.
                   document upload/download), notifications, admin,
                   media (public cover serving); deps.py holds guards
deploy/            Caddy and nginx HTTPS reverse-proxy examples
uploads/           uploaded covers/printing files (gitignored, created
                   on demand; UPLOAD_DIR can point elsewhere)
alembic/           migration environment and versions/ (source of truth)
alembic.ini        Alembic config (no credentials; URL from settings)
seed.py            idempotent sample data
schema.sql         PostgreSQL DDL mirroring the models (reference)
tests/             pytest suite
```
