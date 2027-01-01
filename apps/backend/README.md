# Boxing Analysis Backend (practice)

Backend API for the AI-Powered Boxing Match Analysis System. It handles user accounts, matches, video upload, analysis jobs and results.

## Status

| Feature | State |
| --- | --- |
| Health and readiness checks | Done |
| Register and login (Argon2id, JWT access tokens) | Done |
| Matches private to their owner | Done |
| Match dates, participants, rounds, boxer seeds, soft delete, pagination | Done |
| One error format (RFC 9457) with codes | Done |
| Docker Compose: database, job queue, video storage | Done |
| Video upload in parts, with resume, and thumbnails | Done |
| Job queue and worker: progress, cancel, retry, crash recovery | Done |
| Analysis results | **Fake** (`stub-0.1.0`) until the AI stages are ready |
| Results, scoring on three levels, coach report, recalculation after edits | Done |
| Refresh tokens, logout, profile, rate limits | Done |
| Athletes, history over matches, comparing two matches | Done |
| Forgot password, deleting an account | Done |
| Ring map: who holds the centre, who is near the ropes, who pushes forward | Done, needs a file from the AI team |
| Key moments found in the ring map, and short clips of them | Done |
| Coach corrections, and training data made from them | Done |
| Share links for people without an account | Done |
| Questions and complaints, agreeing to the terms | Done |
| Payments | **Test mode only**, no real money |
| A limited database user for the worker | Done |
| Automated tests (333), run by GitHub after every push | Done |
| Real AI stages | Planned |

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
3. Create the settings file. This makes `.env` with random passwords, and keeps any values you already have:
   ```
   uv run python -m scripts.setup_env
   ```
4. Open Docker Desktop, then start everything:
   ```
   uv run python -m scripts.start
   ```
5. In a second terminal, check that everything works (about a minute):
   ```
   uv run python -m scripts.check_all
   ```
6. Open the API docs at http://localhost:8000/docs

## Endpoints

