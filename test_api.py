"""End-to-end API tests against the shared Phase 1 contract."""
from tests.conftest import register_and_login


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_register_login_me(client):
    registered = client.post("/api/v1/auth/register", json={
        "email": "new@example.com", "password": "password123", "full_name": "New Reader"})
    assert registered.status_code == 201
    body = registered.json()
    assert body["email"] == "new@example.com" and body["role"] == "user" and "password" not in body

    duplicate = client.post("/api/v1/auth/register", json={
        "email": "new@example.com", "password": "password123", "full_name": "Copy"})
    assert duplicate.status_code == 400

    bad_login = client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": "wrong-password"})
    assert bad_login.status_code == 401

    login = client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": "password123"})
    assert login.status_code == 200
    assert login.json()["token_type"] == "bearer" and login.json()["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["full_name"] == "New Reader"


def test_auth_required(client):
    assert client.get("/api/v1/books").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/books", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_book_search_and_isbn(client, user_headers):
    books = client.get("/api/v1/books", headers=user_headers)
    assert books.status_code == 200 and len(books.json()) == 2
    assert set(books.json()[0]) == {"id", "title", "author", "isbn", "description", "category_id",
                                     "cover_url", "published_year", "total_copies", "available_copies"}

    search = client.get("/api/v1/books", params={"search": "orwell"}, headers=user_headers)
    assert [b["title"] for b in search.json()] == ["1984"]

    by_isbn = client.get("/api/v1/books/isbn/9780141439518", headers=user_headers)
    assert by_isbn.status_code == 200 and by_isbn.json()["title"] == "Pride and Prejudice"
    assert client.get("/api/v1/books/isbn/0000000000000", headers=user_headers).status_code == 404
    assert client.get("/api/v1/books/9999", headers=user_headers).status_code == 404

    categories = client.get("/api/v1/categories", headers=user_headers)
    assert categories.status_code == 200 and categories.json()[0]["name"] == "Fiction"


def test_borrow_and_return_availability(client, user_headers):
    book = client.get("/api/v1/books/isbn/9780451524935", headers=user_headers).json()
    assert book["available_copies"] == 1

    borrowed = client.post("/api/v1/borrowings", json={"book_id": book["id"]}, headers=user_headers)
    assert borrowed.status_code == 201, borrowed.text
    borrowing = borrowed.json()
    assert borrowing["status"] == "active" and borrowing["returned_at"] is None and borrowing["due_at"]

    after = client.get(f"/api/v1/books/{book['id']}", headers=user_headers).json()
    assert after["available_copies"] == 0

    # No copies left for a second reader.
    other_headers = register_and_login(client, email="other@example.com")
    assert client.post("/api/v1/borrowings", json={"book_id": book["id"]},
                       headers=other_headers).status_code == 400

    returned = client.post(f"/api/v1/borrowings/{borrowing['id']}/return", headers=user_headers)
    assert returned.status_code == 200
    assert returned.json()["status"] == "returned" and returned.json()["returned_at"]
    assert client.get(f"/api/v1/books/{book['id']}", headers=user_headers).json()["available_copies"] == 1

    history = client.get("/api/v1/borrowings/history", headers=user_headers)
    assert history.status_code == 200 and len(history.json()) == 1
    assert client.get("/api/v1/borrowings/me", headers=user_headers).json() == history.json()


def test_favourites(client, user_headers):
    book = client.get("/api/v1/books/isbn/9780141439518", headers=user_headers).json()
    added = client.post(f"/api/v1/favourites/{book['id']}", headers=user_headers)
    assert added.status_code == 201 and added.json()["id"] == book["id"]
    favourites = client.get("/api/v1/favourites", headers=user_headers)
    assert [b["id"] for b in favourites.json()] == [book["id"]]
    assert client.delete(f"/api/v1/favourites/{book['id']}", headers=user_headers).status_code == 200
    assert client.get("/api/v1/favourites", headers=user_headers).json() == []


def test_admin_only_endpoints(client, user_headers, admin_headers):
    payload = {"title": "Jane Eyre", "author": "Charlotte Brontë", "isbn": "9780141441146", "total_copies": 2}
    assert client.post("/api/v1/books", json=payload, headers=user_headers).status_code == 403
    assert client.get("/api/v1/admin/users", headers=user_headers).status_code == 403
    assert client.get("/api/v1/admin/stats", headers=user_headers).status_code == 403
    assert client.post("/api/v1/categories", json={"name": "Science"}, headers=user_headers).status_code == 403

    created = client.post("/api/v1/books", json=payload, headers=admin_headers)
    assert created.status_code == 201 and created.json()["available_copies"] == 2
    updated = client.put(f"/api/v1/books/{created.json()['id']}",
                         json={"total_copies": 5}, headers=admin_headers)
    assert updated.status_code == 200 and updated.json()["available_copies"] == 5

    users = client.get("/api/v1/admin/users", headers=admin_headers)
    assert users.status_code == 200 and len(users.json()) == 2
    stats = client.get("/api/v1/admin/stats", headers=admin_headers)
    assert stats.status_code == 200 and stats.json()["books"] == 3 and stats.json()["users"] == 2


def test_printing_notifications_and_catalogue(client, user_headers):
    created = client.post("/api/v1/printing",
                          json={"document_name": "essay.pdf", "pages": 10, "copies": 2}, headers=user_headers)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "pending" and created.json()["pages"] == 10
    mine = client.get("/api/v1/printing/me", headers=user_headers)
    assert len(mine.json()) == 1 and mine.json()[0]["document_name"] == "essay.pdf"
    assert client.post("/api/v1/printing", json={"document_name": "x.pdf", "pages": 0},
                       headers=user_headers).status_code == 422

    notifications = client.get("/api/v1/notifications", headers=user_headers)
    assert notifications.status_code == 200 and len(notifications.json()) == 1  # welcome message
    note = notifications.json()[0]
    assert note["is_read"] is False
    read = client.post(f"/api/v1/notifications/{note['id']}/read", headers=user_headers)
    assert read.status_code == 200 and read.json()["is_read"] is True

    for path in ("/api/v1/resources", "/api/v1/bundles", "/api/v1/things"):
        response = client.get(path, headers=user_headers)
        assert response.status_code == 200 and response.json() == []
