# portfolio-api

The backend of [prasantkumarsahu.com](https://www.prasantkumarsahu.com), served at
`api.prasantkumarsahu.com`. FastAPI on Vercel, with Supabase for the database and sign-in.

| Endpoint | Who | What |
| --- | --- | --- |
| `POST /chat` | anyone | The "Ask about me" assistant (Gemini), streamed in the AI SDK's UI message format. Saved for signed-in visitors. |
| `GET`, `DELETE /chat/history` | signed in | The visitor's latest saved chat |
| `GET /posts/{slug}/comments`, `POST` | anyone reads, signed in writes | Blog comments |
| `DELETE /comments/{id}` | author or owner | Remove a comment |
| `GET /posts/{slug}/likes`, `PUT`, `DELETE /posts/{slug}/like` | anyone reads, signed in likes | Blog likes |
| `POST /contact` | anyone | Contact form, stored in the owner's inbox |
| `GET /admin/messages`, `POST /admin/messages/{id}/read` | owner | The inbox |
| `GET /me` | signed in | Who the token belongs to |

Interactive docs are at `/docs`.

## How it fits together

- Visitors sign in on the site with **Supabase Auth** (GitHub, Google, or email and
  password) and send the access token as `Authorization: Bearer …`. The API checks it
  against the project's public signing keys; it never sees passwords.
- Data lives in **Supabase Postgres**. The API connects as the database owner; the tables
  have row level security on with no policies, so Supabase's public Data API can't touch them.
- The assistant answers from a profile the site publishes at `/assistant-profile.md`, built
  from the site's own data, so the site stays the single source of truth.
- Retries go to a backup Gemini model when the free tier is overloaded.
- Writes are refused from other websites (Origin check) and rate limited per visitor.

## Develop

```bash
uv sync
cp .env.example .env   # then fill it in
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

Without `DATABASE_URL` it uses a local SQLite file. Point the site at it with
`NEXT_PUBLIC_API_URL=http://localhost:8000`.

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## Database changes

Edit `app/models.py`, then:

```bash
uv run alembic revision --autogenerate -m "what changed"
uv run alembic upgrade head
```

Run migrations against Supabase with the session pooler URL (port 5432).

## Deploy

A Vercel project with this repo, the variables from `.env.example`, and the domain
`api.prasantkumarsahu.com`. `vercel.json` gives the chat 60 seconds for retries.