| Method | Path | Needs login | What it does |
| --- | --- | --- | --- |
| GET | `/health` | No | Is the server alive? |
| GET | `/ready` | No | Can the server reach its database, queue and storage? (503 with the names if not) |
| POST | `/api/v1/auth/register` | No | Create an account (coach or athlete), with the profile if the app asks for it |
| POST | `/api/v1/auth/login` | No | A 15-minute access token and a 14-day refresh token |
| POST | `/api/v1/auth/refresh` | No | New tokens for a refresh token |
| POST | `/api/v1/auth/logout` | No | End this login |
| POST | `/api/v1/auth/password-reset` | No | Forgot password: sends a link by email |
| POST | `/api/v1/auth/password-reset/confirm` | No | Set a new password with the token from the email |
| POST | `/api/v1/users/me/delete` | Yes | Delete the account and everything in it, forever |
| GET | `/api/v1/users/me` | Yes | The logged-in user |
| PATCH | `/api/v1/users/me` | Yes | Change the profile, `allow_training` or the password |
| POST | `/api/v1/matches` | Yes | Create a match with its two boxers |
| GET | `/api/v1/matches?limit=&cursor=` | Yes | Your matches, newest first, in pages |
| GET | `/api/v1/matches/{id}` | Yes | One match, or 404 if it is not yours |
| DELETE | `/api/v1/matches/{id}` | Yes | Soft delete: hidden, but still stored |
| PUT | `/api/v1/matches/{id}/rounds` | Yes | Replace all round times (milliseconds) |
| GET, PUT | `/api/v1/matches/{id}/identity-seeds` | Yes | Where each boxer is on a video frame (0 to 1) |
| GET, PUT | `/api/v1/matches/{id}/ring-corners` | Yes | The four floor corners of the ring on a video frame |
| POST | `/api/v1/matches/{id}/uploads` | Yes | Start an upload (needs an `Idempotency-Key` header) |
| POST | `/api/v1/uploads/{id}/parts:sign` | Yes | Links for up to 20 parts, valid 15 minutes |
| GET | `/api/v1/uploads/{id}` | Yes | Which parts arrived, for resuming |
| POST | `/api/v1/uploads/{id}/complete` | Yes | Join the parts into one video |
| DELETE | `/api/v1/uploads/{id}` | Yes | Cancel an upload |
| GET | `/api/v1/videos/{id}/thumbnail?timestamp_ms=` | Yes | One picture from the video, 640 pixels wide |
| POST | `/api/v1/matches/{id}/analysis-jobs` | Yes | Start the analysis (needs an `Idempotency-Key` header) |
| GET | `/api/v1/jobs/{id}` | Yes | Status, stage and progress. Ask every 5 seconds |
| POST | `/api/v1/jobs/{id}/cancel` | Yes | Stop a job |
| POST | `/api/v1/jobs/{id}/retry` | Yes | Continue a failed job |
| GET | `/api/v1/matches/{id}/results/summary` | Yes | Totals, rounds and scoring overview |
| GET | `/api/v1/matches/{id}/results/events` | Yes | Punches and defenses, with filters and pages |
| GET | `/api/v1/matches/{id}/results/analytics` | Yes | Statistics M01 to M25 |
| GET | `/api/v1/matches/{id}/results/scoring` | Yes | AI suggestion, judges and official scores, separately |
| GET | `/api/v1/matches/{id}/results/coaching-report?player_id=&lang=` | Yes | Coach report, `ar` or `en` |
| GET | `/api/v1/matches/{id}/results/media` | Yes | Video links, valid 60 minutes |
| GET | `/api/v1/matches/{id}/results/ring-map?every_ms=` | Yes | Where both boxers stood, seen from above |
| GET | `/api/v1/matches/{id}/results/moments?limit=` | Yes | The clearest moments: stuck near the ropes, pushing forward |
| POST | `/api/v1/matches/{id}/clips` | Yes | A short video of 1 to 20 seconds |
| PUT | `/api/v1/matches/{id}/results/events/{event_id}/correction` | Coach, judge | Say if the AI was right about one punch |
| GET, POST, DELETE | `/api/v1/matches/{id}/corrections` | Coach, judge | All corrections, add a missed punch, undo |
| GET, POST, DELETE | `/api/v1/matches/{id}/share-links` | Yes | Links for people without an account |
| PUT, GET, DELETE | `/api/v1/users/me/picture` | Yes | Your profile picture |
| POST | `/api/v1/contact` | No | A question or complaint |
| GET | `/api/v1/plans` | No | The plans and their prices |
| GET, POST | `/api/v1/payments` | Yes | Your payments, start a payment |
| POST | `/api/v1/payments/{id}/test-result` | Yes | Ends a test payment |
| GET | `/api/v1/shared` | Link | What a visitor sees (`X-Share-Token` header) |
| GET, POST | `/api/v1/athletes` | Yes | Your list of boxers |
| PATCH, DELETE | `/api/v1/athletes/{id}` | Yes | Rename or remove a boxer. His matches stay |
| PUT | `/api/v1/matches/{id}/participants/{P1 or P2}/athlete` | Yes | Say who this boxer is |
| GET | `/api/v1/athletes/{id}/history?metric_key=M01` | Yes | One statistic in all his matches, for a chart |
| GET | `/api/v1/matches/compare?a=&b=` | Yes | How he changed from match a to match b |
| PUT | `/api/v1/matches/{id}/rounds/{n}/judge-assessment` | Coach, judge | Your score for a round |
| PUT | `/api/v1/matches/{id}/rounds/{n}/official-score` | Coach, judge | Copied from the official scorecard |
| POST, DELETE | `/api/v1/matches/{id}/rounds/{n}/officiating-events` | Coach, judge | Referee decisions |

P1 is always the red corner and P2 is always blue.

