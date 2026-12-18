from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, jsonify, send_file
import mysql.connector
from mysql.connector import Error
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
import re
import yagmail
import matplotlib
matplotlib.use('Agg')  # Use non-interactive backend
import matplotlib.pyplot as plt
import io
import base64
from datetime import datetime, timedelta
import os
from difflib import SequenceMatcher
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity as sklearn_cosine_similarity
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable
from collections import defaultdict
import math
from datetime import datetime, date, timedelta
from book_cover_ocr import extract_text, find_matching_books   # book-cover OCR
import google.auth
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from googleapiclient.errors import HttpError
from review_sentiment import add_sentiment


app = Flask(__name__)
# os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = r"D:\netra college\sem 9\Book-Recommendation-System\secrets\readnext-pdf-reader-4bc11c49c9fd.json"
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = r"C:\Users\RUSHANG MAHALE\Desktop\Ruchita\sem7\Book-Recommendation-System\secrets\readnext-pdf-reader-4bc11c49c9fd.json"
app.secret_key = "NextRead_2025_LoginKey!"


# --- OCR book-cover scanner settings ---
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024   # reject uploads > 8 MB
ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "webp"}

@app.errorhandler(413)
def upload_too_large(e):
    return jsonify(error="That image is too large (max 8 MB)."), 413

# =========================
# Database configuration
# =========================

# netra
# db_config = {
#     "host": "localhost",
#     "port": 3306,
#     "user": "root",
#     "password": "Netra@432",
#     "database": "books_db1"
# }

# ruchita
db_config = {
    "host": "localhost",
    "port": 3307,
    "user": "root",
    "password": "",
    "database": "books_db1"
}

def get_db_connection():
    return mysql.connector.connect(**db_config)

# =========================
# send mail function
# =========================
def send_email(receiver_email, subject, body):
    try:
        # Login with your Gmail (use app password, not raw Gmail password)
        yag = yagmail.SMTP("sanjaymahale2004@gmail.com", "vmph ujqw gymf flgx")
        yag.send(
            to=receiver_email,
            subject=subject,
            contents=body
        )
        print(f"Email sent to {receiver_email}")
        return True
    except Exception as e:
        print(f"Error sending email to {receiver_email}: {e}")
        return False

# =========================
# Utilities & validators
# =========================
def validate_password(password):
    if len(password) < 8 or len(password) > 16:
        return "Password must be between 8 and 16 characters."
    if not re.search(r"[A-Z]", password):
        return "Password must contain at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must contain at least one lowercase letter."
    if not re.search(r"[0-9]", password):
        return "Password must contain at least one number."
    if not re.search(r"[!@#$%^&*()-_=+/',.?\":{}|<>]", password):
        return "Password must contain at least one special character."
    return None

def validate_registration(form_data):
    errors = {}
    if not form_data.get("first_name"):
        errors["first_name"] = "First name is required."
    if not form_data.get("last_name"):
        errors["last_name"] = "Last name is required."
    if not form_data.get("username"):
        errors["username"] = "Username is required."
    if not form_data.get("email"):
        errors["email"] = "Email is required."

    password_error = validate_password(form_data.get("password", ""))
    if password_error:
        errors["password"] = password_error
    elif form_data.get("password") != form_data.get("confirm_password"):
        errors["confirm_password"] = "Passwords do not match."

    return errors

# =========================
# Calculate similarity between two strings
# =========================
def similarity(a, b):
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()
    # Convert both strings to lowercase to make comparison case-insensitive

# =========================
# ROUTES
# =========================

@app.route("/")
def index():
    # default to login
    return redirect(url_for("login"))

# -------------------------
# Registration
# -------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    form_data = {}
    errors = {}

    if request.method == "POST":
        form_data = {
            "first_name": request.form.get("first_name", "").strip(),
            "last_name": request.form.get("last_name", "").strip(),
            "username": request.form.get("username", "").strip(),
            "email": request.form.get("email", "").strip(),
            "password": request.form.get("password", "").strip(),
            "confirm_password": request.form.get("confirm_password", "").strip()
        }

        errors = validate_registration(form_data)
        if errors:
            return render_template("register.html", form_data=form_data, errors=errors)

        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)

            # email already exist or not
            cursor.execute("SELECT * FROM users WHERE email=%s", (form_data["email"],))
            if cursor.fetchone():
                errors["email"] = "Email already exists."
                conn.close()
                return render_template("register.html", form_data=form_data, errors=errors)
            
            # username already exist or not
            cursor.execute("SELECT * FROM users WHERE username=%s", (form_data["username"],))
            if cursor.fetchone():
                errors["username"] = "Username already exists."
                conn.close()
                return render_template("register.html", form_data=form_data, errors=errors)

            # pwd hash
            hashed_pw = generate_password_hash(form_data["password"])

            # new user data insert 
            cursor.execute(
                "INSERT INTO users (first_name, last_name, username, email, password_hash) VALUES (%s, %s, %s, %s, %s)",
                (form_data["first_name"], form_data["last_name"], form_data["username"], form_data["email"], hashed_pw)
            )
           
            conn.commit()
            user_id = cursor.lastrowid

            # default shelves create
            cursor.execute("""
                INSERT INTO shelves (user_id, name, is_default) VALUES
                (%s, 'Currently Reading', TRUE),
                (%s, 'Read', TRUE),
                (%s, 'Want To Read', TRUE)
            """, (user_id, user_id, user_id))
            conn.commit()

            conn.close()

            session["user_id"] = user_id
            session["username"] = form_data["username"]
            flash("Account created successfully! Now choose your interests.")
            return redirect(url_for("select_interests"))

        except Error as e:
            errors["database"] = str(e)
            return render_template("register.html", form_data=form_data, errors=errors)

    return render_template("register.html", form_data=form_data, errors=errors)


# -------------------------
# Login
# -------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    form_data = {}
    errors = {}

    if request.method == "POST":
        identifier = request.form.get("email", "").strip()  # can be email or username
        password = request.form.get("password", "").strip()

        if not identifier:
            errors["email"] = "Email/Username is required."
        if not password:
            errors["password"] = "Password is required."

        if errors:
            return render_template("login.html", form_data=form_data, errors=errors)

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM users WHERE email=%s OR username=%s", (identifier, identifier))
        user = cursor.fetchone()
        conn.close()

        # check user in table
        if user:
            if check_password_hash(user["password_hash"], password):
                session["user_id"] = user["user_id"]
                session["username"] = user["username"]
                session["role"] = user.get("role", None)

                flash("Login successful!")

                if user.get("role", "").lower() == "admin":
                    return redirect(url_for("admin_dashboard"))
                else:
                    return redirect(url_for("home"))
            
            else:
                errors["password"] = "Incorrect password."
        else:
            errors["email"] = "No account found with that email/username."
    
    return render_template("login.html", form_data=form_data, errors=errors)


# -------------------------
# Interests after registration
# -------------------------
@app.route("/interests", methods=["GET", "POST"])
def select_interests():
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT genre_id, genre_name FROM genres")
    genres = cursor.fetchall()

    if request.method == "POST":
        selected_genres = request.form.getlist("interests")
        if len(selected_genres) < 5:
            flash("Please select at least 5 genres.")
            return render_template("interest.html", genres=genres)

        # Save selected interests in user_genres table
        for gid in selected_genres:
            cursor.execute(
                "INSERT IGNORE INTO user_genres (user_id, genre_id) VALUES (%s, %s)",
                (session["user_id"], gid)
            )

        conn.commit()
        conn.close()

        flash("Interests saved successfully!")
        return redirect(url_for("home"))

    conn.close()
    return render_template("interest.html", genres=genres)


# -------------------------
# Admin dashboard 
# -------------------------
@app.route("/admin_dashboard")
def admin_dashboard():
    if session.get("role", "").lower() != "admin":
        flash("Access denied. Admins only.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch counts
    cursor.execute("SELECT COUNT(*) AS total_books FROM books")
    total_books = cursor.fetchone()["total_books"]

    cursor.execute("SELECT COUNT(*) AS total_authors FROM authors")
    total_authors = cursor.fetchone()["total_authors"]

    cursor.execute("SELECT COUNT(*) AS total_users FROM users")
    total_users = cursor.fetchone()["total_users"]

    cursor.execute("SELECT COUNT(*) AS total_genres FROM genres")
    total_genres = cursor.fetchone()["total_genres"]

    # Fetch details for each tab
    cursor.execute("""
        SELECT b.book_id, b.title, a.name AS author, b.published_year, b.language
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
    """)
    books = cursor.fetchall()

    cursor.execute("SELECT * FROM authors")
    authors = cursor.fetchall()

    cursor.execute("SELECT * FROM users")
    users = cursor.fetchall()

    cursor.execute("SELECT * FROM genres")
    genres = cursor.fetchall()

    cursor.execute("SELECT * FROM series")
    series = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "admin_dashboard.html",
        total_books=total_books,
        total_authors=total_authors,
        total_users=total_users,
        total_genres=total_genres,
        books=books,
        authors=authors,
        users=users,
        genres=genres,
        series=series
    )


#add admin book
@app.route("/admin/books/add", methods=["GET", "POST"])
def admin_add_book():
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch authors
    cursor.execute("SELECT author_id, name FROM authors")
    authors = cursor.fetchall()

    # Fetch series
    cursor.execute("SELECT series_id, name FROM series ORDER BY name")
    series = cursor.fetchall()

    # ✅ Fetch genres (NEW)
    cursor.execute("SELECT genre_id, genre_name FROM genres ORDER BY genre_name")
    genres = cursor.fetchall()

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        author_id = request.form.get("author_id")
        series_id = request.form.get("series_id") or None
        published_year = request.form.get("published_year")
        language = request.form.get("language")
        description = request.form.get("description")
        description = description.replace('\r\n', '\n')
        isbn = request.form.get("isbn")
        cover_image_url = request.form.get("cover_image_url")

        # ✅ GET GENRES LIST
        selected_genres = request.form.getlist("genres")

        try:
            # ✅ FIXED INSERT QUERY
            cursor.execute("""
                INSERT INTO books 
                (title, author_id, series_id, published_year, language, description, isbn, cover_image_url)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (title, author_id, series_id, published_year, language, description, isbn, cover_image_url))

            book_id = cursor.lastrowid

            # ✅ INSERT INTO book_genres
            for genre_id in selected_genres:
                cursor.execute("""
                    INSERT INTO book_genres (book_id, genre_id)
                    VALUES (%s, %s)
                """, (book_id, genre_id))

            conn.commit()

            flash("Book added successfully!", "success")
            return redirect(url_for("admin_dashboard"))

        except Exception as e:
            conn.rollback()
            flash(f"Error: {str(e)}", "danger")

    cursor.close()
    conn.close()

    return render_template(
        "admin_add_book.html",
        authors=authors,
        series=series,
        genres=genres   # ✅ PASS GENRES
    )

#books edit   
@app.route("/admin/books/edit/<int:book_id>", methods=["GET", "POST"])
def edit_book(book_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # ---------------- POST ----------------
    if request.method == "POST":
        title = request.form.get("title")
        language = request.form.get("language")
        year = request.form.get("published_year")
        author_id = request.form.get("author_id")
        series_id = request.form.get("series_id") or None
        description = request.form.get("description")
        isbn = request.form.get("isbn")
        # cover = request.form.get("cover_image_url")
        file = request.files.get("cover_image")

        if file and file.filename != "":
            filename = secure_filename(file.filename)

            upload_folder = os.path.join("static", "uploads")
            os.makedirs(upload_folder, exist_ok=True)

            file.save(os.path.join(upload_folder, filename))

            cover = f"/static/uploads/{filename}"
        else:
            cover = request.form.get("existing_cover")

        # ✅ UPDATE ALL FIELDS
        cursor.execute("""
            UPDATE books
            SET title=%s, language=%s, published_year=%s,
                author_id=%s, series_id=%s,
                description=%s, isbn=%s, cover_image_url=%s
            WHERE book_id=%s
        """, (title, language, year, author_id, series_id,
              description, isbn, cover, book_id))

        # ✅ UPDATE GENRES
        selected_genres = request.form.getlist("genres")

        cursor.execute("DELETE FROM book_genres WHERE book_id=%s", (book_id,))

        for genre_id in selected_genres:
            cursor.execute("""
                INSERT INTO book_genres (book_id, genre_id)
                VALUES (%s, %s)
            """, (book_id, genre_id))

        conn.commit()
        cursor.close()
        conn.close()

        flash("Book updated successfully.")
        return redirect(url_for("admin_dashboard"))

    # ---------------- GET ----------------
    cursor.execute("SELECT * FROM books WHERE book_id=%s", (book_id,))
    book = cursor.fetchone()

    cursor.execute("SELECT author_id, name FROM authors")
    authors = cursor.fetchall()

    cursor.execute("SELECT series_id, name FROM series")
    series = cursor.fetchall()

    cursor.execute("SELECT genre_id, genre_name FROM genres ORDER BY genre_name")
    genres = cursor.fetchall()

    cursor.execute("SELECT genre_id FROM book_genres WHERE book_id=%s", (book_id,))
    selected_genres = [str(row["genre_id"]) for row in cursor.fetchall()]

    cursor.close()
    conn.close()

    return render_template(
        "admin_edit_book.html",
        book=book,
        authors=authors,
        series=series,
        genres=genres,
        selected_genres=selected_genres
    )

#books delete
@app.route("/admin/books/delete/<int:book_id>", methods=["POST"])
def delete_book(book_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # 1️⃣ Delete from child table first
        cursor.execute("DELETE FROM book_genres WHERE book_id=%s", (book_id,))

        # 2️⃣ Then delete from parent table
        cursor.execute("DELETE FROM books WHERE book_id=%s", (book_id,))

        conn.commit()
        flash("Book deleted successfully.")

    except Exception as e:
        conn.rollback()
        flash("Error deleting book.")

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("admin_dashboard"))


#admin add new author
@app.route("/admin/authors/add", methods=["GET", "POST"])
def admin_add_author():
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        name = request.form["name"].strip()
        gender = request.form.get("gender") or None
        # biography = request.form.get("biography") or None
        biography = request.form.get("biography")
        if biography:
            biography = biography.replace('\r\n', '\n')

        date_of_birth = request.form["date_of_birth"]
        date_of_death = request.form.get("date_of_death") or None
        profile_image_url = request.form.get("profile_image_url") or None

        # Check duplicate author
        cursor.execute(
            "SELECT author_id FROM authors WHERE LOWER(name) = LOWER(%s)",
            (name,)
        )
        if cursor.fetchone():
            flash("Author already exists!", "warning")
        else:
            cursor.execute("""
                INSERT INTO authors 
                (name, gender, biography, date_of_birth, date_of_death, profile_image_url)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (name, gender, biography, date_of_birth, date_of_death, profile_image_url))

            conn.commit()

            flash("Author added successfully!", "success")
            
            cursor.close()
            conn.close()
            
            return redirect(url_for("admin_dashboard"))

    cursor.close()
    conn.close()
    return render_template("admin_add_author.html")

# DELETE AUTHOR
@app.route("/admin/authors/delete/<int:author_id>", methods=["POST"])
def delete_author(author_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # 1️⃣ Remove author reference from books
        cursor.execute(
            "UPDATE books SET author_id=NULL WHERE author_id=%s",
            (author_id,)
        )

        # 2️⃣ Delete author
        cursor.execute(
            "DELETE FROM authors WHERE author_id=%s",
            (author_id,)
        )

        conn.commit()
        flash("Author deleted successfully.")

    except Exception:
        conn.rollback()
        flash("Error deleting author.")

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("admin_dashboard"))

#edit author

