import os
import json
from contextlib import contextmanager
import psycopg2
from flask import Flask, request, jsonify, render_template
from pypdf import PdfReader
from google import genai
from dotenv import load_dotenv

load_dotenv()
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024

@contextmanager
def db():
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        with conn, conn.cursor() as cur:
            yield cur
    finally:
        conn.close()

with db() as cur:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id SERIAL PRIMARY KEY, filename TEXT, content TEXT,
            summary TEXT, uploaded_at TIMESTAMP DEFAULT NOW());
        CREATE TABLE IF NOT EXISTS keywords (
            id SERIAL PRIMARY KEY,
            document_id INT REFERENCES documents(id), term TEXT);
        CREATE TABLE IF NOT EXISTS questions (
            id SERIAL PRIMARY KEY,
            document_id INT REFERENCES documents(id), question TEXT);
    """)

@app.get("/")
def home():
    return render_template("index.html")

@app.post("/analyze")
def analyze():
    f = request.files.get("file")
    name = f.filename.lower() if f else ""
    if name.endswith(".pdf"):
        text = "\n".join(p.extract_text() or "" for p in PdfReader(f).pages)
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
            contents="Return JSON with keys: summary (string, 5-7 sentences), "
                     "keywords (list of technical terms, tools and technologies), "
                     "questions (list of 5 practice question strings). "
                     "Write all values in the main language of the document.\n\n" + text,
            config={"response_mime_type": "application/json"},
        )
        data = json.loads(res.text)
    except Exception as e:
        print(e)
        return jsonify(error="AI busy hai, dobara try karein"), 503

    with db() as cur:
        cur.execute("INSERT INTO documents (filename, content, summary) "
                    "VALUES (%s, %s, %s) RETURNING id",
                    (f.filename, text, data["summary"]))
        doc_id = cur.fetchone()[0]
        for term in data["keywords"]:
            cur.execute("INSERT INTO keywords (document_id, term) VALUES (%s, %s)",
                        (doc_id, term))
        for q in data["questions"]:
            cur.execute("INSERT INTO questions (document_id, question) VALUES (%s, %s)",
                        (doc_id, q))
    return jsonify(data)

@app.get("/history")
def history():
    with db() as cur:
        cur.execute("SELECT id, filename FROM documents ORDER BY id DESC")
        return jsonify([{"id": i, "filename": n} for i, n in cur.fetchall()])

@app.get("/documents/<int:doc_id>")
def document(doc_id):
    with db() as cur:
        cur.execute("SELECT summary FROM documents WHERE id = %s", (doc_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(error="Document nahi mila"), 404
        cur.execute("SELECT term FROM keywords WHERE document_id = %s ORDER BY id", (doc_id,))
        terms = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT question FROM questions WHERE document_id = %s ORDER BY id", (doc_id,))
        questions = [r[0] for r in cur.fetchall()]
    return jsonify(summary=row[0], keywords=terms, questions=questions)