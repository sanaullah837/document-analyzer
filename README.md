# AI-Powered Technical Document Analyzer

A web application that turns technical documents (PDF or TXT) into a summary, technical keywords and practice questions.

**Live demo:** [https://document-analyzer-ecru.vercel.app](https://document-analyzer-ecru.vercel.app)

## Features

- Upload PDF and TXT files (up to 4 MB and 200,000 characters)
- AI-generated summary, keywords and practice questions
- Signup, login and logout with hashed passwords
- Private analysis history for each user
- Clear error messages for large, damaged, password-protected, empty or unsupported files

## Tech Stack

- HTML, CSS, JavaScript
- Python (Flask)
- PostgreSQL (Neon)
- Google Gemini API
- Vercel

## Setup

1. Clone the repository:

   ```bash
   git clone https://github.com/sanaullah837/document-analyzer.git
   cd document-analyzer
   ```

2. Create and activate a virtual environment (Windows):

   ```bash
   python -m venv venv
   venv\Scripts\activate
   ```

3. Install the requirements:

   ```bash
   pip install -r requirements.txt
   ```

4. Create a `.env` file in the project folder:

   ```dotenv
   DATABASE_URL=your_database_url
   GEMINI_API_KEY=your_api_key
   GEMINI_MODEL=your_model_name
   FLASK_SECRET_KEY=your_long_random_secret_key
   ```

5. Run the app and open <http://127.0.0.1:5000>

  ```bash
   python -m flask --app app run
   ```

The database tables are created automatically when the app starts.

For deployment, add the same variables in Vercel and set `SESSION_COOKIE_SECURE=true`.

## Database

See the [Database ERD](ERD.md).

## Screenshots

### Login

![Login page screenshot](screenshots/01-login.png)

### Signup

![Signup](screenshots/02-signup.png)

### Analysis result

![Analysis result screenshot](screenshots/03-result.png)

### History

![History page screenshot](screenshots/04-history.png)

### Error handling

![Error handling screenshot](screenshots/05-error.png)

### Urdu document result

![Urdu result](screenshots/06-urdu-result.png)
