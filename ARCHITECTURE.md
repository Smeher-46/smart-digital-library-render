# Smart Digital Library — Architecture

## Overview

Two deployable parts share one contract (see [API.md](API.md)):

- **Android app** — Kotlin, Jetpack Compose, Material 3, MVVM + Clean
  Architecture, Hilt, Room, Retrofit/OkHttp, Coroutines/Flow, Coil, CameraX +
  ML Kit barcode scanning.
- **Backend** — Python, FastAPI, SQLAlchemy, Pydantic; PostgreSQL in
  production via `DATABASE_URL`, SQLite for local development.

The visual design follows the reference screenshot: dark navy background
(`#0B1226`), blue-grey rounded cards, white typography, minimalist line icons,
book covers providing the colour.

## Android layers

```
presentation/   Compose screens, ViewModels (StateFlow UI state), navigation
                graph, theme, reusable components (BookCard, FeatureCard,
                SectionHeader, loading/empty/error states)
      │  depends on
domain/         Plain models (Book, User, Borrowing, …), ISBN checksum
                validation. No Android or network dependencies.
      ▲  implemented by
data/           LibraryRepository (interface) + implementation
                remote/  Retrofit service, DTOs mirroring the backend schemas,
                         AuthInterceptor (adds the JWT), TokenStore
                local/   Room database: cached_books, favourites
di/             Hilt modules wiring OkHttp, Retrofit, Room and the repository
```

Rules that keep this clean:

- Screens never call Retrofit or Room directly; they observe ViewModel state.
- DTOs (snake_case wire format) are mapped to domain models in the repository,
  so a backend field rename touches one file.
- The repository returns `Result<T>`; HTTP errors are translated from
  FastAPI's `{"detail": ...}` body into a human-readable message (422 becomes
  "Please check the details you entered.").
- Catalogue reads return `Outcome<T>` with an `isSampleFallback` flag. Only
  when the server is unreachable (`IOException`) does the repository serve the
  clearly labelled offline sample data, and screens show a banner saying so.
  Authentication, borrowing, favourites and printing never fall back — they
  surface the real error.
- Room caches the book list and mirrors favourites, giving an
  offline-friendly base for later phases.

### Screens and wiring

| Screen | Data source |
| --- | --- |
| Splash, Onboarding | Local; splash routes by stored token |
| Login, Register | `POST /auth/login`, `POST /auth/register` (+ auto-login) |
| Home Dashboard | `GET /books` (featured + recently added), unread count from `GET /notifications` |
| Advanced Search | `GET /books?search=&category_id=&available_only=`, `GET /categories` |
| Book Details | `GET /books/{id}`, `POST /borrowings`, favourites toggle |
| ISBN Scanner | CameraX + ML Kit (EAN-13/EAN-8), checksum validation, `GET /books/isbn/{isbn}`, manual entry fallback |
| Digital Library | `GET /resources`, opens the resource URL |
| Categories, Book Bundles, Library of Things, Favourites | `GET /categories`, `/bundles`, `/things`, `/favourites` |
| My Borrowed Books, Borrowing History | `GET /borrowings/me`, `/borrowings/history`, `POST /borrowings/{id}/return` |
| Mobile Printing | `POST /printing`, `GET /printing/me` |
| Notifications, Social | `GET /notifications`, `POST /notifications/{id}/read` (Social shows announcements in Phase 1) |
| Profile, Settings, Help | `GET /auth/me`; local preferences/info |
| Admin Dashboard | `GET /admin/stats`, `/admin/users`, `POST /books`, `DELETE /books/{id}`; gated on the `admin` role in the UI and enforced by the API (403) |

## Backend layers

```
app/main.py     FastAPI app, CORS, router mounting under /api/v1, GET /health
app/api/        Routers: auth, books (+categories), borrowings, favourites,
                catalogue (resources/bundles/things), printing,
                notifications, admin; deps.py holds auth guards
app/schemas/    Pydantic request/response schemas — the API contract
app/models/     SQLAlchemy models (users, books, categories, borrowings,
                favourites, resources, bundles, things, printing, notifications)
app/core/       Environment config, password hashing (bcrypt), JWT
app/db/         Engine/session; SQLite by default, PostgreSQL via DATABASE_URL
seed.py         Idempotent sample catalogue; demo accounts only from env vars
schema.sql      PostgreSQL DDL mirroring the models
tests/          pytest suite (8 tests) over a throwaway SQLite database
```

## Data flow (example: borrowing a book)

1. User taps **Borrow now** on Book Details.
2. `BookDetailViewModel` calls `repository.borrow(bookId)`.
3. Repository posts `{book_id}` to `/api/v1/borrowings`; `AuthInterceptor`
   attaches the stored JWT.
4. Backend checks the token, verifies a copy is available, creates a 14-day
   loan and decrements `available_copies` — or returns `400` with a detail
   message the app displays verbatim.
5. The ViewModel updates state (confirmation with due date, availability
   decremented); My Borrowed Books re-reads `/borrowings/me`.

## Security

Implemented now:

- Passwords hashed with bcrypt; never stored or returned in plain text.
- JWT bearer authentication on every endpoint except register, login and
  `/health`; role-based access (`admin` required for catalogue writes and
  admin endpoints), enforced server-side.
- Input validation via Pydantic (lengths, ranges, email format) and business
  rules (duplicate ISBN, deleting a book that is on loan, borrowing with no
  copies).
- Secrets only via environment variables; `.env.example` contains placeholders;
  no signing keys or credentials in the repository.
- Android HTTP logging is BASIC level only (no bodies or tokens).

Before production (explicitly not done yet):

- Serve the API over HTTPS and remove `usesCleartextTraffic` from the manifest.
- Move the Android token store to EncryptedSharedPreferences/DataStore; add
  refresh tokens and expiry handling (a 401 currently surfaces as an error and
  the user signs in again).
- Rate limiting, audit logging, and Alembic migrations on the backend.
- Disable HTTP logging in release builds.

## Testing

- Backend: `python -m pytest -q` — 8 tests covering health, register/login/me,
  401s, search and ISBN lookup, borrow/return availability, favourites, admin
  403s, printing and notifications. Verified passing.
- Android: unit tests for the ISBN validator and `HomeViewModel` (fake
  repository) in `app/src/test`. **Not yet run** — the authoring workspace had
  no Java/Android SDK, so the Android project has not been compiled. First
  Android Studio sync (JDK 17) is the compile check; run `./gradlew test`
  there.

## Roadmap

1. **Compile and polish** in Android Studio; fix anything the first sync
   surfaces; test on an emulator and a physical device.
2. Push notifications (FCM) for due-date reminders and announcements.
3. Printing file upload (multipart) with staff-side download.
4. Reservations, renewals and fines; due-date reminder jobs.
5. Dedicated Social/community API (posts, events) replacing the announcements
   feed.
6. Alembic migrations, CI for backend tests and Android builds, crash
   reporting.
7. Production hardening (above) and Google Play release with a signed AAB.
