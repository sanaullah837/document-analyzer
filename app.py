import os
import json
from contextlib import contextmanager
from functools import wraps

import psycopg2
from flask import Flask, request, jsonify, render_template, session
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


# Login protection
def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return jsonify(error="Please login first"), 401
        return func(*args, **kwargs)
    return wrapper


# Home
@app.get("/")
def home():
    return render_template("index.html")


# Signup
@app.post("/signup")
def signup():
    data = request.get_json(silent=True) or {}

    username = data.get("username", "").strip().lower()
    password = data.get("password", "")

    if not username or not password:
        return jsonify(error="Username and password required"), 400

    if len(username) < 3:
        return jsonify(error="Username must be at least 3 characters"), 400

    if len(password) < 8:
        return jsonify(error="Password must be at least 8 characters"), 400

    hashed_password = generate_password_hash(password)

    with db() as cur:
        cur.execute("""
            INSERT INTO users (username, password)
            VALUES (%s, %s)
            ON CONFLICT (username) DO NOTHING
            RETURNING id
        """, (username, hashed_password))

        user = cur.fetchone()

    if not user:
        return jsonify(error="Username already exists"), 409

    session.clear()
    session["user_id"] = user[0]
    session["username"] = username

    return jsonify(
        message="Signup successful",
        username=username
    ), 201


# Login
@app.post("/login")
def login():
    data = request.get_json(silent=True) or {}

    username = data.get("username", "").strip().lower()
    password = data.get("password", "")

    if not username or not password:
        return jsonify(error="Username and password required"), 400

    with db() as cur:
        cur.execute(
            "SELECT id, password FROM users WHERE username = %s",
            (username,)
        )
        user = cur.fetchone()

    if not user or not check_password_hash(user[1], password):
        return jsonify(error="Invalid username or password"), 401

    session.clear()
    session["user_id"] = user[0]
    session["username"] = username

    return jsonify(
        message="Login successful",
        username=username
    )


# Current logged-in user
@app.get("/me")
@login_required
def current_user():
    return jsonify(
        user_id=session["user_id"],
        username=session["username"]
    )


# Logout
@app.post("/logout")
@login_required
def logout():
    session.clear()
    return jsonify(message="Logout successful")


# Analyze document
@app.post("/analyze")
@login_required
def analyze():
    f = request.files.get("file")
    name = f.filename.lower() if f else ""

    if name.endswith(".pdf"):
        text = "\n".join(
            p.extract_text() or ""
            for p in PdfReader(f).pages
        )
    elif name.endswith(".txt"):
        text = f.read().decode("utf-8", errors="ignore")
    else:
        return jsonify(error="Sirf PDF ya TXT"), 400

    text = text.replace("\x00", "")

    if not text.strip():
        return jsonify(error="Text nahi mila"), 400

    client = genai.Client()

    try:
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

    except Exception as e:
        print(e)
        return jsonify(error="AI busy hai, dobara try karein"), 503

    with db() as cur:
        cur.execute(
            """
            INSERT INTO documents
            (filename, content, summary, user_id)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (f.filename, text, data["summary"], session["user_id"])
        )

        doc_id = cur.fetchone()[0]

        for term in data["keywords"]:
            cur.execute(
                """
                INSERT INTO keywords (document_id, term)
                VALUES (%s, %s)
                """,
                (doc_id, term)
            )

        for q in data["questions"]:
            cur.execute(
                """
                INSERT INTO questions (document_id, question)
                VALUES (%s, %s)
                """,
                (doc_id, q)
            )

    return jsonify(data)


# Private history
@app.get("/history")
@login_required
def history():
    with db() as cur:
        cur.execute(
            """
            SELECT id, filename
            FROM documents
            WHERE user_id = %s
            ORDER BY id DESC
            """,
            (session["user_id"],)
        )

        return jsonify([
            {"id": i, "filename": n}
            for i, n in cur.fetchall()
        ])


# Private document details
@app.get("/documents/<int:doc_id>")
@login_required
def document(doc_id):
    with db() as cur:
        cur.execute(
            """
            SELECT summary
            FROM documents
            WHERE id = %s AND user_id = %s
            """,
            (doc_id, session["user_id"])
        )

        row = cur.fetchone()

        if not row:
            return jsonify(error="Document nahi mila"), 404

        cur.execute(
            """
            SELECT term FROM keywords
            WHERE document_id = %s
            ORDER BY id
            """,
            (doc_id,)
        )
        terms = [r[0] for r in cur.fetchall()]

        cur.execute(
            """
            SELECT question FROM questions
            WHERE document_id = %s
            ORDER BY id
            """,
            (doc_id,)
        )
        questions = [r[0] for r in cur.fetchall()]

    return jsonify(
        summary=row[0],
        keywords=terms,
        questions=questions
    )


if __name__ == "__main__":
    app.run(debug=True)