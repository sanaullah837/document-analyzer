import os
import json
from contextlib import contextmanager
from functools import wraps

import psycopg2
from flask import Flask, request, jsonify, render_template, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash, check_password_hash
from pypdf import PdfReader
from google import genai
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ["FLASK_SECRET_KEY"]

app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
)

MAX_CHARS = 200_000  # limit for very long documents


@contextmanager
def db():
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        with conn, conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


# Database setup and migration
with db() as cur:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS documents (
            id SERIAL PRIMARY KEY,
            filename TEXT,
            content TEXT,
            summary TEXT,
            uploaded_at TIMESTAMP DEFAULT NOW()
        );

        ALTER TABLE documents
        ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id);

        CREATE TABLE IF NOT EXISTS keywords (
            id SERIAL PRIMARY KEY,
            document_id INT REFERENCES documents(id),
            term TEXT
        );

        CREATE TABLE IF NOT EXISTS questions (
            id SERIAL PRIMARY KEY,
            document_id INT REFERENCES documents(id),
            question TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_documents_user_id
        ON documents(user_id);
    """)


# Errors: always return JSON
@app.errorhandler(413)
def too_large(e):
    return jsonify(error="File is too large (maximum 4 MB)."), 413


@app.errorhandler(Exception)
def server_error(e):
    if isinstance(e, HTTPException):
        return e
    app.logger.exception(e)
    return jsonify(error="Server error. Please try again."), 500


# Login protection
def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return jsonify(error="Please login first"), 401
        return func(*args, **kwargs)
    return wrapper


def read_credentials():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    return username, password


def start_session(user_id, username):
    session.clear()
    session["user_id"] = user_id
    session["username"] = username


@app.get("/")
def home():
    return render_template("index.html")


@app.post("/signup")
def signup():
    username, password = read_credentials()

    if not username or not password:
        return jsonify(error="Username and password required"), 400
    if len(username) < 3:
        return jsonify(error="Username must be at least 3 characters"), 400
    if len(password) < 8:
        return jsonify(error="Password must be at least 8 characters"), 400

    with db() as cur:
        cur.execute("""
            INSERT INTO users (username, password)
            VALUES (%s, %s)
            ON CONFLICT (username) DO NOTHING
            RETURNING id
        """, (username, generate_password_hash(password)))
        user = cur.fetchone()

    if not user:
        return jsonify(error="Username already exists"), 409

    start_session(user[0], username)
    return jsonify(message="Signup successful", username=username), 201


@app.post("/login")
def login():
    username, password = read_credentials()

    if not username or not password:
        return jsonify(error="Username and password required"), 400

    with db() as cur:
        cur.execute(
            "SELECT id, password FROM users WHERE username = %s",
            (username,))
        user = cur.fetchone()

    if not user or not check_password_hash(user[1], password):
        return jsonify(error="Invalid username or password"), 401

    start_session(user[0], username)
    return jsonify(message="Login successful", username=username)


@app.get("/me")
@login_required
def current_user():
    return jsonify(user_id=session["user_id"], username=session["username"])


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return jsonify(message="Logout successful")


def extract_text(f):
    """Returns (text, error)"""
    name = f.filename.lower()

    if name.endswith(".pdf"):
        try:
            reader = PdfReader(f)
            if reader.is_encrypted:
                return None, "This PDF is password protected."
            text = "\n".join(p.extract_text() or "" for p in reader.pages)
        except Exception as e:
            print(e)
            return None, "This PDF is damaged or cannot be read."
    elif name.endswith(".txt"):
        raw = f.read()
        if b"\x00" in raw:
            return None, "This is not a real text file."
        text = raw.decode("utf-8", errors="ignore")
    else:
        return None, "Only PDF or TXT files are allowed."

    text = text.replace("\x00", "")

    if not text.strip():
        return None, "No text found (empty or scanned file)."
    if len(text) > MAX_CHARS:
        return None, "Document is too long. Please upload a shorter document."

    return text, None


@app.post("/analyze")
@login_required
def analyze():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Please select a file first."), 400

    text, error = extract_text(f)
    if error:
        return jsonify(error=error), 400

    try:
        client = genai.Client()
        res = client.models.generate_content(
            model=os.environ["GEMINI_MODEL"],
            contents=(
                "Return JSON with keys: summary (string, 5-7 sentences), "
                "keywords (list of technical terms, tools and technologies), "
                "questions (list of 5 practice question strings). "
                "Write all values in the main language of the document.\n\n"
                + text
            ),
            config={"response_mime_type": "application/json"},
        )
        data = json.loads(res.text)
        summary = str(data["summary"])
        keywords = [str(k) for k in data["keywords"]]
        questions = [str(q) for q in data["questions"]]
    except Exception as e:
        print(e)
        return jsonify(error="The AI service is busy. Please try again."), 503

    with db() as cur:
        cur.execute(
            """INSERT INTO documents (filename, content, summary, user_id)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (f.filename, text, summary, session["user_id"]))
        doc_id = cur.fetchone()[0]

        for term in keywords:
            cur.execute(
                "INSERT INTO keywords (document_id, term) VALUES (%s, %s)",
                (doc_id, term))
        for q in questions:
            cur.execute(
                "INSERT INTO questions (document_id, question) VALUES (%s, %s)",
                (doc_id, q))

    return jsonify(summary=summary, keywords=keywords, questions=questions)


@app.get("/history")
@login_required
def history():
    with db() as cur:
        cur.execute(
            """SELECT id, filename FROM documents
               WHERE user_id = %s ORDER BY id DESC""",
            (session["user_id"],))
        return jsonify([{"id": i, "filename": n} for i, n in cur.fetchall()])


@app.get("/documents/<int:doc_id>")
@login_required
def document(doc_id):
    with db() as cur:
        cur.execute(
            "SELECT summary FROM documents WHERE id = %s AND user_id = %s",
            (doc_id, session["user_id"]))
        row = cur.fetchone()

        if not row:
            return jsonify(error="Document not found"), 404

        cur.execute(
            "SELECT term FROM keywords WHERE document_id = %s ORDER BY id",
            (doc_id,))
        terms = [r[0] for r in cur.fetchall()]

        cur.execute(
            "SELECT question FROM questions WHERE document_id = %s ORDER BY id",
            (doc_id,))
        questions = [r[0] for r in cur.fetchall()]

    return jsonify(summary=row[0], keywords=terms, questions=questions)


if __name__ == "__main__":
    app.run(debug=True)