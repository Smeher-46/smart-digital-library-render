-- Smart Digital Library — PostgreSQL schema (Phase 3).
-- Mirrors the SQLAlchemy models in app/models/models.py for reference.
-- Alembic migrations (alembic/versions/) are the source of truth for
-- creating and upgrading real databases: run `alembic upgrade head`.
-- For local development the API can also create tables automatically
-- (SQLite by default, or PostgreSQL via DATABASE_URL).

CREATE TABLE IF NOT EXISTS users (
    id              SERIAL PRIMARY KEY,
    email           VARCHAR(320) NOT NULL UNIQUE,
    full_name       VARCHAR(200) NOT NULL,
    hashed_password VARCHAR(255) NOT NULL,
    role            VARCHAR(20)  NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_users_email ON users (email);

CREATE TABLE IF NOT EXISTS categories (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(120) NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS books (
    id               SERIAL PRIMARY KEY,
    title            VARCHAR(300) NOT NULL,
    author           VARCHAR(200) NOT NULL,
    isbn             VARCHAR(20) UNIQUE,
    description      TEXT,
    category_id      INTEGER REFERENCES categories (id) ON DELETE SET NULL,
    cover_url        VARCHAR(1000),
    published_year   INTEGER,
    total_copies     INTEGER NOT NULL DEFAULT 1 CHECK (total_copies >= 0),
    available_copies INTEGER NOT NULL DEFAULT 1 CHECK (available_copies >= 0)
);
CREATE INDEX IF NOT EXISTS ix_books_title ON books (title);
CREATE INDEX IF NOT EXISTS ix_books_author ON books (author);
CREATE INDEX IF NOT EXISTS ix_books_isbn ON books (isbn);

CREATE TABLE IF NOT EXISTS borrowings (
    id          SERIAL PRIMARY KEY,
    book_id     INTEGER NOT NULL REFERENCES books (id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    borrowed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at      TIMESTAMPTZ NOT NULL,
    returned_at TIMESTAMPTZ,
    status      VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'returned'))
);

CREATE TABLE IF NOT EXISTS favourites (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    book_id    INTEGER NOT NULL REFERENCES books (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_favourite_user_book UNIQUE (user_id, book_id)
);

CREATE TABLE IF NOT EXISTS online_resources (
    id          SERIAL PRIMARY KEY,
    title       VARCHAR(300) NOT NULL,
    description TEXT,
    url         VARCHAR(1000) NOT NULL,
    type        VARCHAR(50) NOT NULL DEFAULT 'website'
);

CREATE TABLE IF NOT EXISTS bundles (
    id          SERIAL PRIMARY KEY,
    title       VARCHAR(300) NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS bundle_books (
    bundle_id INTEGER NOT NULL REFERENCES bundles (id) ON DELETE CASCADE,
    book_id   INTEGER NOT NULL REFERENCES books (id) ON DELETE CASCADE,
    PRIMARY KEY (bundle_id, book_id)
);

CREATE TABLE IF NOT EXISTS things (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(200) NOT NULL,
    description TEXT,
    available   BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS printing_requests (
    id                SERIAL PRIMARY KEY,
    user_id           INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    document_name     VARCHAR(300) NOT NULL,
    pages             INTEGER NOT NULL CHECK (pages >= 1),
    copies            INTEGER NOT NULL DEFAULT 1 CHECK (copies >= 1),
    status            VARCHAR(30) NOT NULL DEFAULT 'pending',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Phase 3 uploaded document; NULL = no file attached (JSON-created
    -- request). file_stored_name is the server-generated UUID name
    -- under UPLOAD_DIR/printing/ and is never exposed via the API.
    file_stored_name  VARCHAR(255),
    file_name         VARCHAR(300),
    file_content_type VARCHAR(100),
    file_size         BIGINT
);
-- For databases created before Phase 3 (Alembic 0003 does this too):
ALTER TABLE printing_requests ADD COLUMN IF NOT EXISTS file_stored_name  VARCHAR(255);
ALTER TABLE printing_requests ADD COLUMN IF NOT EXISTS file_name         VARCHAR(300);
ALTER TABLE printing_requests ADD COLUMN IF NOT EXISTS file_content_type VARCHAR(100);
ALTER TABLE printing_requests ADD COLUMN IF NOT EXISTS file_size         BIGINT;

CREATE TABLE IF NOT EXISTS notifications (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    title      VARCHAR(200) NOT NULL,
    message    TEXT NOT NULL,
    is_read    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Phase 2 auth tokens. Only SHA-256 hashes of opaque tokens are stored.
CREATE TABLE IF NOT EXISTS refresh_tokens (
    id              SERIAL PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash      VARCHAR(64) NOT NULL UNIQUE,
    family_id       VARCHAR(36) NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    revoked         BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_reason  VARCHAR(30),
    revoked_at      TIMESTAMPTZ,
    replaced_by_id  INTEGER REFERENCES refresh_tokens (id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_refresh_tokens_user_id ON refresh_tokens (user_id);
CREATE INDEX IF NOT EXISTS ix_refresh_tokens_token_hash ON refresh_tokens (token_hash);
CREATE INDEX IF NOT EXISTS ix_refresh_tokens_family_id ON refresh_tokens (family_id);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id              SERIAL PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash      VARCHAR(64) NOT NULL UNIQUE,
    expires_at      TIMESTAMPTZ NOT NULL,
    used_at         TIMESTAMPTZ,
    invalidated_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_id ON password_reset_tokens (user_id);
CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_token_hash ON password_reset_tokens (token_hash);
