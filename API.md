# Smart Digital Library — API reference

Base URL (local development): `http://localhost:8000`
From the Android emulator: `http://10.0.2.2:8000`

All API routes live under `/api/v1`, except `GET /health`. Interactive
documentation (Swagger UI) is available at `/docs` while the server runs. This
reference is taken from the real backend (`backend/app/schemas/schemas.py` and
`backend/app/api/`).

## Authentication

All endpoints except `POST /api/v1/auth/register`, `POST /api/v1/auth/login`
and `GET /health` require a JWT bearer token — including read endpoints such
as `GET /api/v1/books`:

```
Authorization: Bearer <access_token>
```

Roles: `user` and `admin`. Admin-only endpoints return `403` for regular
users. Registration always creates a `user`; admin accounts are seeded via
environment variables (see `backend/README.md`).

## Conventions

- Creates return `201` with the created object.
- Deletes return `200` with `{"detail": "..."}`.
- Errors use FastAPI's shape: `{"detail": "..."}` with `400` (bad request /
  business rule), `401` (missing or invalid token), `403` (admin only),
  `404` (not found), and `422` for validation failures (detail is then a list
  of field errors).
- Loans run for **14 days**; borrowing fails with `400` when no copies are
  available.
- Timestamps are ISO 8601 UTC datetimes.

## Endpoints

### Health and auth

| Method & path | Auth | Request body | Response |
| --- | --- | --- | --- |
| `GET /health` | none | — | `{"status": "ok"}` |
| `POST /api/v1/auth/register` | none | `{email, password, full_name}` (password ≥ 8 chars) | `201` user `{id, email, full_name, role}` |
| `POST /api/v1/auth/login` | none | `{email, password}` | `{access_token, token_type: "bearer"}` |
| `GET /api/v1/auth/me` | bearer | — | current user |

Registration also creates a welcome notification. Note that register returns
the user, not a token — clients log in immediately afterwards (the Android app
does this automatically).

### Books and categories

| Method & path | Auth | Notes |
| --- | --- | --- |
| `GET /api/v1/books?search=&category_id=&available_only=&limit=&offset=` | bearer | Search matches title, author or ISBN (case-insensitive). `limit` default 100 (1–500), `offset` default 0. Ordered by title. |
| `GET /api/v1/books/{id}` | bearer | `404` if absent |
| `GET /api/v1/books/isbn/{isbn}` | bearer | Exact ISBN match; `404` if absent |
| `POST /api/v1/books` | admin | `201`; body below |
| `PUT /api/v1/books/{id}` | admin | Partial update; same fields, all optional |
| `DELETE /api/v1/books/{id}` | admin | `200 {"detail": ...}`; refused with `400` while copies are on loan |
| `GET /api/v1/categories` | bearer | List of `{id, name, description}` |
| `POST /api/v1/categories` | admin | `201`; `{name, description?}` |

Book object: `{id, title, author, isbn, description, category_id, cover_url,
published_year, total_copies, available_copies}` (nullable fields may be
`null`). Create body requires `title` and `author`; `isbn`, `description`,
`category_id`, `cover_url`, `published_year`, `total_copies` (default 1) and
`available_copies` (defaults to `total_copies`) are optional. Duplicate ISBN
or unknown `category_id` returns `400`.

### Borrowings and favourites

| Method & path | Auth | Request body | Response |
| --- | --- | --- | --- |
| `POST /api/v1/borrowings` | bearer | `{book_id}` | `201` borrowing; `400` if no copies available |
| `POST /api/v1/borrowings/{id}/return` | bearer | — | updated borrowing; restores availability |
| `GET /api/v1/borrowings/me` | bearer | — | full list (active + returned), newest first |
| `GET /api/v1/borrowings/history` | bearer | — | same full list, newest first |
| `GET /api/v1/favourites` | bearer | — | list of favourite **books** |
| `POST /api/v1/favourites/{book_id}` | bearer | — | `201`, returns the **book** |
| `DELETE /api/v1/favourites/{book_id}` | bearer | — | `200 {"detail": ...}` |

Borrowing object: `{id, book_id, user_id, borrowed_at, due_at, returned_at,
status}`. `returned_at` is `null` while the loan is active. Both borrowing
list endpoints intentionally return the complete list; clients filter active
loans (`returned_at == null`) for "my borrowed books".

### Catalogue extras

| Method & path | Auth | Response item |
| --- | --- | --- |
| `GET /api/v1/resources` | bearer | `{id, title, description, url, type}` (online/digital resources) |
| `GET /api/v1/bundles` | bearer | `{id, title, description, book_ids: [int]}` |
| `GET /api/v1/things` | bearer | `{id, name, description, available}` (Library of Things) |

### Printing and notifications

| Method & path | Auth | Request body | Response |
| --- | --- | --- | --- |
| `POST /api/v1/printing` | bearer | `{document_name, pages (1–10000), copies (1–100, default 1)}` | `201` request, status starts `pending` |
| `GET /api/v1/printing/me` | bearer | — | my printing requests |
| `GET /api/v1/notifications` | bearer | — | my notifications, newest first |
| `POST /api/v1/notifications/{id}/read` | bearer | — | updated notification |

Printing object: `{id, user_id, document_name, pages, copies, status,
created_at}`. Notification object: `{id, title, message, is_read, created_at}`.

### Admin

| Method & path | Auth | Response |
| --- | --- | --- |
| `GET /api/v1/admin/users` | admin | list of users |
| `GET /api/v1/admin/stats` | admin | `{users, books, categories, borrowings, active_borrowings, favourites, printing_requests, resources, bundles, things}` (all integers) |

## Example

```bash
# Register, then log in to get a token
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"reader@example.com","password":"a-strong-password","full_name":"Test Reader"}'

TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"reader@example.com","password":"a-strong-password"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

curl "http://localhost:8000/api/v1/books?search=gatsby" -H "Authorization: Bearer $TOKEN"
curl -X POST http://localhost:8000/api/v1/borrowings \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"book_id": 1}'
```