**Pages:** the list returns `items` and `next_cursor`. Send `next_cursor` back as `?cursor=` to get the next page. `null` means it was the last page.

**Errors:** every error is JSON with `status`, `detail` and a `code` such as `match_not_found`. Apps should check `code`, not the text. `503 service_unavailable` means the database or storage is down for a moment: try again later.

In `/docs`, click **Authorize** and paste the token (starting with `eyJ`, without the word "Bearer").

## Profile

`display_name`, `birth_date`, `gender` (`female`, `male`), `nationality`, `gym` and `favorite_boxer`. All are optional for the API, so older accounts and apps keep working. The web app asks for them when an account is created.

- The API saves the date of birth, not the age, because an age is wrong after the next birthday. The app shows the age.
- `nationality` is a country code such as `EG` (the list is in `countries.py`). The app shows the name in the language of the user.
- Send `""` to clear `gym` or `favorite_boxer`.
- Only the user himself sees these. They are never in share links or training data.

Users must be 15 or older, because Egyptian law asks for the permission of a parent for younger people. A coach can still add younger boxers to his list.

**Terms:** send `terms_version` when the user ticked the box. The API saves the version and the time. After changing the terms, change `TermsVersion` in `schemas.py`, and the website asks everybody again.

## Profile picture

`PUT /users/me/picture` takes the file itself as the body (JPEG, PNG or WebP, up to 10 MB), not JSON. The server cuts it to a square of 512 pixels and saves it as a new JPEG, without the hidden information of the phone, such as the place where it was taken. `picture_at` in `/users/me` says whether there is a picture, and changes with every new one. Only the user can see it.

## Questions and complaints

`POST /contact` works without an account. Every message is saved in the database and sent to `SUPPORT_EMAIL` (in `.env`), and answering that email answers the sender. See the newest messages with:
```
uv run python -m scripts.messages
```

## Payments

Only a test for now: **no real money moves, and a paid plan does not unlock anything yet.**

1. `GET /plans` has the prices. The server decides the price, never the app.
2. `POST /payments` with the plan and `card`, `wallet` or `kiosk` starts a payment.
3. `POST /payments/{id}/test-result` plays the part of the payment company.

`PAYMENTS=off` in `.env` closes it. For real money, a company such as Paymob is needed: it asks for the card number on its own page, and tells the backend the result with a signed message. **Card numbers must never be sent to this API.** The code for it belongs in `services/payments.py`.

## Staying logged in

1. Login returns an `access_token` and a `refresh_token`. Send only the access token with normal requests.
2. When a request answers `401`, send the refresh token to `/auth/refresh`, save **both** new tokens, and repeat the request.
3. If refresh also answers `401`, show the login page.

- **A refresh token works once.** If a used one comes back, somebody may have copied it, so that login ends (`token_reuse_detected`). The app must therefore send only one refresh request at a time.
- The web app keeps both tokens in memory only, never in `localStorage`.
- Changing the password ends every login. Access tokens that already exist still work for up to 15 minutes.

**Limits per minute:** 5 logins for one email from one address, 3 registrations from one address, 300 requests for one user. Over the limit the answer is `429 rate_limited`, and the `Retry-After` header says how many seconds to wait.

## Forgot password

1. `POST /auth/password-reset` with the email. The answer is always `202`, so show "if this account exists, we sent you an email".
2. The email has a link to `WEB_APP_URL/reset-password#token=...`. The web app takes the token after the `#` and sends it with the new password to `/auth/password-reset/confirm`.
3. All devices must log in again.

A link works once and for 30 minutes. One account gets at most 5 emails per hour.

**Without an email account** (`SMTP_HOST` is empty) no email is sent: each one becomes a file in the folder `fake-inbox`. Open the newest file to see the link. For real emails, fill in `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` and `MAIL_FROM` in `.env`, and set `WEB_APP_URL` to the address of the web app.

