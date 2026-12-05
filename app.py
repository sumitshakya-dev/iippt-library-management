from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
import sqlite3
from flask import Flask, flash, redirect, render_template, request, session, url_for

BASE_DIR = Path(__file__).resolve().parent
DB_NAME = BASE_DIR / "library.db"

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.secret_key = "iippt_library_secret_key"

ADMIN_USER = "admin"
ADMIN_PASS = "admin123"


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    (BASE_DIR / "templates").mkdir(exist_ok=True)
    (BASE_DIR / "static").mkdir(exist_ok=True)

    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS books (
            book_id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            category TEXT NOT NULL,
            isbn TEXT UNIQUE NOT NULL,
            available_copies INTEGER NOT NULL DEFAULT 1
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS issues (
            issue_id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            student_id TEXT NOT NULL DEFAULT '',
            member_name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT '',
            semester TEXT NOT NULL DEFAULT '',
            section TEXT NOT NULL DEFAULT '',
            issue_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Issued',
            FOREIGN KEY (book_id) REFERENCES books(book_id)
        )
    """)

    existing_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(issues)").fetchall()
    }
    migrations = {
        "student_id": "ALTER TABLE issues ADD COLUMN student_id TEXT NOT NULL DEFAULT ''",
        "department": "ALTER TABLE issues ADD COLUMN department TEXT NOT NULL DEFAULT ''",
        "semester": "ALTER TABLE issues ADD COLUMN semester TEXT NOT NULL DEFAULT ''",
        "section": "ALTER TABLE issues ADD COLUMN section TEXT NOT NULL DEFAULT ''",
    }
    for col, sql in migrations.items():
        if col not in existing_cols:
            conn.execute(sql)

    conn.commit()
    conn.close()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("logged_in"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("logged_in"):
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if username == ADMIN_USER and password == ADMIN_PASS:
            session["logged_in"] = True
            session["user"] = username
            flash("Logged in successfully!", "success")
            return redirect(url_for("index"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    conn = get_db()
    today = datetime.now().strftime("%Y-%m-%d")

    total_books = conn.execute("SELECT COALESCE(SUM(available_copies), 0) FROM books").fetchone()[0]
    issued_books = conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'Issued'").fetchone()[0]
    overdue_books = conn.execute(
        "SELECT COUNT(*) FROM issues WHERE status = 'Issued' AND due_date < ?", (today,)
    ).fetchone()[0]
    total_members = conn.execute("SELECT COUNT(DISTINCT student_id) FROM issues").fetchone()[0]

    recent_issues = conn.execute("""
        SELECT issues.issue_id, books.title, issues.student_id, issues.member_name AS name,
               issues.department, issues.semester, issues.section,
               issues.issue_date, issues.due_date, issues.status
        FROM issues
        JOIN books ON issues.book_id = books.book_id
        ORDER BY issues.issue_id DESC
        LIMIT 10
    """).fetchall()
    conn.close()

    return render_template(
        "dashboard.html",
        total_books=total_books,
        total_members=total_members,
        issued_books=issued_books,
        overdue_books=overdue_books,
        recent_issues=recent_issues,
        today=today,
    )


@app.route("/books", methods=["GET", "POST"])
@login_required
def books():
    conn = get_db()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        author = request.form.get("author", "").strip()
        category = request.form.get("category", "").strip()
        isbn = request.form.get("isbn", "").strip()
        copies = int(request.form.get("copies", 1))

        try:
            conn.execute(
                "INSERT INTO books (title, author, category, isbn, available_copies) VALUES (?, ?, ?, ?, ?)",
                (title, author, category, isbn, copies),
            )
            conn.commit()
            flash("Book added successfully!", "success")
        except sqlite3.IntegrityError:
            flash("A book with this ISBN already exists.", "danger")

        conn.close()
        return redirect(url_for("books"))

    all_books = conn.execute("SELECT * FROM books ORDER BY book_id DESC").fetchall()
    conn.close()
    return render_template("books.html", books=all_books)


@app.route("/issued", methods=["GET", "POST"])
@login_required
def issued_books():
    conn = get_db()
    if request.method == "POST":
        book_id = int(request.form.get("book_id"))
        student_id = request.form.get("student_id", "").strip().upper()
        member_name = request.form.get("member_name", "").strip()
        department = request.form.get("department", "").strip()
        semester = request.form.get("semester", "").strip()
        section = request.form.get("section", "").strip().upper()
        issue_date = datetime.now().strftime("%Y-%m-%d")
        due_date = (datetime.now() + timedelta(days=14)).strftime("%Y-%m-%d")

        book = conn.execute("SELECT available_copies FROM books WHERE book_id = ?", (book_id,)).fetchone()
        if book and book["available_copies"] > 0:
            conn.execute("""
                INSERT INTO issues (
                    book_id, student_id, member_name, department, semester, section,
                    issue_date, due_date, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Issued')
            """, (book_id, student_id, member_name, department, semester, section, issue_date, due_date))
            conn.execute(
                "UPDATE books SET available_copies = available_copies - 1 WHERE book_id = ?",
                (book_id,),
            )
            conn.commit()
            flash(
                f"Book issued to {member_name} ({student_id} - {department}, Sem {semester}, Sec {section}).",
                "success",
            )
        else:
            flash("Selected book is out of stock.", "danger")

        conn.close()
        return redirect(url_for("issued_books"))

    available_books = conn.execute("SELECT * FROM books WHERE available_copies > 0").fetchall()
    active_issues = conn.execute("""
        SELECT issues.issue_id, books.title, books.isbn, issues.student_id, issues.member_name,
               issues.department, issues.semester, issues.section,
               issues.issue_date, issues.due_date, issues.status
        FROM issues
        JOIN books ON issues.book_id = books.book_id
        WHERE issues.status = 'Issued'
        ORDER BY issues.issue_id DESC
    """).fetchall()
    conn.close()
    return render_template(
        "issued_books.html",
        available_books=available_books,
        active_issues=active_issues,
    )


@app.route("/return/<int:issue_id>", methods=["POST"])
@login_required
def return_book(issue_id):
    conn = get_db()
    issue = conn.execute("SELECT * FROM issues WHERE issue_id = ?", (issue_id,)).fetchone()

    if issue and issue["status"] == "Issued":
        conn.execute("UPDATE issues SET status = 'Returned' WHERE issue_id = ?", (issue_id,))
        conn.execute(
            "UPDATE books SET available_copies = available_copies + 1 WHERE book_id = ?",
            (issue["book_id"],),
        )
        conn.commit()
        flash("Book returned successfully!", "success")
    else:
        flash("Invalid or already returned record.", "warning")

    conn.close()
    return redirect(url_for("issued_books"))


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)