@app.route("/admin/authors/edit/<int:author_id>", methods=["GET", "POST"])
def edit_author(author_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        name = request.form["name"]
        dob = request.form.get("date_of_birth") or None
        dod = request.form.get("date_of_death") or None
        gender = request.form.get("gender") or None
        biography = request.form.get("biography") or None

        # Website logic (dropdown + input)
        website_option = request.form.get("website_option")
        if website_option == "none":
            website = None
        else:
            website = request.form.get("website") or None
        
         # Image upload
        file = request.files.get("profile_image")

        if file and file.filename != "":
            filename = secure_filename(file.filename)

            upload_folder = os.path.join("static", "uploads")
            os.makedirs(upload_folder, exist_ok=True)

            file.save(os.path.join(upload_folder, filename))
            profile_image = f"/static/uploads/{filename}"
        else:
            profile_image = request.form.get("existing_image")

        try:
            cursor.execute("""
                UPDATE authors
                SET name=%s, gender=%s, biography=%s, 
                    date_of_birth=%s, date_of_death=%s,
                    profile_image_url=%s, website=%s
                WHERE author_id=%s
            """, (name, gender, biography, dob, dod, profile_image, website, author_id))

            conn.commit()
            flash("Author updated successfully.")
            return redirect(url_for("admin_dashboard"))

        except Exception as e:
            conn.rollback()
            print("ERROR:", e)
            flash("Error updating author.")

    # GET request → fetch author
    cursor.execute("SELECT * FROM authors WHERE author_id=%s", (author_id,))
    author = cursor.fetchone()

    cursor.close()
    conn.close()

    return render_template("edit_author.html", author=author)

#admin add new genre
@app.route("/admin/genres/add", methods=["GET", "POST"])
def admin_add_genre():
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        genre_name = request.form["genre_name"].strip()

        # Duplicate check
        cursor.execute(
            "SELECT genre_id FROM genres WHERE LOWER(genre_name) = LOWER(%s)",
            (genre_name,)
        )
        if cursor.fetchone():
            flash("Genre already exists!", "warning")
        else:
            cursor.execute(
                "INSERT INTO genres (genre_name) VALUES (%s)",
                (genre_name,)
            )
            conn.commit()
            flash("Genre added successfully!", "success")
            cursor.close()
            conn.close()
            return redirect(url_for("admin_dashboard"))

    cursor.close()
    conn.close()
    return render_template("admin_add_genre.html")

# edit genre
@app.route("/admin/genres/edit/<int:genre_id>", methods=["GET", "POST"])
def edit_genre(genre_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        new_name = request.form.get("genre_name").strip()

        try:
            # 🔍 check if same name already exists
            cursor.execute("SELECT * FROM genres WHERE genre_name=%s", (new_name,))
            existing = cursor.fetchone()

            if existing:
                existing_id = existing["genre_id"]

                # ⚠️ if same record, do nothing
                if existing_id == genre_id:
                    flash("No changes made.")
                else:
                    # 🔥 MERGE LOGIC

                    # 1️⃣ move book_genres
                    cursor.execute("""
                        UPDATE book_genres 
                        SET genre_id=%s 
                        WHERE genre_id=%s
                    """, (existing_id, genre_id))

                    # 2️⃣ move user_genres
                    cursor.execute("""
                        UPDATE user_genres 
                        SET genre_id=%s 
                        WHERE genre_id=%s
                    """, (existing_id, genre_id))

                    # 3️⃣ delete old genre
                    cursor.execute("DELETE FROM genres WHERE genre_id=%s", (genre_id,))

                    conn.commit()
                    flash("Genre merged successfully.")

            else:
                # ✅ normal update
                cursor.execute("""
                    UPDATE genres 
                    SET genre_name=%s 
                    WHERE genre_id=%s
                """, (new_name, genre_id))

                conn.commit()
                flash("Genre updated successfully.")

            return redirect(url_for("admin_dashboard"))

        except Exception as e:
            conn.rollback()
            print("ERROR:", e)
            flash("Error updating genre.")

    # GET request
    cursor.execute("SELECT * FROM genres WHERE genre_id=%s", (genre_id,))
    genre = cursor.fetchone()

    cursor.close()
    conn.close()

    return render_template("edit_genre.html", genre=genre)

# delete genre
@app.route("/admin/genres/delete/<int:genre_id>", methods=["POST"])
def delete_genre(genre_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # 1️⃣ Remove genre from book_genres
        cursor.execute(
            "DELETE FROM book_genres WHERE genre_id=%s",
            (genre_id,)
        )

        # 2️⃣ Remove genre from user_genres (IMPORTANT)
        cursor.execute(
            "DELETE FROM user_genres WHERE genre_id=%s",
            (genre_id,)
        )

        # 3️⃣ Delete genre
        cursor.execute(
            "DELETE FROM genres WHERE genre_id=%s",
            (genre_id,)
        )

        conn.commit()
        flash("Genre deleted successfully.")

    except Exception as e:
        conn.rollback()
        print("DELETE GENRE ERROR:", e)   # 🔥 for debugging
        flash("Error deleting genre.")

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("admin_dashboard"))


#admin add new series

@app.route("/admin/series/add", methods=["GET", "POST"])
def admin_add_series():
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        name = request.form["name"].strip()
        description = request.form["description"].strip()

        # Duplicate check
        cursor.execute(
            "SELECT series_id FROM series WHERE LOWER(name) = LOWER(%s)",
            (name,)
        )
        if cursor.fetchone():
            flash("Series already exists!", "warning")
        else:
            cursor.execute(
                "INSERT INTO series (name, description) VALUES (%s, %s)",
                (name, description)
            )
            conn.commit()
            flash("Series added successfully!", "success")
            cursor.close()
            conn.close()
            return redirect(url_for("admin_dashboard"))

    cursor.close()
    conn.close()
    return render_template("admin_add_series.html")


# edit series
@app.route("/admin/series/edit/<int:series_id>", methods=["GET", "POST"])
def edit_series(series_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch series
    cursor.execute("SELECT * FROM series WHERE series_id = %s", (series_id,))
    series = cursor.fetchone()

    if not series:
        flash("Series not found.", "danger")
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":
        name = request.form["name"].strip()
        description = request.form["description"].strip()

        # Check duplicate name (except itself)
        cursor.execute("""
            SELECT series_id FROM series
            WHERE LOWER(name) = LOWER(%s)
            AND series_id != %s
        """, (name, series_id))

        if cursor.fetchone():
            flash("Series name already exists!", "warning")
        else:
            cursor.execute("""
                UPDATE series
                SET name = %s, description = %s
                WHERE series_id = %s
            """, (name, description, series_id))
            conn.commit()
            flash("Series updated successfully!", "success")
            return redirect(url_for("admin_dashboard"))

    cursor.close()
    conn.close()
    return render_template("edit_series.html", series=series)

#delete series
@app.route("/admin/series/delete/<int:series_id>")
def delete_series(series_id):
    if session.get("role", "").lower() != "admin":
        flash("Access denied.", "danger")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("DELETE FROM series WHERE series_id = %s", (series_id,))
        conn.commit()
        flash("Series deleted successfully!", "success")
    except:
        conn.rollback()
        flash("Cannot delete series. It may be linked to books.", "danger")

    cursor.close()
    conn.close()
    return redirect(url_for("admin_dashboard"))


# -------------------------
# Reader side
# -------------------------

# Home page
@app.route("/home")
def home():
    if "user_id" in session:
        return render_template("home.html", 
                                active_page='home',
                                user=session.get("username"))
    else:
        flash("Please log in first.")
        return redirect(url_for("login"))


# Scan a book cover (OCR) - called from the home page via fetch()
@app.route("/api/scan_cover", methods=["POST"])
def scan_cover():
    if "user_id" not in session:
        return jsonify(error="Please log in first."), 401

    file = request.files.get("cover_image")
    ext = ""
    if file and file.filename and "." in file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower()

    if not file or ext not in ALLOWED_IMAGE_EXT:
        return jsonify(error="Please upload a PNG, JPG or WEBP image."), 400

    try:
        # Image is read straight from memory - nothing is saved to disk
        ocr_text = extract_text(file.stream)

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        matches = find_matching_books(cursor, ocr_text)
        cursor.close()
        conn.close()
    except Exception as e:
        print("OCR error:", e)
        return jsonify(error="Could not read that image. Try a clearer, well-lit photo."), 500

    return jsonify(
        ocr_text=ocr_text,
        matches=[
            {
                "book_id": m["book_id"],
                "title": m["title"],
                "author": m["author"],
                "cover_image_url": m["cover_image_url"],
                "score": m["score"],
                "url": url_for("book_details", book_id=m["book_id"]),
            }
            for m in matches
        ],
    )



# Books listing & search
@app.route("/books")
def view_books():
    search_query = request.args.get("q", "").strip()
    # year = request.args.get("year")
    year_range = request.args.get("year_range")
    language = request.args.get("language")
    genres = request.args.getlist("genres")
    rating = request.args.get("rating")
    sort = request.args.get("sort")
    author_gender = request.args.get("author_gender")
    # year_from = request.args.get("year_from")
    # year_to = request.args.get("year_to")

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Save search history
    if "user_id" in session and search_query:
        cursor.execute(
            "INSERT INTO user_search_history (user_id, search_query) VALUES (%s, %s)",
            (session["user_id"], search_query)
        )
        conn.commit()

    query = """
        SELECT 
            b.book_id,
            b.title,
            a.name AS author,
            s.name AS series,
            b.published_year,
            b.cover_image_url,
            b.language,
            b.description,
            ROUND(AVG(r.ratings),1) AS avg_rating,
            GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN series s ON b.series_id = s.series_id
        LEFT JOIN book_genres bg ON b.book_id = bg.book_id
        LEFT JOIN genres g ON bg.genre_id = g.genre_id
        LEFT JOIN reviews r ON b.book_id = r.book_id
        WHERE 1=1
    """

    params = []

    # 🔍 SEARCH + SOUNDEX
    if search_query:
        query += """
            AND (
                b.title LIKE %s OR
                a.name LIKE %s OR
                s.name LIKE %s OR
                b.language LIKE %s OR
                b.description LIKE %s OR
                SOUNDEX(b.title) = SOUNDEX(%s) OR
                SOUNDEX(a.name) = SOUNDEX(%s) OR
                SOUNDEX(g.genre_name) = SOUNDEX(%s)
            )
        """
        like = f"%{search_query}%"
        params.extend([
            like, like, like, like, like,
            search_query, search_query, search_query
        ])

    # Year filter
    # if year:
    #     query += " AND b.published_year = %s"
    #     params.append(year)
    # if year_from and year_to:
    #     try:
    #         year_from = int(year_from)
    #         year_to = int(year_to)

    #         if year_from > year_to:
    #             flash("Published year 'From' cannot be greater than 'To'.", "warning")
    #         else:
    #             base_query += " AND b.published_year BETWEEN %s AND %s"
    #             params.extend([year_from, year_to])

    #     except ValueError:
    #         pass  # ignore invalid input safely

    # elif year_from:
    #     query += " AND b.published_year >= %s"
    #     params.append(int(year_from))

    # elif year_to:
    #     query += " AND b.published_year <= %s"
    #     params.append(int(year_to))

    if year_range:
        start, end = map(int, year_range.split("-"))

        query += " AND b.published_year BETWEEN %s AND %s"
        params.extend([end, start])  # smaller first

    #  Language filter
    if language:
        query += " AND b.language = %s"
        params.append(language)

    # Genre filter (multi-select)
    if genres:
        placeholders = ",".join(["%s"] * len(genres))
        query += f" AND g.genre_name IN ({placeholders})"
        params.extend(genres)
    
    # gender of author
    if author_gender:
        query += " AND a.gender = %s"
        params.append(author_gender)

    # GROUP BY always required because of AVG()
    query += " GROUP BY b.book_id"

    # Rating filter
    if rating:
        query += " HAVING AVG(r.ratings) >= %s"
        params.append(rating)

    # Sorting
    if sort == "rating_desc":
        query += " ORDER BY avg_rating DESC"
    elif sort == "year_desc":
        query += " ORDER BY b.published_year DESC"
    elif sort == "year_asc":
        query += " ORDER BY b.published_year ASC"
    else:
        query += " ORDER BY b.title ASC"

    cursor.execute(query, params)
    books = cursor.fetchall()

    # 🔮 Suggestion logic (unchanged)
    suggestion = None
    if search_query:
        candidate_strings = set()

        cursor.execute("SELECT DISTINCT name FROM authors")
        candidate_strings.update(row["name"] for row in cursor.fetchall())

        cursor.execute("SELECT DISTINCT title FROM books")
        candidate_strings.update(row["title"] for row in cursor.fetchall())

        cursor.execute("SELECT DISTINCT genre_name FROM genres")
        candidate_strings.update(row["genre_name"] for row in cursor.fetchall())

        best_match = None
        best_score = 0
        for candidate in candidate_strings:
            score = similarity(search_query, candidate)
            if score > best_score:
                best_score = score
                best_match = candidate

        if best_score >= 0.65 and search_query.lower() != best_match.lower():
            suggestion = best_match

    # Auto-correct search if no results found
    if not books and suggestion:
        search_query = suggestion

        # Rebuild params for corrected search
        params = []
        like = f"%{search_query}%"

        params.extend([
            like, like, like, like, like,
            search_query, search_query, search_query
        ])

        cursor.execute(query, params)
        books = cursor.fetchall()



    # All genres for filter UI
    cursor.execute("SELECT genre_name FROM genres ORDER BY genre_name")
    all_genres = [row["genre_name"] for row in cursor.fetchall()]
    
    cursor.execute("""
        SELECT MIN(published_year) AS min_year, MAX(published_year) AS max_year
        FROM books
        WHERE published_year IS NOT NULL
    """)
    year_data = cursor.fetchone()

    min_year = year_data["min_year"] or 1900
    max_year = year_data["max_year"] or 2025

    year_ranges = []

    step = 5
    current = max_year

    while current >= min_year:
        start = current
        end = current - step + 1

        if end < min_year:
            end = min_year

        year_ranges.append({
            "label": f"{start} - {end}",
            "value": f"{start}-{end}"
        })

        current -= step

    cursor.close()
    conn.close()

    return render_template(
        "view_books.html",
        active_page='books',
        books=books,
        search_query=search_query,
        suggestion=suggestion,
        all_genres=all_genres,
        year_ranges=year_ranges
    )

# @app.route("/books")
# def view_books():
#     search_query = request.args.get("q", "").strip()
#     year = request.args.get("year")
#     language = request.args.get("language")
#     genres = request.args.getlist("genres")
#     rating = request.args.get("rating")
#     sort = request.args.get("sort")

#     conn = get_db_connection()
#     cursor = conn.cursor(dictionary=True)

#     # Save search history
#     if "user_id" in session and search_query:
#         cursor.execute(
#             "INSERT INTO user_search_history (user_id, search_query) VALUES (%s, %s)",
#             (session["user_id"], search_query)
#         )
#         conn.commit()

#     base_query = """
#         SELECT 
#             b.book_id, 
#             b.title, 
#             a.name AS author, 
#             s.name AS series,
#             b.published_year, 
#             b.cover_image_url, 
#             b.language, 
#             b.description,
#             ROUND(AVG(r.ratings),1) AS avg_rating,
#             GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres
#         FROM books b
#         LEFT JOIN authors a ON b.author_id = a.author_id
#         LEFT JOIN series s ON b.series_id = s.series_id
#         LEFT JOIN book_genres bg ON b.book_id = bg.book_id
#         LEFT JOIN genres g ON bg.genre_id = g.genre_id
#         LEFT JOIN reviews r ON b.book_id = r.book_id
#         WHERE 1=1
#     """

#     params = []
#     if search_query:
#         base_query += """
#             WHERE 
#                 b.title LIKE %s OR 
#                 a.name LIKE %s OR 
#                 s.name LIKE %s OR 
#                 b.language LIKE %s OR 
#                 b.description LIKE %s OR
#                 SOUNDEX(b.title) = SOUNDEX(%s) OR
#                 SOUNDEX(a.name) = SOUNDEX(%s) OR
#                 SOUNDEX(g.genre_name) = SOUNDEX(%s)
#         """
#         like = f"%{search_query}%"
#         params.extend = ([
#             like,   # title LIKE
#             like,   # author LIKE
#             like,   # series LIKE
#             like,   # language LIKE
#             like,   # description LIKE
#             search_query,   # SOUNDEX(title)
#             search_query,   # SOUNDEX(author)
#             search_query    # SOUNDEX(genre)
#         ])

#     # year filter
#     if year:
#         base_query += " AND b.published_year = %s"
#         params.append(year)

#     # Language filter
#     if language:
#         base_query += " AND b.language = %s"
#         params.append(language)

#     # Genre (multi-select)
#     if genres:
#         placeholders = ",".join(["%s"] * len(genres))
#         base_query += f" AND g.genre_name IN ({placeholders})"
#         params.extend(genres)

#     # Minimum rating
#     if rating:
#         base_query += " HAVING AVG(r.ratings) >= %s"
#         params.append(rating)
#     else:
#         base_query += " GROUP BY b.book_id"

#     # Sorting
#     if sort == "rating_desc":
#         base_query += " ORDER BY avg_rating DESC"
#     elif sort == "year_desc":
#         base_query += " ORDER BY b.published_year DESC"
#     elif sort == "year_asc":
#         base_query += " ORDER BY b.published_year ASC"
#     else:
#         base_query += " ORDER BY b.title ASC"



#     # base_query += """
#     #     GROUP BY b.book_id
#     #     ORDER BY b.title
#     # """

#     # main search
#     cursor.execute(base_query, params)
#     books = cursor.fetchall()

#     # suggestion logic
#     suggestion = None

#     if search_query:
#         candidate_strings = set()

#         # fetch possible meaningful values
#         cursor.execute("SELECT DISTINCT name FROM authors")
#         candidate_strings.update(row["name"] for row in cursor.fetchall())

#         cursor.execute("SELECT DISTINCT title FROM books")
#         candidate_strings.update(row["title"] for row in cursor.fetchall())

#         cursor.execute("SELECT DISTINCT genre_name FROM genres")
#         candidate_strings.update(row["genre_name"] for row in cursor.fetchall())

#         best_match = None
#         best_score = 0

#         for candidate in candidate_strings:
#             score = similarity(search_query, candidate)
#             if score > best_score:
#                 best_score = score
#                 best_match = candidate

#         # threshold prevents junk like "rnc"
#         if best_score >= 0.65 and search_query.lower().strip() != best_match.lower().strip():
#             suggestion = best_match

#     # All genres for filter UI
#     cursor.execute("SELECT genre_name FROM genres ORDER BY genre_name")
#     all_genres = [row["genre_name"] for row in cursor.fetchall()]

#     cursor.close()
#     conn.close()

#     return render_template(
#         "view_books.html", 
#         books=books, 
#         search_query=search_query, 
#         suggestion=suggestion,
#         all_genres=all_genres
#     )


# ReadNext book summaries (v3-full: includes the ending in the detailed version).
def fetch_book_summary(cursor, book_id):
    cursor.execute("""
        SELECT short_summary, detailed_summary
        FROM book_summaries
        WHERE book_id = %s AND source = 'pdf' AND prompt_version = 'v3-full'
          AND CHAR_LENGTH(TRIM(short_summary)) > 0
          AND CHAR_LENGTH(TRIM(detailed_summary)) > 0
    """, (book_id,))
    return cursor.fetchone()


# Book detail
@app.route("/book/<int:book_id>")
def book_details(book_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # --- Book details ---
    cursor.execute("""
        SELECT b.book_id, b.author_id, b.title, b.book_type, a.name AS author, s.name AS series,
               b.published_year, b.cover_image_url, b.language, b.description,b.buy_link,b.playlist_link,b.page_count,
               GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN series s ON b.series_id = s.series_id
        LEFT JOIN book_genres bg ON b.book_id = bg.book_id
        LEFT JOIN genres g ON bg.genre_id = g.genre_id
        WHERE b.book_id = %s
        GROUP BY b.book_id
    """, (book_id,))
    book = cursor.fetchone()

    if not book:
        cursor.close()
        conn.close()
        flash("Book not found.", "error")
        return redirect(url_for("view_books"))

    # --- Save book view (Continue Browsing) ---
    if "user_id" in session:
        cursor.execute("""
            INSERT INTO user_book_views (user_id, book_id)
            VALUES (%s, %s)
        """, (session["user_id"], book_id))
        conn.commit()  # ✅ REQUIRED

    # --- Shelves ---
    shelves = []
    if "user_id" in session:
        cursor.execute("""
            SELECT shelf_id, name
            FROM shelves
            WHERE user_id = %s
            ORDER BY is_default DESC, name
        """, (session["user_id"],))
        shelves = cursor.fetchall()

    # --- Average rating & count ---
    cursor.execute("""
        SELECT AVG(ratings) AS avg_rating, COUNT(*) AS total_reviews
        FROM reviews
        WHERE book_id = %s AND ratings IS NOT NULL
    """, (book_id,))
    rating_info = cursor.fetchone()

    avg_rating = round(rating_info["avg_rating"], 1) if rating_info["avg_rating"] else 0.0
    total_reviews = rating_info["total_reviews"]

    # --- All reviews ---
    cursor.execute("""
        SELECT r.review_id, r.ratings, r.review_text, r.review_date, u.username
        FROM reviews r
        JOIN users u ON r.user_id = u.user_id
        WHERE r.book_id = %s
        ORDER BY r.review_date DESC
    """, (book_id,))
    reviews = cursor.fetchall()
    sentiment_counts = add_sentiment(reviews)
    print("sentiment_counts=",sentiment_counts)
    
    # --- Current user's review ---
    user_review = None
    if "user_id" in session:
        cursor.execute("""
            SELECT ratings, review_text
            FROM reviews
            WHERE user_id = %s AND book_id = %s
        """, (session["user_id"], book_id))
        user_review = cursor.fetchone()

    book["cover_image_url"] = (book["cover_image_url"] or "").strip() or None

    # --- Series books (only if book belongs to a real series, not the 'Standalone' catch-all) ---
    series_books = []
    # Fetch the series_id and check it's not the 'Standalone' series (name = 'Standalone')
    cursor.execute("""
        SELECT b.series_id, s.name AS series_name
        FROM books b
        LEFT JOIN series s ON b.series_id = s.series_id
        WHERE b.book_id = %s
    """, (book_id,))
    series_info = cursor.fetchone()
    book_series_id = series_info["series_id"] if series_info else None
    series_name = series_info["series_name"] if series_info else None

    if book_series_id and series_name and series_name.lower() != "standalone":
        cursor.execute("""
            SELECT b.book_id, b.title, b.cover_image_url, b.published_year,
                   b.series_order
            FROM books b
            WHERE b.series_id = %s
            ORDER BY b.series_order ASC, b.published_year ASC
        """, (book_series_id,))
        series_books = cursor.fetchall()

    

    # --- Similar Books (based on shared genres, ranked by overlap count) ---
    # Exclude books from the same series if the current book belongs to one
    series_exclude_clause = ""
    series_exclude_params = []
    if book_series_id and series_name and series_name.lower() != "standalone":
        series_exclude_clause = "AND (b.series_id IS NULL OR b.series_id != %s)"
        series_exclude_params = [book_series_id]

    cursor.execute(f"""
        SELECT DISTINCT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COUNT(bg.genre_id) AS shared_genres
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        JOIN book_genres bg ON b.book_id = bg.book_id
        WHERE bg.genre_id IN (
            SELECT bg2.genre_id
            FROM book_genres bg2
            WHERE bg2.book_id = %s
        )
        AND b.book_id != %s
        {series_exclude_clause}
        GROUP BY b.book_id, b.title, a.name, b.cover_image_url
        ORDER BY shared_genres DESC
        LIMIT 6
    """, (book_id, book_id, *series_exclude_params))

    similar_books = cursor.fetchall()

    # Fallback: if no genre matches found, show other books by the same author (excluding same series)
    if not similar_books:
        cursor.execute(f"""
            SELECT b.book_id, b.title, a.name AS author, b.cover_image_url
            FROM books b
            LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE b.author_id = %s
            AND b.book_id != %s
            {series_exclude_clause}
            LIMIT 6
        """, (book["author_id"], book_id, *series_exclude_params))

        similar_books = cursor.fetchall()

    # --- More by this author (excluding books in the same series) ---
    more_by_author = []
    if book["author_id"]:
        if book_series_id and series_name and series_name.lower() != "standalone":
            # Exclude books that belong to the same series
            cursor.execute("""
                SELECT b.book_id, b.title, b.cover_image_url, b.published_year
                FROM books b
                WHERE b.author_id = %s
                AND b.book_id != %s
                AND (b.series_id IS NULL OR b.series_id != %s)
                ORDER BY b.published_year DESC
                LIMIT 6
            """, (book["author_id"], book_id, book_series_id))
        else:
            # Book is standalone or has no series — exclude only the current book
            cursor.execute("""
                SELECT b.book_id, b.title, b.cover_image_url, b.published_year
                FROM books b
                WHERE b.author_id = %s
                AND b.book_id != %s
                ORDER BY b.published_year DESC
                LIMIT 6
            """, (book["author_id"], book_id))

        more_by_author = cursor.fetchall()

    # --- Optional PDF linked to this book ---
    cursor.execute("""
        SELECT pdf_id, pdf_title, drive_file_id, drive_url
        FROM book_pdfs
        WHERE book_id = %s
        LIMIT 1
    """, (book_id,))
    book_pdf = cursor.fetchone()

    summary = fetch_book_summary(cursor, book_id) if book_pdf else None

    cursor.close()
    conn.close()

    return render_template(
        "book_details.html",
        book=book,
        book_pdf=book_pdf,
        summary=summary,
        shelves=shelves,
        avg_rating=avg_rating,
        total_reviews=total_reviews,
        reviews=reviews,
        sentiment_counts=sentiment_counts,
        user_review=user_review,
        series_books=series_books,
        similar_books=similar_books,
        more_by_author=more_by_author
    )



# PDF Reader
@app.route("/read/<int:book_id>")
def read_pdf(book_id):
    if "user_id" not in session:
        flash("Please log in to read books.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # Get book details and author
        cursor.execute("""
            SELECT b.book_id, b.title, b.book_type, b.page_count,
                   a.name AS author
            FROM books b
            LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE b.book_id = %s
        """, (book_id,))
        book = cursor.fetchone()

        if not book:
            flash("Book not found.", "error")
            return redirect(url_for("view_books"))

        # Get the PDF associated with this book
        cursor.execute("""
            SELECT pdf_id, pdf_title, drive_file_id, drive_url
            FROM book_pdfs
            WHERE book_id = %s
            LIMIT 1
        """, (book_id,))
        book_pdf = cursor.fetchone()

        if not book_pdf:
            flash("PDF is not available for this book.", "error")
            return redirect(url_for("book_details", book_id=book_id))

        # Get the logged-in user's saved reading progress
        cursor.execute("""
            SELECT current_page, total_pages
            FROM reading_progress
            WHERE user_id = %s AND book_id = %s
        """, (session["user_id"], book_id))
        progress = cursor.fetchone()

        initial_page = max(
            1, int(progress["current_page"])
        ) if progress and progress["current_page"] is not None else 1

        # Use the Drive download URL as the PDF source.
        # This may require a different hosting method if PDF.js
        # is blocked by Google Drive CORS or permissions.
        pdf_url = url_for("serve_book_pdf", book_id=book_id)

        summary = fetch_book_summary(cursor, book_id)

        return render_template(
            "pdf_reader.html",
            book=book,
            summary=summary,
            pdf_url=pdf_url,
            initial_page=initial_page,
            progress_api_url=url_for(
                "save_pdf_reading_progress", book_id=book_id
            )
        )

    finally:
        cursor.close()
        conn.close()



# Serve PDF from Google Drive
@app.route("/pdf/<int:book_id>")
def serve_book_pdf(book_id):
    if "user_id" not in session:
        abort(401)

    # Look up the Drive file ID in the existing database.
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT drive_file_id, pdf_title
            FROM book_pdfs
            WHERE book_id = %s
            LIMIT 1
        """, (book_id,))
        book_pdf = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()

    if not book_pdf or not book_pdf.get("drive_file_id"):
        abort(404, description="PDF not found for this book.")

    # Load credentials kept outside the public website directory.
    credentials_path = os.environ.get(
        "GOOGLE_APPLICATION_CREDENTIALS"
    )

    if not credentials_path or not os.path.isfile(credentials_path):
        app.logger.error("Google Drive credentials file is not configured.")
        abort(500, description="PDF storage is not configured.")

    try:
        from google.oauth2.service_account import Credentials

        credentials = Credentials.from_service_account_file(
            credentials_path,
            scopes=["https://www.googleapis.com/auth/drive.readonly"]
        )

        drive_service = build(
            "drive",
            "v3",
            credentials=credentials,
            cache_discovery=False
        )

        # Request the actual file content, not the Drive preview webpage.
        drive_request = drive_service.files().get_media(
            fileId=book_pdf["drive_file_id"]
        )

        pdf_buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(pdf_buffer, drive_request)

        done = False
        while not done:
            _, done = downloader.next_chunk()

        pdf_buffer.seek(0)

        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            download_name="book.pdf",
            as_attachment=False,
            conditional=True
        )

    except HttpError as error:
        app.logger.exception("Google Drive could not provide the PDF.")

        if error.resp.status == 404:
            abort(404, description="PDF not found in Google Drive.")
        if error.resp.status in (401, 403):
            abort(502, description=(
                "Google Drive denied access. Check the service account "
                "and the PDF sharing permissions."
            ))

        abort(502, description="Could not retrieve the PDF from Google Drive.")



@app.route("/book/<int:book_id>/review", methods=["POST"])
def add_review(book_id):
    if "user_id" not in session:
        flash("Please log in to review.", "error")
        return redirect(url_for("login"))

    user_id = session["user_id"]
    rating = request.form.get("rating")
    review_text = request.form.get("review_text", "").strip()

    if not rating or not rating.isdigit() or int(rating) not in range(1, 6):
        flash("Please select a valid rating (1–5 stars).", "error")
        return redirect(url_for("book_details", book_id=book_id))

    rating = int(rating)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # CORRECT COLUMN NAME: ratings (with s)
        cursor.execute("""
            INSERT INTO reviews (user_id, book_id, ratings, review_text)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE 
                ratings = VALUES(ratings),
                review_text = VALUES(review_text),
                review_date = CURRENT_TIMESTAMP
        """, (user_id, book_id, rating, review_text or None))

        conn.commit()
        flash("Thank you! Your review has been saved.", "success")

    except Exception as e:
        conn.rollback()
        # VERY IMPORTANT: Log the actual error
        print("Review save error:", str(e))  # This will appear in your terminal/console
        flash(f"Database error: {str(e)}", "error")

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("book_details", book_id=book_id))


@app.route("/add_to_shelf/<int:book_id>", methods=["POST"])
def add_to_shelf(book_id):
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))

    shelf_id = request.form.get("shelf_id")
    new_shelf_name = request.form.get("new_shelf_name", "").strip()

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # If user typed “Create New Shelf”
    if new_shelf_name:
        cursor.execute(
            "INSERT INTO shelves (user_id, name, is_default) VALUES (%s, %s, FALSE)",
            (session["user_id"], new_shelf_name)
        )
        conn.commit()
        shelf_id = cursor.lastrowid

    # Insert book into shelf
    # cursor.execute("""
    #     INSERT IGNORE INTO user_shelf_books (shelf_id, book_id)
    #     VALUES (%s, %s)
    # """, (shelf_id, book_id))
    # 🔥 Step 1: Get selected shelf name
    cursor.execute("""
        SELECT name FROM shelves WHERE shelf_id = %s
    """, (shelf_id,))
    selected_shelf = cursor.fetchone()

    default_shelves = ["Currently Reading", "Read", "Want To Read"]

    # 🔥 Step 2: If it's a default shelf → remove from all default shelves
    if selected_shelf and selected_shelf["name"] in default_shelves:
        cursor.execute("""
            SELECT shelf_id FROM shelves
            WHERE user_id = %s AND name IN (%s, %s, %s)
        """, (session["user_id"], *default_shelves))
    
        default_ids = [row["shelf_id"] for row in cursor.fetchall()]

        if default_ids:
            format_strings = ','.join(['%s'] * len(default_ids))
            cursor.execute(f"""
                DELETE FROM user_shelf_books
                WHERE shelf_id IN ({format_strings}) AND book_id = %s
            """, (*default_ids, book_id))

    # 🔥 Step 3: Insert into selected shelf
    cursor.execute("""
        INSERT INTO user_shelf_books (shelf_id, book_id)
        VALUES (%s, %s)
    """, (shelf_id, book_id))

    conn.commit()

    cursor.close()
    conn.close()
    # flash("Book added to your shelf!")
    # return redirect(url_for("book_details", book_id=book_id))
    return jsonify({
        "status": "success",
        "message": "Shelf updated",
        "shelf_id": shelf_id
    })


# Followers / Following management
# (original logic preserved; duplicates commented later)
@app.route('/followers')
def followers_page():
    current_user = session.get('user_id')
    if not current_user:
        flash("Please log in first!")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT f.follow_id, u.user_id, u.username, f.status
        FROM follows f
        JOIN users u ON f.follower_id = u.user_id
        WHERE f.following_id = %s
    """, (current_user,))

    followers = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('followers.html', followers=followers)


@app.route('/following')
def following_page():
    current_user = session.get('user_id')
    if not current_user:
        flash("Please log in first!")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT u.user_id, u.username, f.status
        FROM follows f
        JOIN users u ON f.following_id = u.user_id
        WHERE f.follower_id = %s AND f.status='accepted'
    """, (current_user,))
    following = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('following.html', following=following)


@app.route('/follow/<int:user_id>')
def follow_user(user_id):
    current_user = session.get('user_id')
    if not current_user:
        flash("Please log in first!")
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM follows WHERE follower_id=%s AND following_id=%s", (current_user, user_id))
    existing = cursor.fetchone()

    if existing:
        flash("Request already sent or you already follow this user.")
        conn.close()
        return redirect(url_for('users_list'))

    cursor.execute(
        "INSERT INTO follows (follower_id, following_id, status) VALUES (%s, %s, 'pending')",
        (current_user, user_id)
    )

    conn.commit()
    conn.close()
    flash("Follow request sent!")
    return redirect(url_for('users_list'))


@app.route('/accept_follow/<int:follow_id>')
def accept_follow(follow_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("UPDATE follows SET status='accepted' WHERE follow_id=%s", (follow_id,))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Follow request accepted!")
    return redirect(url_for('followers_page'))


@app.route('/reject_follow/<int:follow_id>')
def reject_follow(follow_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("UPDATE follows SET status='rejected' WHERE follow_id=%s", (follow_id,))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Follow request rejected.")
    return redirect(url_for('followers_page'))


@app.route('/unfollow/<int:user_id>')
def unfollow_user(user_id):
    current_user = session.get('user_id')
    if not current_user:
        flash("Please log in first!")
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("DELETE FROM follows WHERE follower_id=%s AND following_id=%s", (current_user, user_id))
    conn.commit()
    cursor.close()
    conn.close()
    flash("You unfollowed this user.")
    return redirect(url_for('following_page'))


@app.route('/follow_back/<int:user_id>')
def follow_back(user_id):
    current_user = session.get('user_id')
    if not current_user:
        flash("Please log in first!")
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("INSERT INTO follows (follower_id, following_id, status) VALUES (%s, %s, 'accepted')",
                   (current_user, user_id))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Followed back!")
    return redirect(url_for('followers_page'))


# -------------------------
# Profile routes (Option A)
# - /profile -> redirect to user profile (self)
# - /profile/<username> -> view any user's profile
# -------------------------
# @app.route("/profile")
# def profile_root():
#     if "user_id" not in session:
#         flash("Please log in first.")
#         return redirect(url_for("login"))
#     # redirect to user's username-specific profile
#     return redirect(url_for("profile_by_username", username=session["username"]))

# Profile management
@app.route('/profile/<username>')
def profile_by_username(username):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch user
    cursor.execute("""
        SELECT user_id, first_name, last_name, username, email, join_date, 
               bio, about_me, profile_image_url 
        FROM users WHERE username = %s
    """, (username,))
    user = cursor.fetchone()
    if not user:
        conn.close()
        flash("User not found.", "error")
        return redirect(url_for("home"))

    user_id = user["user_id"]

    # Follower / Following counts
    cursor.execute("SELECT COUNT(*) AS cnt FROM follows WHERE following_id = %s", (user_id,))
    followers_count = cursor.fetchone()["cnt"]
    cursor.execute("SELECT COUNT(*) AS cnt FROM follows WHERE follower_id = %s", (user_id,))
    following_count = cursor.fetchone()["cnt"]

    # Friends (accepted requests)
    cursor.execute("""
        SELECT DISTINCT u.user_id, u.username, u.first_name, u.last_name, u.profile_image_url
        FROM friend_requests fr
        JOIN users u ON (fr.requester_id = u.user_id AND fr.requestee_id = %s)
                     OR (fr.requestee_id = u.user_id AND fr.requester_id = %s)
        WHERE fr.status = 'accepted'
    """, (user_id, user_id))
    friends = cursor.fetchall()

    # === USER'S REVIEWS + RATINGS (from `reviews` table) ===
    cursor.execute("""
        SELECT 
            r.ratings,
            r.review_text,
            r.review_date,
            b.book_id,
            b.title,
            b.cover_image_url,
            a.name AS author
        FROM reviews r
        JOIN books b ON r.book_id = b.book_id
        LEFT JOIN authors a ON b.author_id = a.author_id
        WHERE r.user_id = %s
        ORDER BY r.review_date DESC
    """, (user_id,))
    reviews = cursor.fetchall()  # Now contains full review + rating

    # Followers list (for popup)
    cursor.execute("""
        SELECT u.user_id, u.username, u.first_name, u.last_name, u.profile_image_url
        FROM follows f
        JOIN users u ON f.follower_id = u.user_id
        WHERE f.following_id = %s
    """, (user_id,))
    followers = cursor.fetchall()

    # Following list
    cursor.execute("""
        SELECT u.user_id, u.username, u.first_name, u.last_name, u.profile_image_url
        FROM follows f
        JOIN users u ON f.following_id = u.user_id
        WHERE f.follower_id = %s
    """, (user_id,))
    following = cursor.fetchall()

    # User's library (recent 12 books)
    # cursor.execute("""
    #     SELECT DISTINCT b.book_id, b.title, b.cover_image_url
    #     FROM user_shelf_books usb
    #     JOIN shelves s ON usb.shelf_id = s.shelf_id
    #     JOIN books b ON usb.book_id = b.book_id
    #     WHERE s.user_id = %s
    #     LIMIT 12
    # """, (user_id,))
    # books = cursor.fetchall()

    # ===== USER'S SHELVES WITH BOOKS =====
    cursor.execute("""
        SELECT shelf_id, `name` 
        FROM shelves
        WHERE user_id = %s
        ORDER BY is_default DESC, `name`
    """, (user_id,))
    shelves = cursor.fetchall()

    # for shelf in shelves:
    #     cursor.execute("""
    #         SELECT 
    #             b.book_id, b.title, b.cover_image_url
    #         FROM user_shelf_books usb
    #         JOIN books b ON usb.book_id = b.book_id
    #         WHERE usb.shelf_id = %s
    #         ORDER BY usb.added_date DESC
    #     """, (shelf["shelf_id"],))
    #     shelf["books"] = cursor.fetchall()
    for shelf in shelves:
        if shelf["name"] == "Currently Reading":
            # For Currently Reading, also join reading_progress
            cursor.execute("""
                SELECT
                    b.book_id, b.title, b.cover_image_url, b.page_count,
                    a.name AS author_name,
                    COALESCE(rp.current_page, 0) AS current_page,
                    COALESCE(rp.total_pages, b.page_count, 0) AS total_pages,
                    rp.start_date,
                    rp.notes
                FROM user_shelf_books usb
                JOIN books b ON usb.book_id = b.book_id
                LEFT JOIN authors a ON b.author_id = a.author_id
                LEFT JOIN reading_progress rp
                    ON rp.book_id = b.book_id AND rp.user_id = %s
                WHERE usb.shelf_id = %s
                ORDER BY usb.added_date DESC
            """, (user_id, shelf["shelf_id"]))
        else:
            cursor.execute("""
                SELECT b.book_id, b.title, b.cover_image_url
                FROM user_shelf_books usb
                JOIN books b ON usb.book_id = b.book_id
                WHERE usb.shelf_id = %s
                ORDER BY usb.added_date DESC
            """, (shelf["shelf_id"],))
    
        shelf["books"] = cursor.fetchall()


    cursor.close()
    conn.close()

    return render_template("profile.html",
                           active_page='profile',
                           user=user,
                           followers=followers,
                           following=following,
                           followers_count=followers_count,
                           following_count=following_count,
                           friends=friends,
                           reviews=reviews,  
                           shelves=shelves)
    
@app.route("/remove_from_shelf/<int:shelf_id>/<int:book_id>", methods=["POST"])
def remove_from_shelf(shelf_id, book_id):
    if "user_id" not in session:
        flash("Please log in.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # verify this shelf belongs to current user
    cursor.execute("SELECT user_id FROM shelves WHERE shelf_id=%s", (shelf_id,))
    shelf = cursor.fetchone()

    if not shelf or shelf["user_id"] != session["user_id"]:
        flash("You cannot modify this shelf.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("profile_root"))

    cursor.execute("""
        DELETE FROM user_shelf_books
        WHERE shelf_id=%s AND book_id=%s
    """, (shelf_id, book_id))
    conn.commit()

    cursor.close()
    conn.close()

    flash("Book removed from shelf.", "success")
    return redirect(url_for("profile_root"))

    

# Library route (username based)
@app.route('/library/<username>')
def library_by_username(username):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT user_id, first_name, last_name, username FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()

    if not user:
        cursor.close()
        conn.close()
        flash("User not found.")
        return redirect(url_for("home"))

    cursor.execute("""
        SELECT distinct b.book_id, b.title, b.cover_image_url
        FROM user_shelf_books usb
        join shelves s on usb.shelf_id = s.shelf_id
        JOIN books b ON usb.book_id = b.book_id
        WHERE s.user_id = %s
    """, (user["user_id"],))
    books = cursor.fetchall()

    cursor.close()
    conn.close()
    return render_template("library.html", user=user, books=books)

@app.route("/library/<int:user_id>")
def user_library(user_id):
    """Display user's complete library organized by shelves"""
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get user information
    cursor.execute("""
        SELECT user_id, username, first_name, last_name, profile_image_url
        FROM users
        WHERE user_id = %s
    """, (user_id,))
    user = cursor.fetchone()
    
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("home"))
    
    # Get all shelves for this user
    cursor.execute("""
        SELECT shelf_id, name, is_default, created_at
        FROM shelves
        WHERE user_id = %s
        ORDER BY 
            CASE 
                WHEN name = 'Currently Reading' THEN 1
                WHEN name = 'Want To Read' THEN 2
                WHEN name = 'Read' THEN 3
                ELSE 4
            END,
            created_at ASC
    """, (user_id,))
    shelves = cursor.fetchall()
    
    # For each shelf, get its books
    total_books = 0
    for shelf in shelves:
        cursor.execute("""
            SELECT 
                b.book_id, b.title, b.cover_image_url, b.published_year,
                a.name as author_name,
                usb.added_date
            FROM user_shelf_books usb
            JOIN books b ON usb.book_id = b.book_id
            LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE usb.shelf_id = %s
            ORDER BY usb.added_date DESC
        """, (shelf['shelf_id'],))
        
        shelf['books'] = cursor.fetchall()
        total_books += len(shelf['books'])
    
    cursor.close()
    conn.close()
    
    return render_template("library.html",
                         user=user,
                         shelves=shelves,
                         total_books=total_books)


# @app.route("/my_library")
# def my_library():
#     """Redirect to current user's library"""
#     if "user_id" not in session:
#         flash("Please log in to view your library.", "error")
#         return redirect(url_for("login"))
    
#     return redirect(url_for("user_library", user_id=session["user_id"]))


# @app.route("/manage_shelf/<int:shelf_id>")
# def manage_shelf(shelf_id):
#     """Page to manage a specific shelf (add/remove books)"""
#     if "user_id" not in session:
#         flash("Please log in to manage shelves.", "error")
#         return redirect(url_for("login"))
    
#     conn = get_db_connection()
#     cursor = conn.cursor(dictionary=True)
    
#     # Verify shelf belongs to current user
#     cursor.execute("""
#         SELECT shelf_id, name, is_default, user_id
#         FROM shelves
#         WHERE shelf_id = %s
#     """, (shelf_id,))
#     shelf = cursor.fetchone()
    
#     if not shelf:
#         flash("Shelf not found.", "error")
#         return redirect(url_for("my_library"))
    
#     if shelf['user_id'] != session['user_id']:
#         flash("You don't have permission to manage this shelf.", "error")
#         return redirect(url_for("my_library"))
    
#     # Get books in this shelf
#     cursor.execute("""
#         SELECT 
#             b.book_id, b.title, b.cover_image_url, b.published_year,
#             a.name as author_name,
#             usb.added_date
#         FROM user_shelf_books usb
#         JOIN books b ON usb.book_id = b.book_id
#         LEFT JOIN authors a ON b.author_id = a.author_id
#         WHERE usb.shelf_id = %s
#         ORDER BY usb.added_date DESC
#     """, (shelf_id,))
#     books = cursor.fetchall()
    
#     cursor.close()
#     conn.close()
    
#     return render_template("manage_shelf.html",
#                          shelf=shelf,
#                          books=books)


# @app.route("/remove_from_shelf/<int:shelf_id>/<int:book_id>", methods=["POST"])
# def remove_from_shelf(shelf_id, book_id):
#     """Remove a book from a shelf"""
#     if "user_id" not in session:
#         flash("Please log in to remove books from shelves.", "error")
#         return redirect(url_for("login"))
    
#     conn = get_db_connection()
#     cursor = conn.cursor(dictionary=True)
    
#     # Verify shelf belongs to current user
#     cursor.execute("""
#         SELECT user_id FROM shelves WHERE shelf_id = %s
#     """, (shelf_id,))
#     shelf = cursor.fetchone()
    
#     if not shelf or shelf['user_id'] != session['user_id']:
#         flash("You don't have permission to modify this shelf.", "error")
#         cursor.close()
#         conn.close()
#         return redirect(url_for("my_library"))
    
#     # Remove book from shelf
#     cursor.execute("""
#         DELETE FROM user_shelf_books
#         WHERE shelf_id = %s AND book_id = %s
#     """, (shelf_id, book_id))
    
#     conn.commit()
#     cursor.close()
#     conn.close()
    
#     flash("Book removed from shelf successfully.", "success")
#     return redirect(url_for("manage_shelf", shelf_id=shelf_id))


# @app.route("/add_to_shelf/<int:shelf_id>/<int:book_id>", methods=["POST"])
# def add_to_shelf(shelf_id, book_id):
#     """Add a book to a shelf"""
#     if "user_id" not in session:
#         flash("Please log in to add books to shelves.", "error")
#         return redirect(url_for("login"))
    
#     conn = get_db_connection()
#     cursor = conn.cursor(dictionary=True)
    
#     # Verify shelf belongs to current user
#     cursor.execute("""
#         SELECT user_id FROM shelves WHERE shelf_id = %s
#     """, (shelf_id,))
#     shelf = cursor.fetchone()
    
#     if not shelf or shelf['user_id'] != session['user_id']:
#         flash("You don't have permission to modify this shelf.", "error")
#         cursor.close()
#         conn.close()
#         return redirect(url_for("home"))
    
#     # Check if book already exists in shelf
#     cursor.execute("""
#         SELECT * FROM user_shelf_books
#         WHERE shelf_id = %s AND book_id = %s
#     """, (shelf_id, book_id))
    
#     if cursor.fetchone():
#         flash("This book is already in your shelf.", "info")
#     else:
#         # Add book to shelf
#         cursor.execute("""
#             INSERT INTO user_shelf_books (shelf_id, book_id, added_date)
#             VALUES (%s, %s, CURRENT_TIMESTAMP)
#         """, (shelf_id, book_id))
#         conn.commit()
#         flash("Book added to shelf successfully!", "success")
    
#     cursor.close()
#     conn.close()
    
#     return redirect(url_for("book_detail", book_id=book_id))



# Edit profile (only owner can edit)
@app.route('/edit_profile/<username>', methods=['GET', 'POST'])
def edit_profile(username):
    # require login
    if 'username' not in session:
        flash("Please login first.")
        return redirect(url_for('login'))

    # must be owner
    if session['username'] != username:
        flash("You are not allowed to edit another user's profile.")
        return redirect(url_for('profile_by_username', username=username))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT user_id, first_name, last_name, username, email, bio, about_me, profile_image_url, gender, date_of_birth, profession FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()
    if not user:
        cursor.close()
        conn.close()
        flash("User not found.")
        return redirect(url_for('home'))

    errors = {}
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        bio = request.form.get('bio', '').strip()
        about_me = request.form.get('about_me', '').strip()
        # profile_image_url = request.form.get('profile_image_url', '').strip()

        file = request.files.get('profile_image')

        if file and file.filename != "":
            filename = file.filename
            filepath = os.path.join('static/images', filename)
            file.save(filepath)

            profile_image_url = '/' + filepath
        else:
            profile_image_url = user['profile_image_url']

        gender = request.form.get('gender', '').strip()
        date_of_birth = request.form.get('date_of_birth', '').strip()
        profession = request.form.get('profession', '').strip()

        if not first_name:
            errors['first_name'] = "First name is required."
        if not last_name:
            errors['last_name'] = "Last name is required."

        if not errors:
            try:
                cursor.execute("""
                    UPDATE users
                    SET first_name=%s, last_name=%s, bio=%s, about_me=%s, profile_image_url=%s, 
                        gender=%s, date_of_birth=%s, profession=%s
                    WHERE user_id=%s
                """, (first_name, last_name, bio or None, about_me or None, profile_image_url or None, 
                      gender or None, date_of_birth or None, profession or None, user['user_id']))
                conn.commit()
                flash("Profile updated successfully.")
                cursor.close()
                conn.close()
                return redirect(url_for('profile_by_username', username=username))
            except Error as e:
                errors['database'] = str(e)

    cursor.close()
    conn.close()
    return render_template('edit_profile.html', user=user, errors=errors)

# Change password (logged-in user)
@app.route('/change_password', methods=['GET', 'POST'])
def change_password():
    if 'user_id' not in session:
        flash("Please log in first.")
        return redirect(url_for('login'))

    errors = {}
    if request.method == 'POST':
        current = request.form.get('current_password', '')
        newpw = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT password_hash FROM users WHERE user_id=%s", (session['user_id'],))
        row = cursor.fetchone()
        if not row:
            cursor.close()
            conn.close()
            flash("User record not found.")
            return redirect(url_for('login'))

        if not check_password_hash(row['password_hash'], current):
            errors['current_password'] = "Current password is incorrect."
        else:
            pw_error = validate_password(newpw)
            if pw_error:
                errors['new_password'] = pw_error
            elif newpw != confirm:
                errors['confirm_password'] = "Passwords do not match."

        if not errors:
            hashed = generate_password_hash(newpw)
            cursor.execute("UPDATE users SET password_hash=%s WHERE user_id=%s", (hashed, session['user_id']))
            conn.commit()
            cursor.close()
            conn.close()
            flash("Password changed successfully. Please log in again.")
            return redirect(url_for('logout'))

        cursor.close()
        conn.close()

    return render_template('change_password.html', errors=errors)



# Forgot password (mock)
@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    message = None
    errors = {}
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        if not email:
            errors['email'] = "Email is required."
        else:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT user_id, username FROM users WHERE email=%s", (email,))
            user = cursor.fetchone()
            cursor.close()
            conn.close()

            if not user:
                # generic message for security
                message = "If an account with that email exists, a password reset link has been sent."
                flash(message)
                return redirect(url_for('login'))
            else:
                # In production: generate token and send email
                reset_link = url_for('reset_password', username=user['username'], _external=True)
                flash("A password reset link has been (mock) sent to your email. (For demo, link shown below.)")
                return render_template('forgot_password.html', mock_link=reset_link)
    return render_template('forgot_password.html', errors=errors)



# Reset password (mock; replace with token-based in production)
@app.route('/reset_password/<username>', methods=['GET', 'POST'])
def reset_password(username):
    errors = {}
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT user_id FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()
    if not user:
        cursor.close()
        conn.close()
        flash("Invalid reset link or user not found.")
        return redirect(url_for('login'))

    if request.method == 'POST':
        newpw = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')
        pw_err = validate_password(newpw)
        if pw_err:
            errors['new_password'] = pw_err
        elif newpw != confirm:
            errors['confirm_password'] = "Passwords do not match."

        if not errors:
            hashed = generate_password_hash(newpw)
            cursor.execute("UPDATE users SET password_hash=%s WHERE user_id=%s", (hashed, user['user_id']))
            conn.commit()
            cursor.close()
            conn.close()
            flash("Password reset successfully. Please log in.")
            return redirect(url_for('login'))

    cursor.close()
    conn.close()
    return render_template('reset_password.html', username=username, errors=errors)



# Edit interests (owner only)
@app.route('/edit_interests/<username>', methods=['GET', 'POST'])
def edit_interests(username):
    if 'username' not in session or session['username'] != username:
        flash("You are not authorized to edit this user's interests.")
        return redirect(url_for('profile_by_username', username=username))

    if request.method == 'GET':
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT genre_id, genre_name FROM genres")
        genres = cursor.fetchall()
        cursor.execute("SELECT genre_id FROM user_genres WHERE user_id=%s", (session['user_id'],))
        selected = [str(row['genre_id']) for row in cursor.fetchall()]
        cursor.close()
        conn.close()
        return render_template('edit_interests.html', genres=genres, selected=selected)

    selected_genres = request.form.getlist('interests')
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_genres WHERE user_id=%s", (session['user_id'],))
    for gid in selected_genres:
        cursor.execute("INSERT IGNORE INTO user_genres (user_id, genre_id) VALUES (%s, %s)", (session['user_id'], gid))
    conn.commit()
    cursor.close()
    conn.close()
    flash("Interests updated.")
    return redirect(url_for('profile_by_username', username=username))


# -------------------------
# Logout
# -------------------------
@app.route("/logout")
def logout():
    session.pop("user_id", None)
    session.pop("username", None)
    session.pop("role", None)
    session.pop("user_type", None)

    flash("You have been logged out.")
    return redirect(url_for("login"))

# -------------------------
# Recommendations
# -------------------------

# interaction score building
def get_user_book_scores(cursor):
    user_ratings = defaultdict(list)

    # collecting ratings
    cursor.execute("SELECT user_id, book_id, ratings, review_date FROM reviews")
    review_rows = cursor.fetchall()

    for row in review_rows:
        user_id = row["user_id"]
        rating = float(row["ratings"]) if row["ratings"] else 0
        user_ratings[user_id].append(rating)

    # calculating averages
    user_avg = {}

    for user_id, ratings in user_ratings.items():
        if ratings:
            user_avg[user_id] = sum(ratings) / len(ratings)
        else:
            user_avg[user_id] = 0

    user_scores = defaultdict(lambda: defaultdict(float))

    # 1. Ratings (strong signal)
    # cursor.execute("SELECT user_id, book_id, ratings, review_date FROM reviews")
    
    # for row in cursor.fetchall():
    #     user_id = row["user_id"]
    #     book_id = row["book_id"]
    #     rating = row["ratings"]
    #     review_date = row["review_date"]

    #     recency = get_recency_weight(review_date)
    #     user_scores[user_id][book_id] += rating * 2 * recency   # HIGH weight

    # appplying normalized ratings
    for row in review_rows:
        user_id = row["user_id"]
        book_id = row["book_id"]
        rating = float(row["ratings"]) if row["ratings"] else 0
        review_date = row["review_date"]

        recency = get_recency_weight(review_date)
        avg = user_avg.get(user_id, 0)

        normalized_rating = rating - avg

        user_scores[user_id][book_id] += normalized_rating * 2 * recency

    # 2. Shelf (medium signal)
    cursor.execute("""
        SELECT s.user_id, usb.book_id
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
    """)

    # for user_id, book_id in cursor.fetchall():
    #     recency = 1
    #     user_scores[user_id][book_id] += 3 * recency
    for row in cursor.fetchall():
        user_id = row["user_id"]
        book_id = row["book_id"]

        user_scores[user_id][book_id] += 3  #medium weight

    # 3. Views (weak but useful)
    cursor.execute("SELECT user_id, book_id, view_date FROM user_book_views")
    # for user_id, book_id, view_date in cursor.fetchall():
    #     recency = get_recency_weight(view_date)
    #     user_scores[user_id][book_id] += 1 * recency
    
    for row in cursor.fetchall():
        user_id = row["user_id"]
        book_id = row["book_id"]
        view_date = row["view_date"]

        recency = get_recency_weight(view_date)

        user_scores[user_id][book_id] += 1 * recency   # weak signal
    
    return user_scores

# time decay 
def get_recency_weight(date):
    if not date:
        return 1

    if isinstance(date, str):
        try:
            date = datetime.strptime(date, "%Y-%m-%d %H:%M:%S")
        except:
            return 1  # fallback safe

    days = (datetime.now() - date).days

    if days < 7:
        return 1.0
    elif days < 30:
        return 0.7
    else:
        return 0.4
    
# calculate cosine similarity
def cosine_similarity(user1, user2):
    common_books = set(user1.keys()) & set(user2.keys())

    if not common_books:
        return 0

    num = sum(user1[b] * user2[b] for b in common_books)
    den1 = math.sqrt(sum(v**2 for v in user1.values()))
    den2 = math.sqrt(sum(v**2 for v in user2.values()))

    if den1 == 0 or den2 == 0:
        return 0

    return num / (den1 * den2)

# collaborative filtering
def get_collaborative_recommendations(current_user_id, cursor, limit=15):
    user_scores = get_user_book_scores(cursor)

    if current_user_id not in user_scores:
        return []   # cold start handled later

    current_user_data = user_scores[current_user_id]

    similarities = []

    # similarity with threshold
    for user_id, scores in user_scores.items():
        if user_id == current_user_id:
            continue

        sim = cosine_similarity(current_user_data, scores)

        if sim > 0.1:
            similarities.append((user_id, sim))
        
    # fallback if empty
    if not similarities:
    # fallback to top users (even if weak)
        for user_id, scores in user_scores.items():
            if user_id == current_user_id:
                continue

            sim = cosine_similarity(current_user_data, scores)
            similarities.append((user_id, sim))

    # sorting
    similarities.sort(key=lambda x: x[1], reverse=True)
    similarities = similarities[:10]

    # score books 
    book_scores = defaultdict(float)

    for user_id, sim in similarities:
        for book_id, score in user_scores[user_id].items():
            # if book_id not in current_user_data:
            #     book_scores[book_id] += score * sim
            if book_id in current_user_data:
                book_scores[book_id] += score * sim * 0.3  # already seen book then reduce importance
            else:
                book_scores[book_id] += score * sim
    
    # rank
    ranked_books = sorted(book_scores.items(), key=lambda x: x[1], reverse=True)

    book_ids = [b[0] for b in ranked_books[:limit]]

    # Fallback (popular books)
    if not book_ids:
        cursor.execute("""
            SELECT book_id, COUNT(*) as score
            FROM user_book_views
            GROUP BY book_id
            ORDER BY score DESC
            LIMIT %s
        """, (limit,))
        
        fallback_ids = [row["book_id"] for row in cursor.fetchall()]

        if not fallback_ids:
            return []

        format_strings = ','.join(['%s'] * len(fallback_ids))

        cursor.execute(f"""
            SELECT b.book_id, b.title, b.cover_image_url, a.name as author
            FROM books b
            LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE b.book_id IN ({format_strings})
        """, tuple(fallback_ids))

        return cursor.fetchall()

    # final books fectching
    format_strings = ','.join(['%s'] * len(book_ids))

    cursor.execute(f"""
        SELECT b.book_id, b.title, b.cover_image_url, a.name as author
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        WHERE b.book_id IN ({format_strings})
    """, tuple(book_ids))

    return cursor.fetchall()


def get_content_recommendations(cursor, seed_book_ids, limit=15):
    if not seed_book_ids:
        return []

    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            b.description,
            b.cover_image_url,
            a.name AS author,
            GROUP_CONCAT(DISTINCT g.genre_name
                         SEPARATOR ' ') AS genres
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN book_genres bg ON b.book_id = bg.book_id
        LEFT JOIN genres g ON bg.genre_id = g.genre_id
        GROUP BY b.book_id, b.title, b.description,
                 b.cover_image_url, a.name
    """)

    books = cursor.fetchall()

    if len(books) < 2:
        return []

    # Combine information that describes each book.
    texts = []
    for book in books:
        text = " ".join([
            book.get("title") or "",
            book.get("author") or "",
            book.get("genres") or "",
            book.get("description") or ""
        ])
        texts.append(text)

    # Convert book text into numerical TF-IDF vectors.
    vectorizer = TfidfVectorizer(
        stop_words="english",
        max_features=5000
    )
    tfidf_matrix = vectorizer.fit_transform(texts)

    # Compare every book with every other book.
    similarity_matrix = sklearn_cosine_similarity(tfidf_matrix)

    book_index = {
        book["book_id"]: i
        for i, book in enumerate(books)
    }

    # Combine similarity scores from books the user likes.
    scores = {}

    for seed_id in seed_book_ids:
        if seed_id not in book_index:
            continue

        seed_index = book_index[seed_id]

        for i, book in enumerate(books):
            if book["book_id"] in seed_book_ids:
                continue

            score = float(similarity_matrix[seed_index, i])
            book_id = book["book_id"]

            scores[book_id] = max(
                scores.get(book_id, 0),
                score
            )

    ranked_ids = sorted(
        scores,
        key=lambda book_id: scores[book_id],
        reverse=True
    )[:limit]

    book_by_id = {
        book["book_id"]: book for book in books
    }

    return [
        book_by_id[book_id]
        for book_id in ranked_ids
        if scores[book_id] > 0
    ]



def get_hybrid_recommendations(current_user_id, cursor, limit=15):
    user_scores = get_user_book_scores(cursor)
    current_scores = user_scores.get(current_user_id, {})

    # Use the user's strongest interactions as content seeds.
    seed_ids = [
        book_id
        for book_id, score in sorted(
            current_scores.items(),
            key=lambda item: item[1],
            reverse=True
        )[:5]
    ]

    content_books = get_content_recommendations(
        cursor, seed_ids, limit=30
    )

    collaborative_books = get_collaborative_recommendations(
        current_user_id, cursor, limit=30
    )

    # Don't recommend books the user has already interacted with.
    seen_ids = set(current_scores.keys())

    combined_scores = {}
    book_lookup = {}

    # RRF combines ranking positions, not raw similarity scores.
    for ranked_list in (content_books, collaborative_books):
        for rank, book in enumerate(ranked_list, start=1):
            book_id = book["book_id"]

            if book_id in seen_ids:
                continue

            combined_scores[book_id] = (
                combined_scores.get(book_id, 0)
                + 1 / (60 + rank)
            )
            book_lookup[book_id] = book

    ranked_ids = sorted(
        combined_scores,
        key=lambda book_id: combined_scores[book_id],
        reverse=True
    )

    return [
        book_lookup[book_id]
        for book_id in ranked_ids[:limit]
    ]


@app.route("/recommendations")
def recommendations():
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))

    conn = get_db_connection()
    # cursor = conn.cursor(dictionary=True)
    cursor = conn.cursor(dictionary=True) 

    # --- Last viewed book (Continue Browsing) ---

    continue_books = []

    cursor.execute("""
    SELECT 
        b.book_id,
        b.title,
        a.name AS author,
        b.cover_image_url,
        MAX(ubv.view_date) AS last_viewed
    FROM user_book_views ubv
    JOIN books b ON ubv.book_id = b.book_id
    LEFT JOIN authors a ON b.author_id = a.author_id
    WHERE ubv.user_id = %s
    GROUP BY b.book_id, b.title, a.name, b.cover_image_url
    ORDER BY last_viewed DESC
    LIMIT 5
""", (session["user_id"],))


    continue_books = cursor.fetchall()

    # --- 1️ Get user's selected genres ---
    cursor.execute("""
        SELECT g.genre_name
        FROM user_genres ug
        JOIN genres g ON ug.genre_id = g.genre_id
        WHERE ug.user_id = %s
    """, (session["user_id"],))
    user_genres = [row["genre_name"] for row in cursor.fetchall()]

    # --- 2️ Get user's recent searches ---
    cursor.execute("""
        SELECT search_query FROM user_search_history
        WHERE user_id=%s
        ORDER BY search_date DESC
        LIMIT 5
    """, (session["user_id"],))
    searches = [row["search_query"] for row in cursor.fetchall()]

    # --- 3️ Recommend based on genres ---
    genre_books = []
    if user_genres:
        placeholders = ",".join(["%s"] * len(user_genres))
        cursor.execute(f"""
            SELECT DISTINCT b.book_id, b.title, a.name AS author, b.cover_image_url, g.genre_name
            FROM books b
            JOIN book_genres bg ON b.book_id = bg.book_id
            JOIN genres g ON bg.genre_id = g.genre_id
            LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE g.genre_name IN ({placeholders})
            LIMIT 10
        """, tuple(user_genres))
        genre_books = cursor.fetchall()

    # --- 4️ Recommend based on recent searches ---
    search_books = []
    if searches:
        query_conditions = " OR ".join(["b.title LIKE %s OR g.genre_name LIKE %s"] * len(searches))
        params = []
        for s in searches:
            like_s = f"%{s}%"
            params.extend([like_s, like_s])
        cursor.execute(f"""
            SELECT DISTINCT b.book_id, b.title, a.name AS author, b.cover_image_url
            FROM books b
            LEFT JOIN authors a ON b.author_id = a.author_id
            LEFT JOIN book_genres bg ON b.book_id = bg.book_id
            LEFT JOIN genres g ON bg.genre_id = g.genre_id
            WHERE {query_conditions}
            LIMIT 10
        """, params)
        search_books = cursor.fetchall()

    # --- 5️ Books Your Friends Like (NEW) ---
    friends_books = []
    cursor.execute("""
        SELECT DISTINCT 
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COUNT(DISTINCT usb.shelf_id) AS friend_count,
            MAX(usb.added_date) AS last_added
        FROM friend_requests fr
        JOIN shelves s ON (
            (fr.requester_id = %s AND s.user_id = fr.requestee_id) OR
            (fr.requestee_id = %s AND s.user_id = fr.requester_id)
        )
        JOIN user_shelf_books usb ON s.shelf_id = usb.shelf_id
        JOIN books b ON usb.book_id = b.book_id
        LEFT JOIN authors a ON b.author_id = a.author_id
        WHERE fr.status = 'accepted'
        AND s.user_id != %s
        AND b.book_id NOT IN (
            SELECT usb2.book_id 
            FROM user_shelf_books usb2
            JOIN shelves s2 ON usb2.shelf_id = s2.shelf_id
            WHERE s2.user_id = %s
        )
        GROUP BY b.book_id, b.title, a.name, b.cover_image_url
        ORDER BY friend_count DESC, last_added DESC
        LIMIT 10
    """, (
        session["user_id"], session["user_id"], session["user_id"], session["user_id"]
        ))
    friends_books = cursor.fetchall()


    # --- 5️ Recommend based on favourite authors ---
    author_books = []
    cursor.execute("""
        SELECT DISTINCT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            a.author_id,
            b.published_year
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        JOIN books shelved_b ON usb.book_id = shelved_b.book_id
        JOIN authors a ON shelved_b.author_id = a.author_id
        JOIN books b ON b.author_id = a.author_id
        LEFT JOIN authors a2 ON b.author_id = a2.author_id
        WHERE s.user_id = %s
        AND b.book_id NOT IN (
            SELECT usb2.book_id
            FROM user_shelf_books usb2
            JOIN shelves s2 ON usb2.shelf_id = s2.shelf_id
            WHERE s2.user_id = %s
        )
        ORDER BY a.name, b.published_year DESC
        LIMIT 10
    """, (session["user_id"], session["user_id"]))
    author_books = cursor.fetchall()    

    # --- 7 Most Popular Books ---
    # Popularity = how much readers interact with a book (not just how well it is rated):
    #   shelf adds (x3) + reviews (x2) + page views (x1)
    # Each count comes from its own subquery so the JOINs never multiply each other.
    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COALESCE(rv.avg_rating, 0)    AS avg_rating,
            COALESCE(rv.review_count, 0)  AS review_count,
            COALESCE(sh.shelf_count, 0)   AS shelf_count,
            COALESCE(vw.view_count, 0)    AS view_count,
            (COALESCE(sh.shelf_count, 0) * 3
             + COALESCE(rv.review_count, 0) * 2
             + COALESCE(vw.view_count, 0)) AS popularity_score
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS review_count, ROUND(AVG(ratings), 1) AS avg_rating
            FROM reviews
            GROUP BY book_id
        ) rv ON rv.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(DISTINCT shelf_id) AS shelf_count
            FROM user_shelf_books
            GROUP BY book_id
        ) sh ON sh.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS view_count
            FROM user_book_views
            GROUP BY book_id
        ) vw ON vw.book_id = b.book_id
        HAVING popularity_score > 0
        ORDER BY popularity_score DESC, avg_rating DESC, b.title ASC
        LIMIT 15
    """)
    popular_books = cursor.fetchall()



        # --- 8 Trending Right Now ---
    # Same scoring as Most Popular, but only counts activity inside a recent window.
    trending_query = """
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COALESCE(sh.shelf_count, 0)  AS shelf_count,
            COALESCE(rv.review_count, 0) AS review_count,
            COALESCE(vw.view_count, 0)   AS view_count,
            (COALESCE(sh.shelf_count, 0) * 3
             + COALESCE(rv.review_count, 0) * 2
             + COALESCE(vw.view_count, 0)) AS trend_score
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS shelf_count
            FROM user_shelf_books
            WHERE added_date >= DATE_SUB(NOW(), INTERVAL %s DAY)
            GROUP BY book_id
        ) sh ON sh.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS review_count
            FROM reviews
            WHERE review_date >= DATE_SUB(NOW(), INTERVAL %s DAY)
            GROUP BY book_id
        ) rv ON rv.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS view_count
            FROM user_book_views
            WHERE view_date >= DATE_SUB(NOW(), INTERVAL %s DAY)
            GROUP BY book_id
        ) vw ON vw.book_id = b.book_id
        HAVING trend_score > 0
        ORDER BY trend_score DESC, b.title ASC
        LIMIT 5
    """

    trending_books = []
    for days in (7, 30):                      # try last 7 days, then widen to 30
        cursor.execute(trending_query, (days, days, days))
        trending_books = cursor.fetchall()
        if len(trending_books) >= 5:
            break


    # --- 9 Most Searched Books (all users) ---
    # user_search_history stores free text, not book ids, so we count how often each
    # distinct query was searched, then credit every book whose title contains it.
    # Queries under 3 characters are ignored (they would match almost every title).
    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            SUM(q.cnt) AS search_count
        FROM (
            SELECT LOWER(TRIM(search_query)) AS q, COUNT(*) AS cnt
            FROM user_search_history
            WHERE search_query IS NOT NULL
              AND CHAR_LENGTH(TRIM(search_query)) >= 3
            GROUP BY LOWER(TRIM(search_query))
        ) q
        JOIN books b ON LOWER(b.title) LIKE CONCAT('%', q.q, '%')
        LEFT JOIN authors a ON b.author_id = a.author_id
        GROUP BY b.book_id, b.title, a.name, b.cover_image_url
        ORDER BY search_count DESC, b.title ASC
        LIMIT 10
    """)
    most_searched_books = cursor.fetchall()

    # --- 10 Most Viewed Books (all users) ---
    # Pure page-view count (every visit to a book page is one row in user_book_views).
    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COUNT(*) AS view_count,
            COUNT(DISTINCT ubv.user_id) AS viewer_count
        FROM user_book_views ubv
        JOIN books b ON ubv.book_id = b.book_id
        LEFT JOIN authors a ON b.author_id = a.author_id
        GROUP BY b.book_id, b.title, a.name, b.cover_image_url
        ORDER BY view_count DESC, b.title ASC
        LIMIT 10
    """)
    most_viewed_books = cursor.fetchall()

    # --- 11 Most Loved Books (all users) ---
    # There is no separate "like" button, so "loved" = rated 4 or 5 stars.
    # Ranking uses a WEIGHTED rating (Bayesian average, same idea as IMDb's Top 250):
    #     weighted = v/(v+m) * R  +  m/(v+m) * C
    #   R = this book's average rating, v = its number of ratings,
    #   C = average rating across ALL books,
    #   m = how many ratings a book needs before we trust its own average.
    # So 100 ratings averaging 4.8 beats 3 ratings averaging 5.0.
    # m adapts to your data: the average number of ratings per book, kept between 10 and 50.
    cursor.execute("""
        SELECT AVG(ratings) AS global_avg,
               COUNT(*) / NULLIF(COUNT(DISTINCT book_id), 0) AS avg_votes
        FROM reviews
        WHERE ratings IS NOT NULL
    """)
    stats = cursor.fetchone() or {}
    global_avg = float(stats.get("global_avg") or 0)
    m = min(50.0, max(10.0, float(stats.get("avg_votes") or 0)))

    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            ROUND(AVG(r.ratings), 1) AS avg_rating,
            COUNT(*) AS review_count,
            SUM(CASE WHEN r.ratings >= 4 THEN 1 ELSE 0 END) AS loved_count,
            (COUNT(*) / (COUNT(*) + %s)) * AVG(r.ratings)
              + (%s / (COUNT(*) + %s)) * %s AS weighted_rating
        FROM reviews r
        JOIN books b ON r.book_id = b.book_id
        LEFT JOIN authors a ON b.author_id = a.author_id
        WHERE r.ratings IS NOT NULL
        GROUP BY b.book_id, b.title, a.name, b.cover_image_url
        HAVING AVG(r.ratings) >= 4
        ORDER BY weighted_rating DESC, review_count DESC, b.title ASC
        LIMIT 10
    """, (m, m, m, global_avg))
    most_loved_books = cursor.fetchall()


    # --- Hybrid recommendations: content-based + collaborative filtering ---
    hybrid_books = get_hybrid_recommendations(
        session["user_id"], cursor, limit=15
    )
    # print("HYBRID BOOKS:", hybrid_books)
    # print("HYBRID COUNT:", len(hybrid_books))

    cursor.close()
    conn.close()

    return render_template(
        "recommendations.html",
        search_books=search_books,
        genre_books=genre_books,
        continue_books=continue_books,
        friends_books=friends_books,
        author_books=author_books,
        hybrid_books=hybrid_books,
        popular_books=popular_books,
        trending_books=trending_books,
        most_searched_books=most_searched_books,
        most_viewed_books=most_viewed_books,
        most_loved_books=most_loved_books,
        active_page="recommendations"
    )

# -------------------------
# Find users
# -------------------------
@app.route("/find_users")
def find_users():
    if "user_id" not in session:
        flash("Please log in to discover people.", "error")
        return redirect(url_for("login"))

    search_query = request.args.get("q", "").strip()
    current_user_id = session["user_id"]

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    query = """
        SELECT 
            u.user_id,
            u.username,
            u.first_name,
            u.last_name,
            u.profile_image_url,
            u.bio,

            -- Are we already friends?
            COALESCE((
                SELECT 1 FROM friend_requests fr
                WHERE fr.status = 'accepted'
                  AND (
                    (fr.requester_id = %s AND fr.requestee_id = u.user_id) OR
                    (fr.requester_id = u.user_id AND fr.requestee_id = %s)
                  )
                LIMIT 1
            ), 0) AS is_friend,

            -- Did I send a pending request?
            COALESCE((
                SELECT 1 FROM friend_requests fr
                WHERE fr.status = 'pending'
                  AND fr.requester_id = %s
                  AND fr.requestee_id = u.user_id
                LIMIT 1
            ), 0) AS request_sent

        FROM users u
        WHERE u.user_id != %s
          AND u.role != 'Admin'
    """
    params = [current_user_id, current_user_id, current_user_id, current_user_id]

    if search_query:
        query += """
            AND (
                u.username LIKE %s OR 
                u.first_name LIKE %s OR 
                u.last_name LIKE %s OR 
                CONCAT(u.first_name, ' ', u.last_name) LIKE %s
            )
        """
        like = f"%{search_query}%"
        params.extend([like, like, like, like])

    query += " ORDER BY u.first_name, u.last_name LIMIT 100"

    cursor.execute(query, params)
    users = cursor.fetchall()

    # CRITICAL: Convert 1 → True, 0 → False so Jinja works
    for user in users:
        user["is_friend"] = bool(user["is_friend"])
        user["request_sent"] = bool(user["request_sent"])

    # Incoming pending requests
    cursor.execute("""
        SELECT fr.request_id, u.user_id, u.first_name, u.last_name, u.username, u.profile_image_url
        FROM friend_requests fr
        JOIN users u ON fr.requester_id = u.user_id
        WHERE fr.requestee_id = %s AND fr.status = 'pending'
        ORDER BY fr.requested_at DESC
    """, (current_user_id,))
    pending_requests = cursor.fetchall()

    cursor.execute("SELECT COUNT(*) AS total FROM users WHERE role != 'Admin'")
    total_users = cursor.fetchone()["total"]

    cursor.close()
    conn.close()

    return render_template("find_users.html",
                           active_page='find_users',
                           users=users,
                           pending_requests=pending_requests,
                           search_query=search_query,
                           total_users=total_users)


@app.route("/send_friend_request/<int:user_id>", methods=["POST"])
def send_friend_request(user_id):
    """Send a friend request to another user"""
    if "user_id" not in session:
        flash("Please log in to send friend requests.", "error")
        return redirect(url_for("login"))
    
    current_user_id = session["user_id"]
    
    # Prevent sending request to self
    if current_user_id == user_id:
        flash("You cannot send a friend request to yourself.", "error")
        return redirect(url_for("find_users"))
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Check if target user is admin
    cursor.execute("SELECT role FROM users WHERE user_id = %s", (user_id,))
    target_user = cursor.fetchone()
    
    if not target_user:
        flash("User not found.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("find_users"))
    
    if target_user["role"] == "Admin":
        flash("Cannot send friend requests to administrators.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("find_users"))
    
    # Check for existing request
    cursor.execute("""
        SELECT status FROM friend_requests 
        WHERE (requester_id = %s AND requestee_id = %s) 
        OR (requester_id = %s AND requestee_id = %s)
    """, (current_user_id, user_id, user_id, current_user_id))
    
    existing = cursor.fetchone()
    
    if existing:
        if existing["status"] == "accepted":
            flash("You are already friends with this user.", "info")
        elif existing["status"] == "pending":
            flash("A friend request is already pending.", "info")
        else:
            # Update rejected request to pending
            cursor.execute("""
                UPDATE friend_requests 
                SET status = 'pending', requested_at = CURRENT_TIMESTAMP
                WHERE (requester_id = %s AND requestee_id = %s)
            """, (current_user_id, user_id))
            conn.commit()
            flash("Friend request sent successfully!", "success")
    else:
        # Insert new request
        cursor.execute("""
            INSERT INTO friend_requests (requester_id, requestee_id, status, requested_at)
            VALUES (%s, %s, 'pending', CURRENT_TIMESTAMP)
        """, (current_user_id, user_id))
        conn.commit()
        flash("Friend request sent successfully!", "success")
    
    cursor.close()
    conn.close()
    return redirect(url_for("find_users"))


@app.route("/accept_request/<int:request_id>", methods=["POST"])
def accept_request(request_id):
    """Accept a friend request"""
    if "user_id" not in session:
        flash("Please log in to accept friend requests.", "error")
        return redirect(url_for("login"))
    
    current_user_id = session["user_id"]
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Verify the request exists and is for the current user
    cursor.execute("""
        SELECT fr.*, u.first_name, u.last_name 
        FROM friend_requests fr
        JOIN users u ON fr.requester_id = u.user_id
        WHERE fr.request_id = %s 
        AND fr.requestee_id = %s 
        AND fr.status = 'pending'
    """, (request_id, current_user_id))
    
    request_data = cursor.fetchone()
    
    if not request_data:
        flash("Friend request not found or already processed.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("find_users"))
    
    # Update request status
    cursor.execute("""
        UPDATE friend_requests 
        SET status = 'accepted', responded_at = CURRENT_TIMESTAMP
        WHERE request_id = %s AND requestee_id = %s
    """, (request_id, current_user_id))
    
    conn.commit()
    cursor.close()
    conn.close()
    
    flash(f"You are now friends with {request_data['first_name']} {request_data['last_name']}!", "success")
    return redirect(url_for("find_users"))


@app.route("/reject_request/<int:request_id>", methods=["POST"])
def reject_request(request_id):
    """Reject a friend request"""
    if "user_id" not in session:
        flash("Please log in to reject friend requests.", "error")
        return redirect(url_for("login"))
    
    current_user_id = session["user_id"]
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Update request status
    cursor.execute("""
        UPDATE friend_requests 
        SET status = 'rejected', responded_at = CURRENT_TIMESTAMP
        WHERE request_id = %s AND requestee_id = %s AND status = 'pending'
    """, (request_id, current_user_id))
    
    if cursor.rowcount > 0:
        flash("Friend request rejected.", "info")
    else:
        flash("Friend request not found or already processed.", "error")
    
    conn.commit()
    cursor.close()
    conn.close()
    
    return redirect(url_for("find_users"))


@app.route("/remove_friend/<int:user_id>", methods=["POST"])
def remove_friend(user_id):
    """Remove a friend (optional - for unfriend functionality)"""
    if "user_id" not in session:
        flash("Please log in to remove friends.", "error")
        return redirect(url_for("login"))
    
    current_user_id = session["user_id"]
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Delete or update the friendship
    cursor.execute("""
        UPDATE friend_requests 
        SET status = 'rejected'
        WHERE ((requester_id = %s AND requestee_id = %s) 
        OR (requester_id = %s AND requestee_id = %s))
        AND status = 'accepted'
    """, (current_user_id, user_id, user_id, current_user_id))
    
    if cursor.rowcount > 0:
        flash("Friend removed successfully.", "success")
    else:
        flash("Friendship not found.", "error")
    
    conn.commit()
    cursor.close()
    conn.close()
    
    return redirect(url_for("find_users"))


@app.route("/cancel_friend_request/<int:user_id>", methods=["POST"])
def cancel_friend_request(user_id):
    """Cancel a pending friend request you sent"""
    if "user_id" not in session:
        flash("Please log in to cancel friend requests.", "error")
        return redirect(url_for("login"))

    current_user_id = session["user_id"]

    if current_user_id == user_id:
        flash("You cannot cancel a request to yourself.", "error")
        return redirect(url_for("find_users"))

    conn = get_db_connection()
    cursor = conn.cursor()

    # Delete or update the pending request
    cursor.execute("""
        DELETE FROM friend_requests 
        WHERE requester_id = %s AND requestee_id = %s AND status = 'pending'
    """, (current_user_id, user_id))

    if cursor.rowcount > 0:
        flash("Friend request cancelled.", "info")
    else:
        flash("No pending request found.", "error")

    conn.commit()
    cursor.close()
    conn.close()

    return redirect(url_for("find_users"))


# -------------------------
# Profile
# -------------------------
@app.route("/profile")
def profile_root():
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))
    # redirect to user's username-specific profile
    return redirect(url_for("profile_by_username", username=session["username"]))





# # ------ DUPLICATE: older profile() variant (commented)
# @app.route('/profile/<username>')
# def profile_old(username):
#     conn = get_db_connection()
#     cursor = conn.cursor(dictionary=True)
#     cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
#     user = cursor.fetchone()
#     if not user:
#         return "User not found", 404
#     cursor.execute("""
#     # ... original commented SQL ...
#     """


# -------------------------
# Author Registration
# -------------------------
@app.route("/author_register", methods=["GET", "POST"])
def author_register():
    from datetime import date,datetime
    
    form_data = {}
    errors = {}

    if request.method == "POST":
        form_data = {
            "name": request.form.get("name", "").strip(),
            "gender": request.form.get("gender", "").strip(),
            "email": request.form.get("email", "").strip(),
            "password": request.form.get("password", "").strip(),
            "confirm_password": request.form.get("confirm_password", "").strip(),
            "biography": request.form.get("biography", "").strip(),
            "date_of_birth": request.form.get("date_of_birth", "").strip(),
            # "date_of_death": request.form.get("date_of_death", "").strip(),
            # "website": request.form.get("website", "").strip()
        }

        # Validation
        if not form_data["name"] or len(form_data["name"]) < 3:
            errors["name"] = "Name must be at least 3 characters long."

        if form_data["gender"] not in ["Male", "Female", "Other"]:
            errors["gender"] = "Please select a valid gender."
        
        if not form_data["email"]:
            errors["email"] = "Email is required."
        
        if not form_data["biography"] or len(form_data["biography"]) < 50:
            errors["biography"] = "Biography must be at least 50 characters long."
        elif len(form_data["biography"]) > 2000:
            errors["biography"] = "Biography must not exceed 2000 characters."
        
        
        dob = form_data["date_of_birth"]

        if dob:
            try:
                dob_date = datetime.strptime(dob, "%Y-%m-%d")
                today = datetime.today()

                age = today.year - dob_date.year - (
                    (today.month, today.day) < (dob_date.month, dob_date.day)
                )

                if age < 18:
                    errors["date_of_birth"] = "You must be at least 18 years old to register as an author."

            except ValueError:
                errors["date_of_birth"] = "Invalid date format."


        
        # Password validation
        password_error = validate_password(form_data["password"])
        if password_error:
            errors["password"] = password_error
        elif form_data["password"] != form_data["confirm_password"]:
            errors["confirm_password"] = "Passwords do not match."

        # Date validation
        # if form_data["date_of_birth"] and form_data["date_of_death"]:
        #     try:
        #         from datetime import datetime
        #         dob = datetime.strptime(form_data["date_of_birth"], "%Y-%m-%d")
        #         dod = datetime.strptime(form_data["date_of_death"], "%Y-%m-%d")
        #         if dod <= dob:
        #             errors["date_of_death"] = "Date of death must be after date of birth."
        #     except ValueError:
        #         errors["date_of_birth"] = "Invalid date format."

        if errors:
            return render_template("author_register.html", 
                                 form_data=form_data, 
                                 errors=errors,
                                 today=date.today().isoformat())

        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)

            # Check if email already exists in authors table
            cursor.execute("SELECT * FROM authors WHERE email=%s", (form_data["email"],))

            if cursor.fetchone():
                errors["email"] = "This email is already registered as an author."
                conn.close()
                return render_template("author_register.html", 
                                     form_data=form_data, 
                                     errors=errors,
                                     today=date.today().isoformat())

            # Hash password
            hashed_pw = generate_password_hash(form_data["password"])

            cursor.execute("SELECT status FROM author_requests WHERE email=%s", (form_data["email"],))
            existing = cursor.fetchone()

            if existing:
                errors["email"] = "An author request with this email already exists."
                conn.close()
                return render_template(
                    "author_register.html",
                    form_data=form_data,
                    errors=errors,
                    today=date.today().isoformat()
                )

            # Insert into author_requests table
            cursor.execute("""
                INSERT INTO author_requests 
                (name, gender, email, password_hash, biography, date_of_birth)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                form_data["name"],
                form_data["gender"],
                form_data["email"],
                hashed_pw,
                form_data["biography"],
                form_data["date_of_birth"] or None
            ))
            
            conn.commit()
            # author_id = cursor.lastrowid
            conn.close()

            # Set session for author
            # session["author_id"] = author_id
            # session["author_name"] = form_data["name"]
            # session["author_email"] = form_data["email"]
            # session["user_type"] = "author"  # Distinguish from regular users

            flash("Your author request has been submitted. Please wait for admin approval.", "info")
            return redirect(url_for("author_pending"))

        except Error as e:
            errors["database"] = str(e)
            return render_template("author_register.html", 
                                 form_data=form_data, 
                                 errors=errors,
                                 today=date.today().isoformat())

    return render_template("author_register.html", 
                         form_data=form_data, 
                         errors=errors,
                         today=date.today().isoformat())

# -------------------------
# request Pending page
# -------------------------

@app.route("/author/pending")
def author_pending():
    return render_template("author_pending.html")

# -------------------------
# author details
# -------------------------
@app.route("/author/<int:author_id>")
def author_details(author_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Author info
    cursor.execute("""
        SELECT 
            author_id,
            name,
            gender,
            biography,
            date_of_birth,
            date_of_death,
            profile_image_url
        FROM authors
        WHERE author_id = %s
    """, (author_id,))
    author = cursor.fetchone()

    if not author:
        cursor.close()
        conn.close()
        abort(404)

    # Books by this author
    cursor.execute("""
        SELECT 
            b.book_id,
            b.title,
            b.cover_image_url,
            b.published_year,
            ROUND(AVG(r.ratings),1) AS avg_rating
        FROM books b
        LEFT JOIN reviews r ON b.book_id = r.book_id
        WHERE b.author_id = %s
        GROUP BY b.book_id
        ORDER BY b.published_year DESC
    """, (author_id,))
    books = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "author_details.html",
        author=author,
        books=books
    )

# -------------------------
# Author Login
# -------------------------
@app.route("/author_login", methods=["GET", "POST"])
def author_login():
    form_data = {}
    errors = {}

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()

        # ... (validation logic) ...

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM authors WHERE email=%s", (email,))
        author = cursor.fetchone()

        # print(f"DEBUG: Session Author ID: {author}")

        # print(check_password_hash(author["password_hash"], password) )

        # In author_login route:
        if author and author["password_hash"] and check_password_hash(author["password_hash"], password):
            session.clear()
            # Ensure 'author_id' matches your SQL column name exactly
            session["author_id"] = author["author_id"] 
            session["author_name"] = author["name"]
            session["user_type"] = "author"
            # session.modified = True 
            # print(f"DEBUG: Session User Type: {session.get('user_type')}")
            # print(f"DEBUG: Session Author ID: {session.get('author_id')}")
            return redirect(url_for("author_dashboard"))

        # If not in authors → check pending requests
        cursor.execute("SELECT status FROM author_requests WHERE email=%s", (email,))
        req = cursor.fetchone()

        conn.close()

        if req:
            if req["status"] == "pending":
                return redirect(url_for("author_pending"))
            elif req["status"] == "rejected":
                flash("Your author request was rejected. Please check your email.", "error")
                return redirect(url_for("author_login"))

        errors["email"] = "Invalid email or password."

    return render_template("author_login.html", form_data=form_data, errors=errors)

# -------------------------
# Author Logout
# -------------------------
@app.route("/author_logout")
def author_logout():
    session.pop("author_id", None)
    session.pop("author_name", None)
    session.pop("author_email", None)
    session.pop("user_type", None)
    flash("You have been logged out.", "info")
    return redirect(url_for("author_login"))


# -------------------------
# admin view author request
# -------------------------
@app.route("/admin/author_requests")
def admin_author_requests():
    if session.get("role", "").lower() != "admin":
        abort(403)

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM author_requests WHERE status='pending'")
    requests = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template("admin_author_requests.html", requests=requests)

# accept author request
@app.route("/admin/author_requests/approve/<int:request_id>", methods=["POST"])
def approve_author(request_id):
    if session.get("role", "").lower() != "admin":
        abort(403)

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM author_requests WHERE request_id=%s", (request_id,))
    req = cursor.fetchone()

    if not req:
        flash("Author request not found or already processed.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("admin_author_requests"))

    cursor.execute("SELECT author_id FROM authors WHERE email=%s", (req["email"],))
    if cursor.fetchone():
        flash("Author with this email already exists.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("admin_author_requests"))

    cursor.execute("""
        INSERT INTO authors (name, gender, email, password_hash, biography, date_of_birth)
        VALUES (%s,%s,%s,%s,%s, %s)
    """, (
        req["name"], req["gender"], req["email"], req["password_hash"],
        req["biography"], req["date_of_birth"]
    ))

    cursor.execute("""
        UPDATE author_requests SET status='approved', reviewed_at=NOW()
        WHERE request_id=%s
    """, (request_id,))

    send_email(
        req["email"],
        "Author Registration Approved – ReadNext",
        "Congratulations! Your author account has been approved. You can now log in."
    )

    conn.commit()
    cursor.close()
    conn.close()

    return redirect(url_for("admin_author_requests"))

# reject author request
@app.route("/admin/author_requests/reject/<int:request_id>", methods=["POST"])
def reject_author(request_id):
    if session.get("role", "").lower() != "admin":
        abort(403)

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        UPDATE author_requests SET status='rejected', reviewed_at=NOW()
        WHERE request_id=%s
    """, (request_id,))

    cursor.execute("SELECT email FROM author_requests WHERE request_id=%s", (request_id,))
    email = cursor.fetchone()["email"]

    send_email(
        email,
        "Author Registration Rejected – ReadNext",
        "We regret to inform you that your author request was not approved."
    )

    conn.commit()
    cursor.close()
    conn.close()

    return redirect(url_for("admin_author_requests"))


# -------------------------
# Update Author Dashboard to require authentication
# -------------------------
@app.route("/author_dashboard")
def author_dashboard():
    # print(f"DEBUG: Session User Type: {session.get('user_type')}")
    # print(f"DEBUG: Session Author ID: {session.get('author_id')}")
    """Dashboard for authors to view their books, reviews, and statistics"""
    # Check if logged in as author
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author to access the dashboard.", "error")
        return redirect(url_for("author_login"))
    
    author_id = session["author_id"]
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get author information
    cursor.execute("""
        SELECT author_id, name, email, biography, date_of_birth, date_of_death, created_at,
               profile_image_url
        FROM authors
        WHERE author_id = %s
    """, (author_id,))
    author = cursor.fetchone()
    
    if not author:
        flash("Author profile not found.", "error") #
        session.clear()
        return redirect(url_for("author_login")) #
    if session.get("user_type") != "author":
        flash("Please log in as an author.", "error")
        return redirect(url_for("author_login"))

    author_id = session.get("author_id")
    if not author_id:
        session.pop("author_id", None)
        session.pop("author_name", None)
        session.pop("author_email", None)
        session.pop("user_type", None)
        return redirect(url_for("author_login"))

    
    # author_id = session["author_id"]
    # author_id = 1

    # conn = get_db_connection()
    # cursor = conn.cursor(dictionary=True)
    
    # Get author information
    # cursor.execute("""
    #     SELECT author_id, name, email, biography, date_of_birth, date_of_death, 
    #            website, created_at
    #     FROM authors
    #     WHERE author_id = %s
    # """, (author_id,))
    # author = cursor.fetchone()
    
    if not author:
        flash("Author profile not found.", "error")
        session.clear()
        return redirect(url_for("author_login"))
    
    # Get author's books with statistics
    cursor.execute("""
        SELECT 
            b.book_id,
            b.title,
            b.published_year,
            b.cover_image_url,
            b.series_order,
            MAX(s.name) AS series_name,
            GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres,
            COALESCE(AVG(r.ratings), 0) AS avg_rating,
            COUNT(DISTINCT r.review_id) AS review_count,
            COUNT(DISTINCT usb.shelf_id) AS shelf_count
        FROM books b
        LEFT JOIN series s ON b.series_id = s.series_id
        LEFT JOIN book_genres bg ON b.book_id = bg.book_id
        LEFT JOIN genres g ON bg.genre_id = g.genre_id
        LEFT JOIN reviews r ON b.book_id = r.book_id
        LEFT JOIN user_shelf_books usb ON b.book_id = usb.book_id
        WHERE b.author_id = %s
        GROUP BY b.book_id
        ORDER BY b.published_year DESC
    """, (author_id,))
    books = cursor.fetchall()
    
    # Get total statistics
    cursor.execute("SELECT COUNT(*) AS total FROM books WHERE author_id = %s", (author_id,))
    total_books = cursor.fetchone()['total']
    
    cursor.execute("""
        SELECT COUNT(*) AS total 
        FROM reviews r
        JOIN books b ON r.book_id = b.book_id
        WHERE b.author_id = %s
    """, (author_id,))
    total_reviews = cursor.fetchone()['total']
    
    cursor.execute("""
        SELECT AVG(r.ratings) AS avg
        FROM reviews r
        JOIN books b ON r.book_id = b.book_id
        WHERE b.author_id = %s AND r.ratings IS NOT NULL
    """, (author_id,))
    avg_rating = cursor.fetchone()['avg'] or 0
    
    cursor.execute("""
        SELECT COUNT(DISTINCT usb.shelf_id) AS total
        FROM user_shelf_books usb
        JOIN books b ON usb.book_id = b.book_id
        WHERE b.author_id = %s
    """, (author_id,))
    total_readers = cursor.fetchone()['total']

    # Series that have at least one book by this author
    cursor.execute("""
        SELECT s.series_id, s.name, s.description, COUNT(b.book_id) AS book_count
        FROM series s
        JOIN books b ON b.series_id = s.series_id
        WHERE b.author_id = %s
        GROUP BY s.series_id
        ORDER BY s.name
    """, (author_id,))
    author_series = cursor.fetchall()

    # Get recent reviews
    cursor.execute("""
        SELECT 
            r.ratings,
            r.review_text,
            r.review_date,
            u.username,
            b.title AS book_title,
            b.book_id
        FROM reviews r
        JOIN users u ON r.user_id = u.user_id
        JOIN books b ON r.book_id = b.book_id
        WHERE b.author_id = %s
        ORDER BY r.review_date DESC
        LIMIT 5
    """, (author_id,))
    recent_reviews = cursor.fetchall()
    
    # ---- ML: how positive are the written reviews? ----
    positive_pct = None
    try:
        model = author_insights.get_model(get_db_connection)
        if model:
            cursor.execute("""
                SELECT r.book_id, r.review_text
                FROM reviews r JOIN books b ON b.book_id = r.book_id
                WHERE b.author_id = %s AND r.review_text <> ''
            """, (author_id,))
            rows = cursor.fetchall()
            if rows:
                labels = list(model.predict([r["review_text"] for r in rows]))
                positive_pct = author_insights.positive_percent(labels)
                for book in books:            # per-book badge (needs 3+ written reviews)
                    mine = [l for r, l in zip(rows, labels) if r["book_id"] == book["book_id"]]
                    book["positive_pct"] = author_insights.positive_percent(mine) if len(mine) >= 3 else None
    except Exception as e:
        print("ML error (author_dashboard):", e)

    cursor.close()
    conn.close()
    
    return render_template("author_dashboard.html",
                         author=author,
                         books=books,
                         total_books=total_books,
                         total_reviews=total_reviews,
                         avg_rating=round(avg_rating, 2),
                         total_readers=total_readers,
                         recent_reviews=recent_reviews,
                         author_series=author_series,
                         positive_pct=positive_pct)


# -------------------------
# Author Profile Edit
# -------------------------
@app.route("/author_profile/edit", methods=["GET", "POST"])
def edit_author_profile():
    print(f"DEBUG: Session User Type: {session.get('user_type')}")
    print(f"DEBUG: Session Author ID: {session.get('author_id')}")
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author.", "error")
        return redirect(url_for("author_login"))
    
    author_id = session["author_id"]
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        biography = request.form.get("biography", "").strip()
        # website = request.form.get("website", "").strip()
        
        errors = {}
        if not name or len(name) < 3:
            errors["name"] = "Name must be at least 3 characters."
        if not biography or len(biography) < 50:
            errors["biography"] = "Biography must be at least 50 characters."
        
        if not errors:
            cursor.execute("""
                UPDATE authors 
                SET name=%s, biography=%s
                WHERE author_id=%s
            """, (name, biography or None, author_id))
            conn.commit()
            
            session["author_name"] = name
            flash("Profile updated successfully!", "success")
            conn.close()
            return redirect(url_for("author_dashboard"))
        
        conn.close()
        return render_template("edit_author_profile.html", errors=errors, 
                             author={"name": name, "biography": biography})
    
    cursor.execute("SELECT * FROM authors WHERE author_id=%s", (author_id,))
    author = cursor.fetchone()
    conn.close()
    
    return render_template("edit_author_profile.html", author=author, errors={})


# -------------------------
# Add books
# -------------------------

@app.route("/add_book", methods=["GET", "POST"])
def add_book():
    """Allow authors to add new books"""
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author to add books.", "error")
        return redirect(url_for("author_login"))
    
    author_id = session["author_id"]
    form_data = {}
    errors = {}
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get author information
    cursor.execute("SELECT author_id, name, email FROM authors WHERE author_id = %s", (author_id,))
    author = cursor.fetchone()
    
    if not author:
        flash("Author profile not found.", "error")
        session.clear()
        return redirect(url_for("author_login"))
    
    # Fetch genres and series for the form
    cursor.execute("SELECT genre_id, genre_name FROM genres ORDER BY genre_name")
    genres = cursor.fetchall()

    # Only show series that belong to this author
    cursor.execute("SELECT series_id, name FROM series ORDER BY name")
    all_series = cursor.fetchall()
    
    if request.method == "POST":
        # Collect form data
        form_data = {
            "title": request.form.get("title", "").strip(),
            "published_year": request.form.get("published_year", "").strip(),
            "language": request.form.get("language", "").strip(),
            "isbn": request.form.get("isbn", "").strip(),
            "series_id": request.form.get("series_id", "").strip(),
            "description": request.form.get("description", "").strip(),
            "cover_image_url": request.form.get("cover_image_url", "").strip(),
            "genres": request.form.getlist("genres")
        }
        
        # Validation
        if not form_data["title"] or len(form_data["title"]) < 2:
            errors["title"] = "Title must be at least 2 characters long."
        
        if not form_data["published_year"]:
            errors["published_year"] = "Published year is required."
        else:
            try:
                year = int(form_data["published_year"])
                if year < 1000 or year > 2030:
                    errors["published_year"] = "Please enter a valid year between 1000 and 2030."
            except ValueError:
                errors["published_year"] = "Please enter a valid year."
        
        if not form_data["language"]:
            errors["language"] = "Language is required."
        elif form_data["language"] not in ["English", "Hindi", "Gujarati", "Marathi"]:
            errors["language"] = "Please select a valid language."
        
        if not form_data["description"] or len(form_data["description"]) < 50:
            errors["description"] = "Description must be at least 50 characters long."
        elif len(form_data["description"]) > 2000:
            errors["description"] = "Description must not exceed 2000 characters."
        
        if not form_data["genres"] or len(form_data["genres"]) == 0:
            errors["genres"] = "Please select at least one genre."
        
        # If no errors, insert the book
        if not errors:
            try:
                # Insert book
                cursor.execute("""
                    INSERT INTO books 
                    (title, author_id, series_id, published_year, language, description, cover_image_url, isbn)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    form_data["title"],
                    author_id,
                    form_data["series_id"] if form_data["series_id"] else None,
                    form_data["published_year"],
                    form_data["language"],
                    form_data["description"],
                    form_data["cover_image_url"] if form_data["cover_image_url"] else None,
                    form_data["isbn"] if form_data["isbn"] else None
                ))
                
                book_id = cursor.lastrowid
                
                # Insert book genres
                for genre_id in form_data["genres"]:
                    cursor.execute("""
                        INSERT INTO book_genres (book_id, genre_id)
                        VALUES (%s, %s)
                    """, (book_id, genre_id))
                
                conn.commit()
                cursor.close()
                conn.close()
                
                flash(f"Book '{form_data['title']}' has been successfully added to your library!", "success")
                return redirect(url_for("author_dashboard"))
                
            except Error as e:
                conn.rollback()
                errors["database"] = f"Database error: {str(e)}"
    
    cursor.close()
    conn.close()
    
    return render_template("add_book.html",
                         author=author,
                         form_data=form_data,
                         errors=errors,
                         genres=genres,
                         all_series=all_series)



# -------------------------
# Author: Add Series
# -------------------------
@app.route("/author/series/add", methods=["GET", "POST"])
def author_add_series():
    """Allow authors to introduce a new book series"""
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author to add a series.", "error")
        return redirect(url_for("author_login"))

    author_id = session["author_id"]
    errors = {}
    form_data = {}

    if request.method == "POST":
        form_data = {
            "name": request.form.get("name", "").strip(),
            "description": request.form.get("description", "").strip(),
        }

        if not form_data["name"] or len(form_data["name"]) < 2:
            errors["name"] = "Series name must be at least 2 characters long."

        if not form_data["description"] or len(form_data["description"]) < 20:
            errors["description"] = "Description must be at least 20 characters long."
        elif len(form_data["description"]) > 1000:
            errors["description"] = "Description must not exceed 1000 characters."

        if not errors:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)

            # Duplicate check
            cursor.execute(
                "SELECT series_id FROM series WHERE LOWER(name) = LOWER(%s)",
                (form_data["name"],)
            )
            if cursor.fetchone():
                errors["name"] = "A series with this name already exists."
            else:
                try:
                    cursor.execute(
                        "INSERT INTO series (name, description) VALUES (%s, %s)",
                        (form_data["name"], form_data["description"])
                    )
                    conn.commit()
                    flash(f"Series '{form_data['name']}' has been created successfully! You can now add books to it.", "success")
                    cursor.close()
                    conn.close()
                    return redirect(url_for("author_dashboard"))
                except Exception as e:
                    conn.rollback()
                    errors["database"] = f"Database error: {str(e)}"

            cursor.close()
            conn.close()

    return render_template("author_add_series.html", form_data=form_data, errors=errors)


# -------------------------
# Author: Edit Book
# -------------------------
@app.route("/author/books/edit/<int:book_id>", methods=["GET", "POST"])
def author_edit_book(book_id):
    """Allow authors to edit their own books with validation"""
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author.", "error")
        return redirect(url_for("author_login"))

    author_id = session["author_id"]
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # 1. Fetch the book and verify ownership
    cursor.execute("SELECT * FROM books WHERE book_id = %s AND author_id = %s", (book_id, author_id))
    book = cursor.fetchone()

    if not book:
        flash("Book not found or access denied.", "error")
        conn.close()
        return redirect(url_for("author_dashboard"))

    errors = {}

    if request.method == "POST":
        # 2. Collect Data
        title = request.form.get("title", "").strip()
        pub_year = request.form.get("published_year", "").strip()
        language = request.form.get("language", "").strip()
        description = request.form.get("description", "").strip()
        isbn = request.form.get("isbn", "").strip()
        series_id = request.form.get("series_id") or None
        cover_url = request.form.get("cover_image_url", "").strip()
        selected_genres = request.form.getlist("genres")

        # 3. Simple Validation
        if not title: errors["title"] = "Title is required."
        if not pub_year: errors["published_year"] = "Year is required."
        if not language: errors["language"] = "Language is required."
        if len(description) < 50: errors["description"] = "Description must be at least 50 characters."
        if not selected_genres: errors["genres"] = "Select at least one genre."

        if not errors:
            try:
                # 4. Update Book Info
                cursor.execute("""
                    UPDATE books 
                    SET title=%s, published_year=%s, language=%s, description=%s, 
                        isbn=%s, series_id=%s, cover_image_url=%s
                    WHERE book_id=%s AND author_id=%s
                """, (title, pub_year, language, description, isbn, series_id, cover_url, book_id, author_id))

                # 5. Update Genres (Delete then Insert)
                cursor.execute("DELETE FROM book_genres WHERE book_id = %s", (book_id,))
                for gid in selected_genres:
                    cursor.execute("INSERT INTO book_genres (book_id, genre_id) VALUES (%s, %s)", (book_id, gid))

                conn.commit()
                flash("Book updated successfully!", "success")
                return redirect(url_for("author_dashboard"))
            except Exception as e:
                conn.rollback()
                errors["database"] = f"Database error: {str(e)}"

    # 6. Data for the form (GET or failed POST)
    cursor.execute("SELECT genre_id, genre_name FROM genres ORDER BY genre_name")
    genres = cursor.fetchall()

    # Only show series belonging to this author
    cursor.execute("SELECT series_id, name FROM series ORDER BY name")
    all_series = cursor.fetchall()

    # Get currently checked genres for this book
    cursor.execute("SELECT genre_id FROM book_genres WHERE book_id = %s", (book_id,))
    selected_genre_ids = [row["genre_id"] for row in cursor.fetchall()]

    cursor.close()
    conn.close()

    return render_template("author_edit_book.html", 
                           book=book, 
                           genres=genres, 
                           all_series=all_series, 
                           selected_genre_ids=selected_genre_ids,
                           errors=errors)

# -------------------------
# Author: Delete Book
# -------------------------
@app.route("/author/books/delete/<int:book_id>", methods=["POST"])
def author_delete_book(book_id):
    """Allow authors to delete their own books"""
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author to delete books.", "error")
        return redirect(url_for("author_login"))

    author_id = session["author_id"]

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Verify ownership
    cursor.execute(
        "SELECT title FROM books WHERE book_id=%s AND author_id=%s",
        (book_id, author_id)
    )
    book = cursor.fetchone()

    if not book:
        flash("Book not found or you don't have permission to delete it.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("author_dashboard"))

    try:
        # Delete child records first to avoid FK constraint errors
        cursor.execute("DELETE FROM book_genres WHERE book_id=%s", (book_id,))
        cursor.execute("DELETE FROM reviews WHERE book_id=%s", (book_id,))
        cursor.execute("DELETE FROM user_shelf_books WHERE book_id=%s", (book_id,))
        cursor.execute("DELETE FROM user_book_views WHERE book_id=%s", (book_id,))
        cursor.execute("DELETE FROM books WHERE book_id=%s AND author_id=%s", (book_id, author_id))

        conn.commit()
        flash(f"Book '{book['title']}' has been deleted successfully.", "success")

    except Exception as e:
        conn.rollback()
        flash(f"Error deleting book: {str(e)}", "error")

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("author_dashboard"))


# -------------------------
# Author: View Book Detail
# -------------------------
@app.route("/author/books/view/<int:book_id>")
def author_view_book(book_id):
    """Allow authors to view full details of their own book"""
    if "author_id" not in session or session.get("user_type") != "author":
        flash("Please log in as an author to view book details.", "error")
        return redirect(url_for("author_login"))

    author_id = session["author_id"]

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch book and verify ownership
    cursor.execute("""
        SELECT
            b.book_id, b.title, b.published_year, b.language, b.isbn,
            b.description, b.cover_image_url,
            s.name AS series_name,
            GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres,
            COALESCE(ROUND(AVG(r.ratings), 1), 0) AS avg_rating,
            COUNT(DISTINCT r.review_id) AS review_count,
            COUNT(DISTINCT usb.shelf_id) AS shelf_count
        FROM books b
        LEFT JOIN series s ON b.series_id = s.series_id
        LEFT JOIN book_genres bg ON b.book_id = bg.book_id
        LEFT JOIN genres g ON bg.genre_id = g.genre_id
        LEFT JOIN reviews r ON b.book_id = r.book_id
        LEFT JOIN user_shelf_books usb ON b.book_id = usb.book_id
        WHERE b.book_id = %s AND b.author_id = %s
        GROUP BY b.book_id
    """, (book_id, author_id))
    book = cursor.fetchone()

    if not book:
        flash("Book not found or you don't have permission to view it.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("author_dashboard"))

    # Fetch all reviews for this book
    cursor.execute("""
        SELECT r.ratings, r.review_text, r.review_date, u.username
        FROM reviews r
        JOIN users u ON r.user_id = u.user_id
        WHERE r.book_id = %s
        ORDER BY r.review_date DESC
    """, (book_id,))
    reviews = cursor.fetchall()

    # Rating breakdown (1–5 stars)
    cursor.execute("""
        SELECT ratings, COUNT(*) AS cnt
        FROM reviews
        WHERE book_id = %s AND ratings IS NOT NULL
        GROUP BY ratings
        ORDER BY ratings DESC
    """, (book_id,))
    rating_breakdown = {row["ratings"]: row["cnt"] for row in cursor.fetchall()}

    # ---- ML: is each written review positive, neutral or negative? ----
    positive_pct = None
    try:
        model = author_insights.get_model(get_db_connection)
        written = [r for r in reviews if r["review_text"]]
        if model and written:
            labels = list(model.predict([r["review_text"] for r in written]))
            for r, label in zip(written, labels):
                r["sentiment"] = label
            if len(written) >= 3:             # a percentage is only reliable with 3+ reviews
                positive_pct = author_insights.positive_percent(labels)
    except Exception as e:
        print("ML error (author_view_book):", e)

    cursor.close()
    conn.close()

    return render_template("author_view_book.html",
                           book=book,
                           reviews=reviews,
                           rating_breakdown=rating_breakdown,
                           positive_pct=positive_pct)


# -------------------------
# Admin Analytics
# -------------------------

# Add this route to your app.py
@app.route("/admin/analytics")
def admin_analytics():
    if session.get("role", "").lower() != "admin":
        flash("Access denied. Admins only.")
        return redirect(url_for("home"))

    time_range = request.args.get('time_range', 'month')

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    now = datetime.now()

    # ---------- basic stats ----------
    cursor.execute("SELECT COUNT(*) AS total FROM users")
    total_users = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM books")
    total_books = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM authors")
    total_authors = cursor.fetchone()["total"]

    cursor.execute("SELECT COUNT(*) AS total FROM reviews")
    total_reviews = cursor.fetchone()["total"]

    cursor.execute("SELECT AVG(ratings) AS avg FROM reviews WHERE ratings IS NOT NULL")
    avg_rating = cursor.fetchone()["avg"] or 0

    cursor.execute("SELECT COUNT(*) AS total FROM genres")
    total_genres = cursor.fetchone()["total"]

    # New users in last 30 days
    cursor.execute("""
        SELECT COUNT(*) AS total FROM users
        WHERE join_date >= DATE_SUB(NOW(), INTERVAL 30 DAY)
    """)
    new_users = cursor.fetchone()["total"]
    new_users_percent = round((new_users / total_users * 100) if total_users > 0 else 0, 1)

    # Active authors (who have books)
    cursor.execute("SELECT COUNT(DISTINCT author_id) AS total FROM books")
    active_authors = cursor.fetchone()["total"]

    # Charts for the PDF export
    generate_charts(cursor, time_range)

    # ---------- most popular books ----------
    cursor.execute("""
        SELECT
            b.book_id,
            b.title,
            a.name AS author,
            b.cover_image_url,
            COALESCE(sh.shelf_count, 0)  AS shelf_count,
            COALESCE(rv.review_count, 0) AS review_count,
            COALESCE(vw.view_count, 0)   AS view_count,
            (COALESCE(sh.shelf_count, 0) * 3
             + COALESCE(rv.review_count, 0) * 2
             + COALESCE(vw.view_count, 0)) AS popularity_score
        FROM books b
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN (
            SELECT book_id, COUNT(DISTINCT shelf_id) AS shelf_count
            FROM user_shelf_books
            GROUP BY book_id
        ) sh ON sh.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS review_count
            FROM reviews
            GROUP BY book_id
        ) rv ON rv.book_id = b.book_id
        LEFT JOIN (
            SELECT book_id, COUNT(*) AS view_count
            FROM user_book_views
            GROUP BY book_id
        ) vw ON vw.book_id = b.book_id
        HAVING popularity_score > 0
        ORDER BY popularity_score DESC, b.title ASC
        LIMIT 10
    """)
    popular_books = cursor.fetchall()

    # ---------- most active users ----------
    cursor.execute("""
        SELECT
            u.username,
            u.join_date,
            COUNT(DISTINCT r.review_id) AS review_count,
            COUNT(DISTINCT usb.book_id) AS shelf_count
        FROM users u
        LEFT JOIN reviews r ON u.user_id = r.user_id
        LEFT JOIN shelves s ON u.user_id = s.user_id
        LEFT JOIN user_shelf_books usb ON s.shelf_id = usb.shelf_id
        WHERE u.role != 'Admin'
        GROUP BY u.user_id
        ORDER BY review_count DESC, shelf_count DESC
        LIMIT 10
    """)
    active_users = cursor.fetchall()

    # Pending author requests
    cursor.execute("SELECT COUNT(*) AS total FROM author_requests WHERE status='pending'")
    pending_requests = cursor.fetchone()["total"]

    # ---------- genre donut: top N genres + "Others" ----------
    GENRE_TOP_N = 10        # <-- change this to show more / fewer genres

    cursor.execute("""
        SELECT g.genre_name, COUNT(bg.book_id) AS book_count
        FROM genres g
        JOIN book_genres bg ON g.genre_id = bg.genre_id
        GROUP BY g.genre_id, g.genre_name
        ORDER BY book_count DESC, g.genre_name ASC
    """)
    genre_rows = cursor.fetchall()

    palette = [
        "#667eea", "#f093fb", "#4facfe", "#43e97b", "#feca57",
        "#fa709a", "#ff6b6b", "#a29bfe", "#00d2d3", "#f97316",
        "#14b8a6", "#e879f9", "#84cc16", "#38bdf8", "#fb7185",
    ]

    slices = [(r["genre_name"], r["book_count"]) for r in genre_rows[:GENRE_TOP_N]]
    others = sum(r["book_count"] for r in genre_rows[GENRE_TOP_N:])
    if others:
        slices.append(("Others", others))

    genre_total = sum(c for _, c in slices) or 1
    circumference = 238.76          # 2 * pi * r (r = 38)
    genre_slices = []
    offset = 0
    for i, (name, count) in enumerate(slices):
        length = count / genre_total * circumference
        genre_slices.append({
            "name": name,
            "count": count,
            "pct": round(count / genre_total * 100, 1),
            "dash": round(length, 2),
            "offset": round(-offset, 2),
            "color": "#b0b5c3" if name == "Others" else palette[i % len(palette)],
        })
        offset += length

    # ---------- language meters ----------
    cursor.execute("""
        SELECT COALESCE(language, 'Not set') AS language, COUNT(*) AS book_count
        FROM books
        GROUP BY language
        ORDER BY book_count DESC
    """)
    lang_rows = cursor.fetchall()
    lang_total = sum(r["book_count"] for r in lang_rows) or 1
    language_stats = [{
        "name": r["language"],
        "count": r["book_count"],
        "pct": round(r["book_count"] / lang_total * 100),
    } for r in lang_rows]

    # ---------- last 6 calendar months (oldest first) ----------
    month_keys, month_labels = [], []
    y, mo = now.year, now.month
    for _ in range(6):
        month_keys.append(f"{y}-{mo:02d}")
        month_labels.append(date(y, mo, 1).strftime("%b").upper())
        mo -= 1
        if mo == 0:
            mo, y = 12, y - 1
    month_keys.reverse()
    month_labels.reverse()

    cursor.execute("""
        SELECT DATE_FORMAT(join_date, '%Y-%m') AS m, COUNT(*) AS c
        FROM users
        WHERE join_date >= DATE_SUB(NOW(), INTERVAL 7 MONTH)
        GROUP BY DATE_FORMAT(join_date, '%Y-%m')
    """)
    users_by_month = {r["m"]: r["c"] for r in cursor.fetchall()}

    cursor.execute("""
        SELECT DATE_FORMAT(review_date, '%Y-%m') AS m,
               COUNT(*) AS c, AVG(ratings) AS avg_rating
        FROM reviews
        WHERE review_date >= DATE_SUB(NOW(), INTERVAL 7 MONTH)
        GROUP BY DATE_FORMAT(review_date, '%Y-%m')
    """)
    reviews_by_month = {r["m"]: r for r in cursor.fetchall()}

    user_vals = [int(users_by_month.get(k, 0)) for k in month_keys]
    review_vals = [int(reviews_by_month[k]["c"]) if k in reviews_by_month else 0
                   for k in month_keys]
    review_avgs = [round(float(reviews_by_month[k]["avg_rating"]), 1)
                   if k in reviews_by_month and reviews_by_month[k]["avg_rating"] else 0
                   for k in month_keys]

    # Area chart geometry (SVG viewBox 800 x 280, baseline y=270, top y=45)
    def build_series(values):
        peak = max(values) or 1
        step = 740 / (len(values) - 1)
        pts = [(round(40 + i * step), round(270 - v / peak * 225), v)
               for i, v in enumerate(values)]
        line = "M " + " L ".join(f"{x} {yy}" for x, yy, _ in pts)
        area = line + " L 780 270 L 40 270 Z"
        return {"points": pts, "line": line, "area": area, "peak": max(values)}

    growth_chart = {
        "labels": month_labels,
        "reviews": build_series(review_vals),
        "users": build_series(user_vals),
    }

    # Monthly review bars
    max_reviews = max(review_vals) or 1
    review_bars = [{
        "label": month_labels[i],
        "count": review_vals[i],
        "avg": review_avgs[i],
        "height": max(4, round(review_vals[i] / max_reviews * 100)) if review_vals[i] else 4,
    } for i in range(6)]
    reviews_6m = sum(review_vals)

    # Busiest month (count + month name)
    peak_month_reviews = max(review_vals)
    peak_month_label = (
        month_labels[review_vals.index(peak_month_reviews)]
        if peak_month_reviews > 0 else "-"
    )

    cursor.close()
    conn.close()

    return render_template("admin_analytics.html",
                           generated_at=now.strftime("%d %b %Y, %H:%M"),
                           new_users=new_users,
                           pending_requests=pending_requests,
                           genre_slices=genre_slices,
                           language_stats=language_stats,
                           growth_chart=growth_chart,
                           review_bars=review_bars,
                           reviews_6m=reviews_6m,
                           peak_month_reviews=peak_month_reviews,
                           peak_month_label=peak_month_label,
                           total_users=total_users,
                           total_books=total_books,
                           total_authors=total_authors,
                           total_reviews=total_reviews,
                           avg_rating=round(avg_rating, 1),
                           total_genres=total_genres,
                           new_users_percent=new_users_percent,
                           active_authors=active_authors,
                           popular_books=popular_books,
                           active_users=active_users,
                           time_range=time_range,
                           timestamp=int(datetime.now().timestamp()))# -------------------------
# Admin Reports
# -------------------------
@app.route("/admin/reports")
def admin_reports():
    if session.get("role", "").lower() != "admin":
        flash("Access denied. Admins only.")
        return redirect(url_for("home"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # 1. Total books
    cursor.execute("SELECT COUNT(*) AS total FROM books")
    total_books = cursor.fetchone()["total"]

    # 2. Books per genre
    cursor.execute("""
        SELECT g.genre_name, COUNT(bg.book_id) AS total_books
        FROM genres g
        LEFT JOIN book_genres bg ON g.genre_id = bg.genre_id
        GROUP BY g.genre_id, g.genre_name
        ORDER BY total_books DESC, g.genre_name
    """)
    books_per_genre = cursor.fetchall()

    # 3. Books per author (top 15)
    cursor.execute("""
        SELECT a.name AS author_name, COUNT(b.book_id) AS total_books
        FROM authors a
        LEFT JOIN books b ON a.author_id = b.author_id
        GROUP BY a.author_id, a.name
        ORDER BY total_books DESC, a.name
        LIMIT 15
    """)
    books_per_author = cursor.fetchall()

    # 4. Recently added books (latest book_id first)
    cursor.execute("""
        SELECT book_id, title, published_year
        FROM books
        ORDER BY book_id DESC
        LIMIT 10
    """)
    recent_books = cursor.fetchall()

    # 5. Genre gap analysis: searches vs books
    cursor.execute("""
        SELECT
            g.genre_name,
            COUNT(DISTINCT bg.book_id) AS total_books_in_db,
            (SELECT COUNT(*)
               FROM user_search_history h
              WHERE LOWER(h.search_query)
                    LIKE CONCAT('%', LOWER(g.genre_name), '%')) AS search_count
        FROM genres g
        LEFT JOIN book_genres bg ON g.genre_id = bg.genre_id
        GROUP BY g.genre_id, g.genre_name
        ORDER BY search_count DESC, total_books_in_db ASC
    """)
    gap_analysis = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template(
        "admin_reports.html",
        total_books=total_books,
        books_per_genre=books_per_genre,
        books_per_author=books_per_author,
        recent_books=recent_books,
        gap_analysis=gap_analysis
    )


def divider():
    return HRFlowable(width="100%", thickness=1, spaceBefore=10, spaceAfter=10)

def add_footer(canvas, doc):
    canvas.saveState()

    # Footer text (left)
    canvas.setFont('Helvetica', 9)
    canvas.drawString(inch, 0.5 * inch, "ReadNext Analytics Report - Confidential")

    # Page number (right)
    page_num = f"Page {doc.page}"
    canvas.drawRightString(7.5 * inch, 0.5 * inch, page_num)

    canvas.restoreState()

@app.route("/admin/export_analytics")
def export_analytics_pdf():
    if session.get("role", "").lower() != "admin":
        flash("Access denied.")
        return redirect(url_for("home"))

    time_range = request.args.get('time_range', 'month')

    # PDF file path
    pdf_path = os.path.join("static", "analytics_report.pdf")

    doc = SimpleDocTemplate(pdf_path, pagesize=letter)
    styles = getSampleStyleSheet()
    elements = []

    # logo
    logo_path = os.path.join("static", "images", "logo3.png")
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=1.2 * inch, height=1.2 * inch)
        logo.hAlign = 'CENTER'
        elements.append(logo)
        elements.append(Spacer(1, 10))

    # Title (big)
    elements.append(Paragraph("<b>ReadNext</b>", styles['Title']))
    elements.append(Spacer(1, 5))

    # Subtitle
    elements.append(Paragraph("Analytics Report", styles['Heading2']))
    elements.append(Spacer(1, 10))    

    # date
    current_date = datetime.now().strftime("%B %d, %Y")
    elements.append(Paragraph(f"{current_date}", styles['Normal']))

    elements.append(Spacer(1, 20))
    elements.append(divider())

    elements.append(Paragraph(
        "This report provides an overview of system analytics including user activity, " 
        "book distribution, and engagement trends.",
        styles['Normal']
    ))

    elements.append(Spacer(1, 20))
    elements.append(divider())

    elements.append(Paragraph("<b>Analytics Overview</b>", styles['Heading2']))
    elements.append(Spacer(1, 10))

    # add charts
    chart_folder = os.path.join("static", "charts")

    chart_files = [
        "genre_distribution.png",
        "language_distribution.png",
        "user_growth.png",
        "reviews_activity.png",
        "gender_distribution.png",
        "gender_distribution_author.png"
    ]

    chart_titles = {
        "genre_distribution.png": "Books Distribution by Genre",
        "language_distribution.png": "Books by Language",
        "user_growth.png": "User Growth Over Time",
        "reviews_activity.png": "Monthly Reviews Activity",
        "gender_distribution.png": "User Gender Distribution",
        "gender_distribution_author.png": "Author Gender Distribution"
    }

    for chart in chart_files:
        chart_path = os.path.join(chart_folder, chart)

        if os.path.exists(chart_path):
            title = chart_titles.get(chart, chart)

            elements.append(Paragraph(f"<b>{title}</b>", styles['Heading2']))
            elements.append(Spacer(1, 10))

            # elements.append(divider())

            img = Image(chart_path, width=5.5 * inch, height=3.5 * inch)
            elements.append(img)

            elements.append(Spacer(1, 25))

    # make pdf
    doc.build(elements, onFirstPage=add_footer, onLaterPages=add_footer)

    return send_file(pdf_path, as_attachment=True)

def generate_charts(cursor, time_range):
    """Generate all matplotlib charts and save them"""
    
    # creating charts directory if it doesn't exist
    chart_dir = os.path.join('static', 'charts')
    os.makedirs(chart_dir, exist_ok=True)
    
    # 1. Genre Distribution Pie Chart
    cursor.execute("""
        SELECT g.genre_name, COUNT(bg.book_id) AS book_count
        FROM genres g
        LEFT JOIN book_genres bg ON g.genre_id = bg.genre_id
        GROUP BY g.genre_id
        HAVING book_count > 0
        ORDER BY book_count DESC
        LIMIT 10
    """)
    genre_data = cursor.fetchall()
    
    plt.figure(figsize=(10, 8))
    labels = [row['genre_name'] for row in genre_data]
    sizes = [row['book_count'] for row in genre_data]
    colors = ['#667eea', '#f093fb', '#4facfe', '#43e97b', '#fa709a', 
              '#feca57', '#ff6b6b', '#a29bfe', '#5f27cd', '#00d2d3']
    
    plt.pie(sizes, labels=labels, colors=colors, autopct='%1.1f%%', 
            startangle=90, textprops={'fontsize': 10})
    plt.title('Books Distribution by Genre', fontsize=16, fontweight='bold', pad=20)
    plt.axis('equal')
    plt.tight_layout()
    plt.savefig(os.path.join(chart_dir, 'genre_distribution.png'), dpi=150, bbox_inches='tight')
    plt.close()
    
    # 2. Gender Distribution of user Pie Chart
    cursor.execute("""
        SELECT COALESCE(gender, 'Not Defined') AS gender, COUNT(*) AS user_count
        FROM users
        GROUP BY gender
        ORDER BY user_count DESC
    """)
    gender_data = cursor.fetchall()
    
    if gender_data:  # Only create chart if there's data
        plt.figure(figsize=(10, 8))
        labels = [row['gender'] for row in gender_data]
        sizes = [row['user_count'] for row in gender_data]
        colors = ['#4facfe', '#f093fb', '#43e97b', '#aaaaaa']  # Blue, Pink, Green, Grey (Not Defined)
        # explode = [0.05] * len(labels)  # Slight separation for all slices
        
        plt.pie(sizes, labels=labels, colors=colors[:len(labels)], autopct='%1.2f%%', 
                startangle=90, textprops={'fontsize': 12},
                shadow=True)
        plt.title('User Distribution by Gender', fontsize=16, fontweight='bold', pad=20)
        plt.axis('equal')
        plt.tight_layout()
        plt.savefig(os.path.join(chart_dir, 'gender_distribution.png'), dpi=150, bbox_inches='tight')
        plt.close()

    # 3. Gender Distribution of author Pie Chart
    cursor.execute("""
        SELECT COALESCE(gender, 'Not Defined') AS gender, COUNT(*) AS author_count
        FROM authors
        GROUP BY gender
        ORDER BY author_count DESC
    """)
    gender_data_author = cursor.fetchall()
    
    if gender_data_author:  # Only create chart if there's data
        plt.figure(figsize=(10, 8))
        labels = [row['gender'] for row in gender_data_author]
        sizes = [row['author_count'] for row in gender_data_author]
        colors = ['#4facfe', '#f093fb', '#43e97b', '#aaaaaa']  # Blue, Pink, Green, Grey (Not Defined)
        # explode = [0.05] * len(labels)  # Slight separation for all slices
        
        plt.pie(sizes, labels=labels, colors=colors[:len(labels)], autopct='%1.2f%%', 
                startangle=90, textprops={'fontsize': 12},
                shadow=True)
        plt.title('Author Distribution by Gender', fontsize=16, fontweight='bold', pad=20)
        plt.axis('equal')
        plt.tight_layout()
        plt.savefig(os.path.join(chart_dir, 'gender_distribution_author.png'), dpi=150, bbox_inches='tight')
        plt.close()
    
    # 4. Language Distribution Bar Chart
    cursor.execute("""
        SELECT language, COUNT(*) AS book_count
        FROM books
        GROUP BY language
        ORDER BY book_count DESC
    """)
    lang_data = cursor.fetchall()
    
    plt.figure(figsize=(10, 6))
    languages = [row['language'] for row in lang_data]
    counts = [row['book_count'] for row in lang_data]
    colors_lang = ['#667eea', '#f093fb', '#4facfe', '#43e97b']
    
    bars = plt.bar(languages, counts, color=colors_lang[:len(languages)], edgecolor='white', linewidth=2)
    plt.title('Books by Language', fontsize=16, fontweight='bold', pad=20)
    plt.xlabel('Language', fontsize=12, fontweight='bold')
    plt.ylabel('Number of Books', fontsize=12, fontweight='bold')
    plt.grid(axis='y', alpha=0.3, linestyle='--')
    
    # Add value labels on bars
    for bar in bars:
        height = bar.get_height()
        plt.text(bar.get_x() + bar.get_width()/2., height,
                f'{int(height)}',
                ha='center', va='bottom', fontsize=11, fontweight='bold')
    
    plt.tight_layout()
    plt.savefig(os.path.join(chart_dir, 'language_distribution.png'), dpi=150, bbox_inches='tight')
    plt.close()
    
    # 5. User Growth Over Time (Line Chart)
    cursor.execute("""
        SELECT 
            DATE_FORMAT(join_date, '%Y-%m') AS month,
            COUNT(*) AS user_count
        FROM users
        WHERE join_date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
        GROUP BY month
        ORDER BY month
    """)
    growth_data = cursor.fetchall()
    
    plt.figure(figsize=(12, 6))
    months = [row['month'] for row in growth_data]
    user_counts = [row['user_count'] for row in growth_data]
    
    # Cumulative sum
    cumulative = []
    total = 0
    for count in user_counts:
        total += count
        cumulative.append(total)
    
    plt.plot(months, cumulative, marker='o', linewidth=3, markersize=8, 
             color='#667eea', label='Total Users')
    plt.fill_between(months, cumulative, alpha=0.3, color='#667eea')
    
    plt.title('User Growth Over Time', fontsize=16, fontweight='bold', pad=20)
    plt.xlabel('Month', fontsize=12, fontweight='bold')
    plt.ylabel('Total Users', fontsize=12, fontweight='bold')
    plt.xticks(rotation=45)
    plt.grid(True, alpha=0.3, linestyle='--')
    plt.legend(fontsize=11)
    plt.tight_layout()
    plt.savefig(os.path.join(chart_dir, 'user_growth.png'), dpi=150, bbox_inches='tight')
    plt.close()
    
    # 6. Reviews Activity (Bar Chart)
    cursor.execute("""
        SELECT 
            DATE_FORMAT(review_date, '%Y-%m') AS month,
            COUNT(*) AS review_count,
            AVG(ratings) AS avg_rating
        FROM reviews
        WHERE review_date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
        GROUP BY month
        ORDER BY month
    """)
    review_data = cursor.fetchall()
    
    plt.figure(figsize=(12, 6))
    months = [row['month'] for row in review_data]
    review_counts = [row['review_count'] for row in review_data]
    avg_ratings = [row['avg_rating'] for row in review_data]
    
    fig, ax1 = plt.subplots(figsize=(12, 6))
    
    # Bar chart for review counts
    color = '#667eea'
    ax1.set_xlabel('Month', fontsize=12, fontweight='bold')
    ax1.set_ylabel('Number of Reviews', fontsize=12, fontweight='bold', color=color)
    bars = ax1.bar(months, review_counts, color=color, alpha=0.7, label='Reviews')
    ax1.tick_params(axis='y', labelcolor=color)
    ax1.tick_params(axis='x', rotation=45)
    
    # Line chart for average rating
    ax2 = ax1.twinx()
    color = '#f093fb'
    ax2.set_ylabel('Average Rating', fontsize=12, fontweight='bold', color=color)
    ax2.plot(months, avg_ratings, color=color, marker='o', linewidth=3, 
             markersize=8, label='Avg Rating')
    ax2.tick_params(axis='y', labelcolor=color)
    ax2.set_ylim([0, 5])
    
    plt.title('Reviews Activity & Average Ratings', fontsize=16, fontweight='bold', pad=20)
    fig.tight_layout()
    plt.savefig(os.path.join(chart_dir, 'reviews_activity.png'), dpi=150, bbox_inches='tight')
    plt.close()

# -------------------------
# Compare with another user
# -------------------------
@app.route("/compare/<username>")
def compare_users(username):
    if "user_id" not in session:
        flash("Please log in to compare.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Current logged-in user
    cursor.execute("""
        SELECT user_id, username, first_name, last_name, profile_image_url
        FROM users WHERE user_id = %s
    """, (session["user_id"],))
    me = cursor.fetchone()

    # The other user
    cursor.execute("""
        SELECT user_id, username, first_name, last_name, profile_image_url
        FROM users WHERE username = %s
    """, (username,))
    other = cursor.fetchone()

    if not other or other["user_id"] == me["user_id"]:
        flash("Invalid user to compare.", "error")
        conn.close()
        return redirect(url_for("home"))

    def get_user_data(uid):
        # All book_ids on any shelf
        cursor.execute("""
            SELECT DISTINCT b.book_id
            FROM user_shelf_books usb
            JOIN shelves s ON usb.shelf_id = s.shelf_id
            JOIN books b ON usb.book_id = b.book_id
            WHERE s.user_id = %s
        """, (uid,))
        all_books = {r["book_id"] for r in cursor.fetchall()}

        # Books per shelf name
        cursor.execute("""
            SELECT s.name AS shelf_name, b.book_id
            FROM user_shelf_books usb
            JOIN shelves s ON usb.shelf_id = s.shelf_id
            JOIN books b ON usb.book_id = b.book_id
            WHERE s.user_id = %s
        """, (uid,))
        shelf_books = {}
        for row in cursor.fetchall():
            shelf_books.setdefault(row["shelf_name"], set()).add(row["book_id"])

        # Ratings
        cursor.execute("""
            SELECT book_id, ratings FROM reviews WHERE user_id = %s AND ratings IS NOT NULL
        """, (uid,))
        ratings = {r["book_id"]: r["ratings"] for r in cursor.fetchall()}

        # Avg rating
        avg = round(sum(ratings.values()) / len(ratings), 1) if ratings else 0

        # Favourite genres (top 3)
        cursor.execute("""
            SELECT g.genre_name, COUNT(*) AS cnt
            FROM user_genres ug
            JOIN genres g ON ug.genre_id = g.genre_id
            WHERE ug.user_id = %s
            GROUP BY g.genre_id ORDER BY cnt DESC LIMIT 3
        """, (uid,))
        fav_genres = [r["genre_name"] for r in cursor.fetchall()]

        return {
            "all_books": all_books,
            "shelf_books": shelf_books,
            "ratings": ratings,
            "avg_rating": avg,
            "total_books": len(all_books),
            "total_rated": len(ratings),
            "fav_genres": fav_genres,
        }

    me_data = get_user_data(me["user_id"])
    other_data = get_user_data(other["user_id"])

    # Books both have read (in "Read" shelf)
    me_read = me_data["shelf_books"].get("Read", set())
    other_read = other_data["shelf_books"].get("Read", set())
    both_read_ids = me_read & other_read

    # Books both want to read
    me_wtr = me_data["shelf_books"].get("Want To Read", set())
    other_wtr = other_data["shelf_books"].get("Want To Read", set())
    both_wtr_ids = me_wtr & other_wtr

    # Books only I have read
    only_me_ids = me_read - other_read
    # Books only they have read
    only_other_ids = other_read - me_read

    def fetch_books_by_ids(ids, limit=6):
        if not ids:
            return []
        placeholders = ','.join(['%s'] * len(ids))
        cursor.execute(f"""
            SELECT b.book_id, b.title, b.cover_image_url, a.name AS author
            FROM books b LEFT JOIN authors a ON b.author_id = a.author_id
            WHERE b.book_id IN ({placeholders}) LIMIT {limit}
        """, list(ids))
        return cursor.fetchall()

    both_read = fetch_books_by_ids(both_read_ids)
    both_wtr  = fetch_books_by_ids(both_wtr_ids)
    only_me   = fetch_books_by_ids(only_me_ids)
    only_other = fetch_books_by_ids(only_other_ids)

    # Books both rated — compute rating difference
    common_rated_ids = set(me_data["ratings"]) & set(other_data["ratings"])
    agreed, disagreed = [], []
    for bid in common_rated_ids:
        diff = abs(me_data["ratings"][bid] - other_data["ratings"][bid])
        if diff <= 1:
            agreed.append(bid)
        else:
            disagreed.append(bid)

    agreed_books    = fetch_books_by_ids(set(agreed))
    disagreed_books = fetch_books_by_ids(set(disagreed))

    # Taste match % — based on shared read books + similar ratings
    # Step 1 — Books score (out of 70)
    shared = len(both_read_ids)
    total  = len(me_read | other_read) or 1
    books_score = (shared / total) * 70

    # Step 2 — Ratings score (out of 30)
    rating_score = 0
    if common_rated_ids:
        avg_diff = sum(
            abs(me_data["ratings"][b] - other_data["ratings"][b])
            for b in common_rated_ids
        ) / len(common_rated_ids)
        # avg_diff is between 0 and 4 (since ratings are 1-5)
        # 0 diff = 30 points, 4 diff = 0 points
        rating_score = max(0, (1 - avg_diff / 4)) * 30

    # Step 3 — Add both
    taste_match = min(100, round(books_score + rating_score))

    cursor.close()
    conn.close()

    return render_template("compare.html",
        me=me, other=other,
        me_data=me_data, other_data=other_data,
        both_read=both_read, both_wtr=both_wtr,
        only_me=only_me, only_other=only_other,
        agreed_books=agreed_books, disagreed_books=disagreed_books,
        taste_match=taste_match,
        shared_count=len(both_read_ids),
        common_rated=len(common_rated_ids),
    )


# -------------------------
# Save PDF Reader Progress
# -------------------------
@app.route("/api/reading-progress/<int:book_id>", methods=["POST"])
def save_pdf_reading_progress(book_id):
    if "user_id" not in session:
        return jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401

    data = request.get_json(silent=True) or {}

    try:
        current_page = int(data.get("current_page", 1))
        total_pages = int(data.get("total_pages", 0))
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Invalid page numbers."
        }), 400

    if current_page < 1 or total_pages < 1:
        return jsonify({
            "success": False,
            "message": "Page numbers must be positive."
        }), 400

    if current_page > total_pages:
        return jsonify({
            "success": False,
            "message": "Current page cannot exceed total pages."
        }), 400

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # Confirm the book exists and obtain its recorded page count
        cursor.execute("""
            SELECT page_count
            FROM books
            WHERE book_id = %s
        """, (book_id,))
        book = cursor.fetchone()

        if not book:
            return jsonify({
                "success": False,
                "message": "Book not found."
            }), 404

        # Do not allow progress beyond a known book page count
        real_page_count = book["page_count"]

        if real_page_count and current_page > real_page_count:
            return jsonify({
                "success": False,
                "message": "Current page exceeds the book's page count."
            }), 400

        # Use the existing unique key (user_id, book_id)
        cursor.execute("""
            INSERT INTO reading_progress
                (user_id, book_id, current_page, total_pages, start_date)
            VALUES (%s, %s, %s, %s, CURDATE())
            ON DUPLICATE KEY UPDATE
                current_page = VALUES(current_page),
                total_pages = VALUES(total_pages),
                updated_at = CURRENT_TIMESTAMP
        """, (
            session["user_id"],
            book_id,
            current_page,
            total_pages
        ))

        conn.commit()

        return jsonify({
            "success": True,
            "current_page": current_page,
            "total_pages": total_pages
        }), 200

    except Exception:
        conn.rollback()
        app.logger.exception("Failed to save PDF reading progress")
        return jsonify({
            "success": False,
            "message": "Could not save reading progress."
        }), 500

    finally:
        cursor.close()
        conn.close()


@app.route("/update_progress/<int:book_id>", methods=["POST"])
def update_progress(book_id):
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))
 
    current_page = request.form.get("current_page", 0)
    total_pages  = request.form.get("total_pages") or None
    start_date   = request.form.get("start_date") or None
    notes        = request.form.get("notes", "").strip() or None
 
    try:
        current_page = int(current_page)
        if total_pages:
            total_pages = int(total_pages)
    except ValueError:
        flash("Please enter valid page numbers.", "error")
        return redirect(url_for("profile_root"))
 
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
 
    # Fetch the real page count from the books table
    cursor.execute("SELECT page_count FROM books WHERE book_id = %s", (book_id,))
    book = cursor.fetchone()
    real_page_count = book["page_count"] if book and book["page_count"] else None
 
    # Validate: total_pages cannot exceed the book's actual page count
    if real_page_count and total_pages and total_pages > real_page_count:
        flash(f"Total pages cannot exceed the book's page count ({real_page_count} pages).", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("profile_root"))
 
    # Determine the upper limit for current_page
    max_pages = total_pages or real_page_count
 
    # Validate: current_page cannot exceed total_pages (or book's page count)
    if max_pages and current_page > max_pages:
        flash(f"Current page cannot exceed {max_pages} pages.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("profile_root"))
 
    # Validate: no negative pages
    if current_page < 0:
        flash("Page number cannot be negative.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for("profile_root"))
 
    cursor.execute("""
        INSERT INTO reading_progress (user_id, book_id, current_page, total_pages, start_date, notes)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            current_page = VALUES(current_page),
            total_pages  = VALUES(total_pages),
            start_date   = VALUES(start_date),
            notes        = VALUES(notes),
            updated_at   = CURRENT_TIMESTAMP
    """, (session["user_id"], book_id, current_page, total_pages, start_date, notes))
    conn.commit()
 
    cursor.close()
    conn.close()
 
    flash("Progress updated!", "success")
    return redirect(url_for("profile_root"))
 
 
# -------------------------
# Mark as Read — moves book from "Currently Reading" to "Read" shelf
# -------------------------
@app.route("/mark_as_read/<int:book_id>", methods=["POST"])
def mark_as_read(book_id):
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))
 
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
 
    cursor.execute("""
        SELECT shelf_id, name FROM shelves
        WHERE user_id = %s AND name IN ('Currently Reading', 'Read')
    """, (session["user_id"],))
    shelves = {row["name"]: row["shelf_id"] for row in cursor.fetchall()}
 
    cr_id   = shelves.get("Currently Reading")
    read_id = shelves.get("Read")
 
    if cr_id and read_id:
        cursor.execute(
            "DELETE FROM user_shelf_books WHERE shelf_id = %s AND book_id = %s",
            (cr_id, book_id)
        )
        cursor.execute(
            "INSERT IGNORE INTO user_shelf_books (shelf_id, book_id) VALUES (%s, %s)",
            (read_id, book_id)
        )
        conn.commit()
        flash("Book moved to your Read shelf!", "success")
    else:
        flash("Could not find your shelves.", "error")
 
    cursor.close()
    conn.close()
    return redirect(url_for("profile_root"))


# =========================================================
#  READING STATISTICS PAGE
# =========================================================

@app.route("/stats")
def my_stats():
    """Redirect /stats to the logged-in user's stats page."""
    if "user_id" not in session:
        flash("Please log in to view your statistics.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT username FROM users WHERE user_id = %s", (session["user_id"],))
    row = cursor.fetchone()
    cursor.close()
    conn.close()

    if not row:
        flash("User not found.", "error")
        return redirect(url_for("home"))
    return redirect(url_for("user_stats", username=row["username"]))


@app.route("/stats/<username>")
def user_stats(username):
    if "user_id" not in session:
        flash("Please log in to view statistics.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # ---------- the user being viewed ----------
    cursor.execute("""
        SELECT user_id, username, first_name, last_name,
               profile_image_url, join_date
        FROM users WHERE username = %s
    """, (username,))
    user = cursor.fetchone()

    if not user:
        cursor.close()
        conn.close()
        flash("User not found.", "error")
        return redirect(url_for("home"))

    uid = user["user_id"]
    is_own = (uid == session["user_id"])

    # ---------- shelf counts ----------
    cursor.execute("""
        SELECT s.name AS shelf_name, COUNT(DISTINCT usb.book_id) AS cnt
        FROM shelves s
        LEFT JOIN user_shelf_books usb ON usb.shelf_id = s.shelf_id
        WHERE s.user_id = %s
        GROUP BY s.shelf_id, s.name
    """, (uid,))
    shelf_counts = {r["shelf_name"]: r["cnt"] for r in cursor.fetchall()}

    read_count    = shelf_counts.get("Read", 0)
    reading_count = shelf_counts.get("Currently Reading", 0)
    wtr_count     = shelf_counts.get("Want To Read", 0)

    # total distinct books across every shelf
    cursor.execute("""
        SELECT COUNT(DISTINCT usb.book_id) AS cnt
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        WHERE s.user_id = %s
    """, (uid,))
    total_books = cursor.fetchone()["cnt"] or 0

    # ---------- pages read ----------
    cursor.execute("""
        SELECT COALESCE(SUM(COALESCE(rp.total_pages, b.page_count, 0)), 0) AS pages
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        JOIN books b   ON usb.book_id = b.book_id
        LEFT JOIN reading_progress rp
               ON rp.book_id = b.book_id AND rp.user_id = %s
        WHERE s.user_id = %s AND s.name = 'Read'
    """, (uid, uid))
    pages_read = int(cursor.fetchone()["pages"] or 0)

    # ---------- reviews & ratings ----------
    cursor.execute("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN review_text IS NOT NULL AND review_text <> '' THEN 1 ELSE 0 END) AS written,
               AVG(ratings) AS avg_rating
        FROM reviews
        WHERE user_id = %s AND ratings IS NOT NULL
    """, (uid,))
    rv = cursor.fetchone()
    total_rated    = rv["total"] or 0
    reviews_written = int(rv["written"] or 0)
    avg_rating     = round(float(rv["avg_rating"]), 2) if rv["avg_rating"] else 0

    # rating distribution 1..5
    cursor.execute("""
        SELECT ratings, COUNT(*) AS cnt
        FROM reviews
        WHERE user_id = %s AND ratings IS NOT NULL
        GROUP BY ratings
    """, (uid,))
    raw_dist = {int(r["ratings"]): r["cnt"] for r in cursor.fetchall()}
    max_dist = max(raw_dist.values()) if raw_dist else 0
    rating_dist = []
    for star in range(5, 0, -1):
        cnt = raw_dist.get(star, 0)
        rating_dist.append({
            "star": star,
            "count": cnt,
            "pct": round((cnt / max_dist) * 100) if max_dist else 0,
            "share": round((cnt / total_rated) * 100) if total_rated else 0,
        })

    # ---------- genre breakdown (books actually on shelves) ----------
    cursor.execute("""
        SELECT g.genre_name, COUNT(DISTINCT b.book_id) AS cnt
        FROM user_shelf_books usb
        JOIN shelves s      ON usb.shelf_id = s.shelf_id
        JOIN books b        ON usb.book_id = b.book_id
        JOIN book_genres bg ON bg.book_id = b.book_id
        JOIN genres g       ON g.genre_id = bg.genre_id
        WHERE s.user_id = %s
        GROUP BY g.genre_id, g.genre_name
        ORDER BY cnt DESC
        LIMIT 8
    """, (uid,))
    genre_rows = cursor.fetchall()
    genre_total = sum(r["cnt"] for r in genre_rows) or 1
    max_genre   = max((r["cnt"] for r in genre_rows), default=0)
    genres = [{
        "name": r["genre_name"],
        "count": r["cnt"],
        "pct": round((r["cnt"] / max_genre) * 100) if max_genre else 0,
        "share": round((r["cnt"] / genre_total) * 100),
    } for r in genre_rows]

    # ---------- top authors ----------
    cursor.execute("""
        SELECT a.author_id, a.name, COUNT(DISTINCT b.book_id) AS cnt
        FROM user_shelf_books usb
        JOIN shelves s   ON usb.shelf_id = s.shelf_id
        JOIN books b     ON usb.book_id = b.book_id
        JOIN authors a   ON b.author_id = a.author_id
        WHERE s.user_id = %s
        GROUP BY a.author_id, a.name
        ORDER BY cnt DESC, a.name ASC
        LIMIT 5
    """, (uid,))
    top_authors = cursor.fetchall()
    max_author = max((r["cnt"] for r in top_authors), default=0)
    for a in top_authors:
        a["pct"] = round((a["cnt"] / max_author) * 100) if max_author else 0

    # ---------- currently reading, with progress ----------
    cursor.execute("""
        SELECT b.book_id, b.title, b.cover_image_url,
               a.name AS author_name,
               COALESCE(rp.current_page, 0) AS current_page,
               COALESCE(rp.total_pages, b.page_count, 0) AS total_pages
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        JOIN books b   ON usb.book_id = b.book_id
        LEFT JOIN authors a ON b.author_id = a.author_id
        LEFT JOIN reading_progress rp
               ON rp.book_id = b.book_id AND rp.user_id = %s
        WHERE s.user_id = %s AND s.name = 'Currently Reading'
        ORDER BY usb.added_date DESC
        LIMIT 6
    """, (uid, uid))
    current_books = cursor.fetchall()
    for b in current_books:
        tp = b["total_pages"] or 0
        b["pct"] = min(100, round((b["current_page"] / tp) * 100)) if tp else 0

    # ---------- records ----------
    cursor.execute("""
        SELECT b.book_id, b.title, b.cover_image_url, b.page_count, b.published_year
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        JOIN books b   ON usb.book_id = b.book_id
        WHERE s.user_id = %s AND s.name = 'Read' AND b.page_count IS NOT NULL AND b.page_count > 0
        ORDER BY b.page_count DESC LIMIT 1
    """, (uid,))
    longest_book = cursor.fetchone()

    cursor.execute("""
        SELECT b.book_id, b.title, b.cover_image_url, b.published_year
        FROM user_shelf_books usb
        JOIN shelves s ON usb.shelf_id = s.shelf_id
        JOIN books b   ON usb.book_id = b.book_id
        WHERE s.user_id = %s AND s.name = 'Read' AND b.published_year IS NOT NULL
        ORDER BY b.published_year ASC LIMIT 1
    """, (uid,))
    oldest_book = cursor.fetchone()

    cursor.execute("""
        SELECT b.book_id, b.title, b.cover_image_url, r.ratings
        FROM reviews r
        JOIN books b ON r.book_id = b.book_id
        WHERE r.user_id = %s
        ORDER BY r.ratings DESC, r.review_date DESC LIMIT 1
    """, (uid,))
    top_rated_book = cursor.fetchone()

    # ---------- friends (accepted requests) ----------
    cursor.execute("""
        SELECT COUNT(DISTINCT u.user_id) AS cnt
        FROM friend_requests fr
        JOIN users u ON (fr.requester_id = u.user_id AND fr.requestee_id = %s)
                     OR (fr.requestee_id = u.user_id AND fr.requester_id = %s)
        WHERE fr.status = 'accepted'
    """, (uid, uid))
    friends_count = cursor.fetchone()["cnt"]

    # ---------- days on ReadNext ----------
    days_member = 0
    if user.get("join_date"):
        jd = user["join_date"]
        jd = jd.date() if isinstance(jd, datetime) else jd
        days_member = max(0, (date.today() - jd).days)

    # derived
    completion_rate = round((read_count / total_books) * 100) if total_books else 0
    avg_pages = round(pages_read / read_count) if read_count else 0

    cursor.close()
    conn.close()

    return render_template("stats.html",
        user=user, is_own=is_own,
        active_page="stats",
        total_books=total_books, read_count=read_count,
        reading_count=reading_count, wtr_count=wtr_count,
        pages_read=pages_read, avg_pages=avg_pages,
        total_rated=total_rated, reviews_written=reviews_written,
        avg_rating=avg_rating, rating_dist=rating_dist,
        genres=genres, top_authors=top_authors,
        current_books=current_books,
        longest_book=longest_book, oldest_book=oldest_book,
        top_rated_book=top_rated_book,
        friends_count=friends_count,
        days_member=days_member, completion_rate=completion_rate,
    )





# =========================================================
#  BOOK-VS-BOOK COMPARISON
# =========================================================

@app.route("/compare_books")
def compare_books():
    book1_id = request.args.get("book1", type=int)
    book2_id = request.args.get("book2", type=int)

    if not book1_id or not book2_id:
        flash("Pick two books to compare.", "error")
        return redirect(url_for("view_books"))

    if book1_id == book2_id:
        flash("Pick two different books to compare.", "error")
        return redirect(url_for("view_books"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    def get_book(bid):
        cursor.execute("""
            SELECT b.book_id, b.title, a.name AS author, s.name AS series,
                   b.published_year, b.cover_image_url, b.language,
                   b.description, b.page_count,
                   GROUP_CONCAT(DISTINCT g.genre_name SEPARATOR ', ') AS genres
            FROM books b
            LEFT JOIN authors a ON b.author_id = a.author_id
            LEFT JOIN series s  ON b.series_id = s.series_id
            LEFT JOIN book_genres bg ON b.book_id = bg.book_id
            LEFT JOIN genres g  ON bg.genre_id = g.genre_id
            WHERE b.book_id = %s
            GROUP BY b.book_id
        """, (bid,))
        book = cursor.fetchone()
        if not book:
            return None

        cursor.execute("""
            SELECT AVG(ratings) AS avg_rating, COUNT(*) AS total_reviews
            FROM reviews WHERE book_id = %s AND ratings IS NOT NULL
        """, (bid,))
        r = cursor.fetchone()
        book["avg_rating"] = round(r["avg_rating"], 1) if r["avg_rating"] else 0
        book["total_reviews"] = r["total_reviews"] or 0

        # how many readers have this book on any shelf, as a simple popularity signal
        cursor.execute("""
            SELECT COUNT(DISTINCT usb.shelf_id) AS cnt
            FROM user_shelf_books usb
            WHERE usb.book_id = %s
        """, (bid,))
        book["shelved_count"] = cursor.fetchone()["cnt"] or 0

        book["genre_list"] = [g.strip() for g in book["genres"].split(",")] if book["genres"] else []
        return book

    book1 = get_book(book1_id)
    book2 = get_book(book2_id)

    if not book1 or not book2:
        cursor.close()
        conn.close()
        flash("One of the selected books could not be found.", "error")
        return redirect(url_for("view_books"))

    # simple head-to-head flags for the template to highlight the "winner" per row
    winners = {
        "rating": 1 if book1["avg_rating"] > book2["avg_rating"]
                  else (2 if book2["avg_rating"] > book1["avg_rating"] else 0),
        "pages": 1 if (book1["page_count"] or 0) > (book2["page_count"] or 0)
                 else (2 if (book2["page_count"] or 0) > (book1["page_count"] or 0) else 0),
        "reviews": 1 if book1["total_reviews"] > book2["total_reviews"]
                   else (2 if book2["total_reviews"] > book1["total_reviews"] else 0),
        "year": 1 if (book1["published_year"] or 0) > (book2["published_year"] or 0)
                else (2 if (book2["published_year"] or 0) > (book1["published_year"] or 0) else 0),
    }

    shared_genres = sorted(set(book1["genre_list"]) & set(book2["genre_list"]))

    cursor.close()
    conn.close()

    return render_template("compare_books.html",
        book1=book1, book2=book2,
        winners=winners, shared_genres=shared_genres,
    )




# -------------------------
# Run app
# -------------------------
if __name__ == "__main__":
    app.run(debug=True)