**Deleting an account** removes the matches, videos, results, corrections and share links at once. It cannot be undone. Backups made before still have the data, so delete old backups too.

## Uploading a video

The video goes straight from the browser to storage, in 16 MiB parts, and never through this server.

1. Start the upload. Save the `upload_id` and use one `Idempotency-Key` per file.
2. Ask for links with `parts:sign`, then `PUT` each part to its link. Keep the `ETag` header of every answer.
3. Send all part numbers and ETags to `complete`.

If the connection drops, `GET /uploads/{id}` lists the parts that arrived, so only the rest are sent. An unfinished upload can be resumed for 24 hours. The limit is one MP4 or MOV per match, up to 4 GiB.

Try it with a real video:
```
uv run python -m scripts.upload_video "C:\path\to\video.mp4"
```

Free the space of unfinished uploads: `uv run python -m scripts.cleanup_uploads`

## Analyzing a video

The API only puts a job in the queue. The worker takes it and runs 16 stages, S0 to S15, in three groups: `ingest` (S0), `analyze` (S1 to S9 and S14) and `post` (S10 to S13 and S15).

```
queued -> running -> succeeded
                  -> failed            (POST retry -> queued)
                  -> retry_scheduled   (temporary problem, tried 3 times)
queued, running, retry_scheduled -> canceled
```

- **The results are fake.** Only S0 (can the video be read?) and S15 (check and save the results) are real. The punches are random and the rest is calculated from them, so that the apps can be built. Every results answer has `"is_placeholder": true`, and the apps must show that to the user.
- Each finished stage is saved, so a retry continues after the last one.
- If a worker dies, its job is noticed after 5 minutes without a sign of life, and continues.
- A match can have only one active job.

Try it with your newest uploaded match, with the server and worker running:
```
uv run python -m scripts.analyze
uv run python -m scripts.analyze --rounds 0:00-3:00,4:00-7:00
```

### Results

- Results are returned exactly as they were saved. The API never calculates them again.
- **Editing rounds or referee decisions after the analysis** starts a short job that repeats only S10 to S15. Follow its `rerun_job_id`. The old results stay readable until it ends.
- **Scores have three separate levels:** the AI suggestion (`AI_ASSIST_NOT_OFFICIAL`, only 10-9 or too close), judges and coaches, and the official scorecard. `derived_after_deductions` is calculated when asked and never saved.
- `contracts.py` is the agreed format. S15 refuses results that do not fit, with `CONTRACT_VIOLATION`, and saves nothing.

| Metric | Meaning | Metric | Meaning |
| --- | --- | --- | --- |
| M01 | Punches | M14 | Combinations |
| M02 | Punches per minute | M15 | Average combination length |
| M03 to M08 | Jab, cross, lead hook, rear hook, lead uppercut, rear uppercut | M16 | Share of single punches |
| M09 | Share of lead hand | M17 | Share of time in guard |
| M10 | Share aimed at the head | M18, M19 | Defensive actions, defensive response rate |
| M11 | Share potentially landed | M20 | Guard recovery time (ms) |
| M12 | Share blocked | M21 to M23 | Active time, distance moved, distance to opponent |
| M13 | Share missed | M24, M25 | Misses forced on the opponent, last round against first |

An AI team adds its stage in `worker/stages.py` with a function that takes `ctx` and returns a `dict`. `ctx.report(0.5)` saves the progress and stops the work if the user canceled, so call it often.

## For the AI teams

`contracts.py` is the agreed format, and `examples/ai-results.json` is a complete example with invented numbers. Check your own file with:
```
uv run python -m scripts.check_ai_file results.json
```
It checks the format, not whether the results are true.

## The ring map

The ring from above, with both boxers. One side of the ring is 1.0 long: far corner `[0, 0]`, right `[1, 0]`, near `[1, 1]`, left `[0, 1]`.

