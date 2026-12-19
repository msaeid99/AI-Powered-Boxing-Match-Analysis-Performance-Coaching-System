# Boxing Analysis Backend (practice)

Backend API for the AI-Powered Boxing Match Analysis System. It handles user accounts and matches, and it will later handle video upload, analysis jobs and results.

## Status

| Feature | State |
| --- | --- |
| Health check | Done |
| Register and login (Argon2id, JWT access tokens) | Done |
| Matches private to their owner | Done |
| Rounds, boxer seeds, soft delete | Planned |
| Refresh tokens, rate limits | Planned |
| Chunked video upload | Planned |
| Analysis job queue, AI pipeline connection | Planned |
| Results and scoring endpoints | Planned |

## Tech

Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL (Docker), uv, PyJWT, pwdlib (Argon2id).

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker Desktop
- Git

## Setup

1. Clone the repository and open the folder:
   ```
   git clone https://github.com/Oghariep/backend.git
   cd backend
   ```
2. Install the dependencies:
   ```
   uv sync
   ```
3. Start PostgreSQL:
   ```
   docker run --name bas-db -e POSTGRES_PASSWORD=dev -e POSTGRES_DB=bas -p 5432:5432 -d postgres:18
   ```
   Next time, start it with `docker start bas-db`.
4. Create your settings file:
   ```
   copy .env.example .env
   ```
   Then edit `.env`:
   - `DATABASE_URL`: the database address (the example works with the command above after you replace `CHANGE_ME` with `dev`).
   - `JWT_SECRET`: a long random text. Generate one with:
     ```
     uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
     ```
5. Create the tables:
   ```
   uv run alembic upgrade head
   ```
6. Run the server:
   ```
   uv run uvicorn main:app --reload
   ```
7. Open the API docs at http://localhost:8000/docs

## Endpoints

| Method | Path | Needs login | What it does |
| --- | --- | --- | --- |
| GET | `/health` | No | Server check |
| POST | `/auth/register` | No | Create an account (roles: coach, judge, athlete) |
| POST | `/auth/login` | No | Returns a 15-minute access token |
| GET | `/users/me` | Yes | The logged-in user |
| POST | `/matches` | Yes | Create a match |
| GET | `/matches` | Yes | List your own matches |
| GET | `/matches/{id}` | Yes | One match, or 404 if it is not yours |

In `/docs`, click **Authorize** and paste the token (starting with `eyJ`, without the word "Bearer").

## Database migrations

```
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
uv run alembic downgrade -1
```

Always read a new migration file before applying it. It must not contain `drop_table` unless you mean it.

## Security rules

- Never commit `.env` or any secret. Only `.env.example` (fake values) goes into Git.
- Passwords are stored only as Argon2id hashes and never returned by the API.
- A user who requests someone else's match gets `404`.
- Error messages for login are the same for a wrong email and a wrong password.

## Project files

| File | Purpose |
| --- | --- |
| `main.py` | API endpoints |
| `models.py` | Database tables |
| `db.py` | Database connection |
| `security.py` | Password hashing and tokens |
| `migrations/` | Alembic migrations |
| `.env.example` | List of required settings with fake values |