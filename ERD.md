# Database ERD

```mermaid
erDiagram
    users |o--o{ documents : owns
    documents ||--o{ keywords : has
    documents ||--o{ questions : has

    users {
        int id PK
        text username UK
        text password "hashed"
        timestamp created_at
    }

    documents {
        int id PK
        int user_id FK
        text filename
        text content
        text summary
        timestamp uploaded_at
    }

    keywords {
        int id PK
        int document_id FK
        text term
    }

    questions {
        int id PK
        int document_id FK
        text question
    }
```

- One user can have many documents.
- One document can have many keywords and many practice questions.
- Documents saved before login was added have no user and do not appear in anyone's history.
