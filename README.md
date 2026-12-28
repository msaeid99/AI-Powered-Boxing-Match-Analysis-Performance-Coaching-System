# Boxing Analysis Backend (practice)

Backend API for the AI-Powered Boxing Match Analysis System. It handles user accounts and matches, and it will later handle video upload, analysis jobs and results.

## Status

| Feature | State |
| --- | --- |
| Health and readiness checks | Done |
| Register and login (Argon2id, JWT access tokens) | Done |
| Matches private to their owner | Done |
| Match dates, participants, rounds, boxer seeds, soft delete, pagination | Done |
| One error format (RFC 9457) with codes | Done |
| Automated tests (52) | Done |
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
   - `JWT_SECRET`: a long random text (at least 32 characters, the server refuses to start with a weak one). Generate one with:
     ```
     uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
     ```
   - Optional: `ACCESS_TOKEN_MINUTES` (default 15) and `CORS_ORIGINS` (web addresses allowed to call the API, default `http://localhost:5173`).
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
| GET | `/health` | No | Is the server alive? |
| GET | `/ready` | No | Can the server reach its database? (503 if not) |
| POST | `/api/v1/auth/register` | No | Create an account (coach or athlete) |
| POST | `/api/v1/auth/login` | No | Returns a 15-minute access token |
| GET | `/api/v1/users/me` | Yes | The logged-in user |
| POST | `/api/v1/matches` | Yes | Create a match with its two boxers |
| GET | `/api/v1/matches?limit=&cursor=` | Yes | Your matches, newest first, in pages |
| GET | `/api/v1/matches/{id}` | Yes | One match, or 404 if it is not yours |
| DELETE | `/api/v1/matches/{id}` | Yes | Soft delete: hidden, but still stored |
| PUT | `/api/v1/matches/{id}/rounds` | Yes | Replace all round times (milliseconds) |
| GET, PUT | `/api/v1/matches/{id}/identity-seeds` | Yes | Where each boxer is on a video frame (0 to 1) |

P1 is always the red corner and P2 is always blue.

**Pages:** the list returns `items` and `next_cursor`. Send `next_cursor` back as `?cursor=` to get the next page. `null` means it was the last page.

**Errors:** every error is JSON with `status`, `detail` and a `code` such as `match_not_found`. Apps should check `code`, not the text.

In `/docs`, click **Authorize** and paste the token (starting with `eyJ`, without the word "Bearer").

## Tests

```
uv run pytest
```

To run the same tests on PostgreSQL, set `TEST_DATABASE_URL` to an empty database whose name ends in `_test` (it is erased).

The tests use a temporary in-memory database and a test secret, so they never touch your real data or `.env`. Run them before every commit.

## Database migrations

```
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
uv run alembic downgrade -1
```

Always read a new migration file before applying it. It must not contain `drop_table` unless you mean it.

## Security rules

- Nobody can register as a `judge`, because judges will write official scores. To make one, change the role in the database, or set `ALLOW_JUDGE_SIGNUP=true` on a test machine only.
- Error responses never repeat what the user sent, so passwords cannot leak through them.
- Never commit `.env` or any secret. Only `.env.example` (fake values) goes into Git.
- Passwords are stored only as Argon2id hashes and never returned by the API.
- A user who requests someone else's match gets `404`.
- Error messages for login are the same for a wrong email and a wrong password, and take about the same time.
- Tokens must carry an expiry; a token without one is rejected.
- The server will not start with a missing or weak `JWT_SECRET`.

## Project files

| File | Purpose |
| --- | --- |
| `main.py` | Starts the API |
| `routers/` | Endpoints: receive the request, return the answer |
| `services/` | The rules |
| `repositories/` | Database queries |
| `schemas.py` | Shape of the data going in and out |
| `deps.py` | Database session and logged-in user |
| `errors.py` | The error format |
| `config.py` | Reads and checks all settings (`.env`) |
| `models.py` | Database tables |
| `db.py` | Database connection |
| `security.py` | Password hashing and tokens |
| `tests/` | Automated tests |
| `migrations/` | Alembic migrations |
| `.env.example` | List of settings with fake values |
| `.gitattributes` | Keeps line endings identical on Windows and Linux |