1. The user marks the four floor corners once per video, with `PUT .../ring-corners`. A corner may be outside the picture.
2. The AI says where the boxers stand. S9 returns it as `"ring_map"` (format: `RingMap` in `contracts.py`), and finds the corners in `ctx.read_inputs()["ring_corners"]`.
3. The backend calculates who was nearer the centre, who was near the ropes and who pushed forward, for the match and for every round. The breaks between rounds do not count.

Until the AI runs in the worker, load a file made by `ring_map.py`. Try it with the example, which has real positions from our test clip:
```
uv run python -m scripts.import_ring_map examples/ring-map.json --match MATCH_ID
```

- `positions` is thinned out with `every_ms` (default 200). The numbers always use every position.
- `null` means unknown. With `P1_seen: false` the boxer was hidden and his position was filled in.
- `corners_changed: true` means the corners were edited after the map was made, so it should be made again.

**Pressure** is the share of the time one boxer walks towards the other while the other backs up. It is our own definition (see `services/ringmap.py`), so do not compare it with the "pressure" of other products. It needs at least 3 positions per second.

### Key moments and clips

`GET .../results/moments` finds the clearest moments: a boxer near the ropes for 2 seconds or longer, or pushing for 1 second or longer. If two are mostly the same moment, only the clearer one is shown.

Send the `clip_start_ms` and `clip_end_ms` of a moment to `POST .../clips` for a short video (at most 1280 pixels wide, MP4, small enough for WhatsApp). The first time takes a few seconds, then it is kept. The link works for 60 minutes and saves the file. Any other part of the match works too, from 1 to 20 seconds.

## Corrections and training data

A coach can say `confirmed`, `wrong` (with the right value) or `not_real` about every punch and defense, or add one the AI `missed`. The AI result and the statistics never change: corrections are listed next to the events. They stay after a recalculation.

They can become training data, but only from users who set `allow_training` to true (it is off for everybody):
```
uv run python -m scripts.export_corrections
```
Each line has the video id, the time, what the AI said and what is right. There are no names, emails or notes in it, and corrections of fake results are left out.

## Share links

`POST /matches/{id}/share-links` returns a `url` for WhatsApp or email. It works for 7 days (1 to 90 with `expires_in_days`) and can be removed at any time.

- The visitor sees the names of the boxers, the summary and the ring map. The video and one coach report are included only if `include_video` or `coach_report_for` asks for them.
- He never sees the account, notes, judge scores or other matches.
- The web app opens `/shared#token=...` and sends the token in the `X-Share-Token` header to `GET /shared`.
- The `url` is shown only once. The database keeps only a hash.

## Following a boxer

P1 and P2 are only sides of one match. To follow a real person, connect him to an athlete:

1. `POST /athletes` with his name, once.
2. Send his `athlete_id` with the participant when creating a match, or connect an old match with `PUT .../participants/P1/athlete`.
3. `GET /athletes/{id}/history?metric_key=M01` gives one point per analyzed match, oldest first. `GET /matches/compare` gives all statistics of two matches with `diff` = b minus a.

The numbers are read from the saved results, never calculated again. Matches can have different lengths, so statistics such as punches per minute (M02) compare better than totals.

**Always show the `warnings`:** `placeholder_data` (some results are fake), `different_pipelines` (another AI version, so a change may not be the boxer), `different_metric_definitions` (not comparable, `diff` is null).

## Every day

With Docker Desktop open, this starts everything in one terminal: Docker services, database tables, storage, the server and one worker.
```
uv run python -m scripts.start
```
Run it again after every code update. It stops older workers first, because a worker keeps the code it started with.

Check the whole system, for example before a presentation. It uses its own account and test video:
```
uv run python -m scripts.check_all
```

The steps of `scripts.start` can also be run one by one: `docker compose up -d --wait`, `uv run alembic upgrade head`, `uv run python -m scripts.setup_worker_user`, `uv run python -m scripts.setup_storage`, `uv run uvicorn main:app --reload` and, in a second terminal, `uv run python -m scripts.run_worker`.

