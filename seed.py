"""Seed sample catalogue data. Idempotent: safe to run more than once.

Usage:
    python seed.py

Demo accounts are created ONLY if SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD
(and/or SEED_USER_EMAIL / SEED_USER_PASSWORD) are set in the environment.
Use placeholder, local-development-only passwords — never real credentials.
"""
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.models import Book, Bundle, Category, Notification, OnlineResource, Thing, User

CATEGORIES = [
    ("Fiction", "Novels and stories"),
    ("Classics", "Timeless literature"),
    ("Science", "Popular science and reference"),
    ("History", "History and biography"),
    ("Technology", "Computing and engineering"),
]

# title, author, isbn, category, year, total_copies, description
BOOKS = [
    ("Pride and Prejudice", "Jane Austen", "9780141439518", "Classics", 1813, 4,
     "Elizabeth Bennet spars with the proud Mr Darcy in Austen's beloved comedy of manners."),
    ("1984", "George Orwell", "9780451524935", "Fiction", 1949, 5,
     "Winston Smith lives under the watchful eye of Big Brother in Orwell's dystopian classic."),
    ("To Kill a Mockingbird", "Harper Lee", "9780061120084", "Fiction", 1960, 3,
     "Scout Finch comes of age in a small Southern town as her father defends an innocent man."),
    ("The Great Gatsby", "F. Scott Fitzgerald", "9780743273565", "Classics", 1925, 3,
     "Jay Gatsby's glittering parties mask a single-minded obsession in Jazz Age New York."),
    ("Moby-Dick", "Herman Melville", "9780142437247", "Classics", 1851, 2,
     "Captain Ahab's obsessive hunt for the white whale aboard the Pequod."),
    ("Jane Eyre", "Charlotte Brontë", "9780141441146", "Classics", 1847, 3,
     "An orphaned governess finds love and independence at Thornfield Hall."),
    ("A Brief History of Time", "Stephen Hawking", "9780553380163", "Science", 1988, 2,
     "From the Big Bang to black holes: Hawking's landmark tour of the universe."),
    ("Sapiens: A Brief History of Humankind", "Yuval Noah Harari", "9780062316097", "History", 2011, 4,
     "How Homo sapiens came to dominate the world, from foragers to empires."),
]

RESOURCES = [
    ("Project Gutenberg", "Over 70,000 free eBooks, mostly public-domain classics.",
     "https://www.gutenberg.org", "ebook"),
    ("Open Library", "Borrow and read millions of books online.",
     "https://openlibrary.org", "ebook"),
    ("Khan Academy", "Free lessons in maths, science, computing and more.",
     "https://www.khanacademy.org", "course"),
    ("arXiv", "Open-access archive of scholarly preprints.",
     "https://arxiv.org", "journal"),
]

THINGS = [
    ("Scientific calculator", "Casio-style scientific calculator, 3-day loan.", True),
    ("Portable projector", "HDMI mini projector with carry case, 1-day loan.", True),
    ("Noise-cancelling headphones", "Over-ear headphones for study rooms.", True),
    ("Board game: Chess set", "Wooden chess set for the common room.", False),
]


def _seed_user(db: Session, email_var: str, password_var: str, name_var: str,
               default_name: str, role: str) -> User | None:
    email, password = os.getenv(email_var), os.getenv(password_var)
    if not email or not password:
        print(f"Skipping {role} seed account ({email_var}/{password_var} not set).")
        return None
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        user = User(email=email.lower(), full_name=os.getenv(name_var, default_name),
                    hashed_password=hash_password(password), role=role)
        db.add(user)
        db.flush()
        db.add(Notification(user_id=user.id, title="Welcome to the Smart Digital Library",
                            message="Your seeded local-development account is ready."))
        print(f"Created {role} seed account: {email}")
    return user


def seed(db: Session) -> None:
    categories: dict[str, Category] = {}
    for name, description in CATEGORIES:
        category = db.scalar(select(Category).where(Category.name == name))
        if category is None:
            category = Category(name=name, description=description)
            db.add(category)
            db.flush()
        categories[name] = category

    books: dict[str, Book] = {}
    for title, author, isbn, category_name, year, copies, description in BOOKS:
        book = db.scalar(select(Book).where(Book.isbn == isbn))
        if book is None:
            book = Book(title=title, author=author, isbn=isbn, description=description,
                        category_id=categories[category_name].id, published_year=year,
                        total_copies=copies, available_copies=copies)
            db.add(book)
            db.flush()
        books[isbn] = book

    for title, description, url, resource_type in RESOURCES:
        if db.scalar(select(OnlineResource).where(OnlineResource.title == title)) is None:
            db.add(OnlineResource(title=title, description=description, url=url, type=resource_type))

    for name, description, available in THINGS:
        if db.scalar(select(Thing).where(Thing.name == name)) is None:
            db.add(Thing(name=name, description=description, available=available))

    bundles = [
        ("Classic Literature Starter Pack", "Four essential classics to begin with.",
         ["9780141439518", "9780743273565", "9780142437247", "9780141441146"]),
        ("Big Ideas: Science & History", "Two bestselling tours of the universe and humankind.",
         ["9780553380163", "9780062316097"]),
    ]
    for title, description, isbns in bundles:
        if db.scalar(select(Bundle).where(Bundle.title == title)) is None:
            bundle = Bundle(title=title, description=description)
            bundle.books = [books[isbn] for isbn in isbns]
            db.add(bundle)

    _seed_user(db, "SEED_ADMIN_EMAIL", "SEED_ADMIN_PASSWORD", "SEED_ADMIN_FULL_NAME", "Library Admin", "admin")
    _seed_user(db, "SEED_USER_EMAIL", "SEED_USER_PASSWORD", "SEED_USER_FULL_NAME", "Demo Reader", "user")
    db.commit()


if __name__ == "__main__":
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        seed(session)
    print("Seed complete.")