## Docker services

| Service | Address | What it is for |
| --- | --- | --- |
| PostgreSQL 18.7 | `localhost:5432` | Users, matches and results |
| Valkey 9.2.2 | `localhost:6379` | Jobs waiting for a worker |
| SeaweedFS 4.57 | `localhost:8333` | Videos |

- Start: `docker compose up -d --wait`
- Stop, keeping all data: `docker compose stop`
- **`docker compose down -v` deletes all data.** Do not use it unless you mean it.

The ports are open only to your own computer. The API's storage key can use only the `boxing-media` bucket. If you change `CORS_ORIGINS`, run `setup_storage` again.

## Backups

Save the database and all videos into one zip file. The server may keep running:
```
uv run python -m scripts.backup
```
It goes to the folder `backend-backups`, next to the project, and is checked after saving. Copy it to a USB disk or a private cloud folder too, because a backup on the same laptop is lost together with the laptop. For another folder, add `--to D:\backups`.

Bring back the newest backup, or a chosen one. Stop the server first:
```
uv run python -m scripts.restore
uv run python -m scripts.restore "C:\path\to\backup.zip"
```
**This replaces everything in the database.** It asks first, and saves the current state in `backend-backups/before-restore`.

- The file contains private data (emails, password hashes, videos). Never share it or put it in Git.
- `.env` is not included. On a new computer, make a new one with `setup_env`, run `scripts.start` once, stop it, and then restore. Users must log in again.
- Unfinished uploads are not included.

## Tests

```
uv run pytest
```

To run the same tests on PostgreSQL, set `TEST_DATABASE_URL` to an empty database whose name ends in `_test` (it is erased).

The tests use a temporary in-memory database and a test secret, so they never touch your real data or `.env`. Run them before every commit.

### Checks on GitHub

After every push, GitHub runs `.github/workflows/ci-python.yml`: style, types, migrations and all tests on PostgreSQL. The result is in the **Actions** tab. To run the same checks before a push:
```
uv run ruff format .
uv run ruff check .
uv run mypy .
uv run python -m scripts.export_openapi
uv run pytest
```

`openapi.json` is the exact description of the API, for the app developers. GitHub refuses a change of the API without an updated file.

## Database migrations

```
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
uv run alembic downgrade -1
```

Always read a new migration file before applying it. It must not contain `drop_table` unless you mean it.

A new table is closed to the worker. If the worker needs it, add it to `RIGHTS` in `scripts/setup_worker_user.py`.

## Security rules

- Nobody can register as a `judge`, because judges will write official scores. To make one: `uv run python -m scripts.set_role person@example.com judge`
- The worker has its own database user. The database refuses if AI code tries to write judge scores, official scores or referee decisions, or to read accounts.
- Refresh tokens, password links and share links are stored only as SHA-256 hashes.
- If Valkey is down, login still works but the limits are off until it is back.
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
| `countries.py` | The countries for the nationality |
| `contracts.py` | The format of the results, shared with the AI teams |
| `config.py` | Reads and checks all settings (`.env`) |
| `models.py` | Database tables |
| `db.py` | Database connection |
| `storage.py` | Video storage connection |
| `mailer.py` | Sends emails, or saves them in `fake-inbox` |
| `queue_client.py` | Job queue connection |
| `compose.yaml` | The Docker services |
| `worker/` | The analysis: queue settings, stages, and what the worker does |
| `scripts/` | Commands you run by hand |
| `security.py` | Password hashing and tokens |
| `tests/` | Automated tests |
| `migrations/` | Alembic migrations |
| `.env.example` | List of settings with fake values |
| `DEMO.md` | What to show in a presentation |
| `openapi.json` | Description of the API, created by `scripts.export_openapi` |
| `.github/workflows/` | The checks GitHub runs |
| `.gitattributes` | Keeps line endings identical on Windows and Linux |
