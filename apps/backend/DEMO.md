# Demo, about 5 minutes

## The day before

1. Start everything: `uv run python -m scripts.start`
2. In a second terminal: `uv run python -m scripts.check_all`. It must end with "Everything works".
3. Upload the video you want to show, so it is ready: `uv run python -m scripts.upload_video "C:\path\to\video.mp4"`
4. Analyze it once, with the real round times: `uv run python -m scripts.analyze --rounds 0:00-3:00,4:00-7:00`
5. Save everything: `uv run python -m scripts.backup`

Keep a screen recording of a good run, in case something fails in the room.

## 10 minutes before

1. Open Docker Desktop, then run `uv run python -m scripts.start` and wait for `ready`.
2. Run `uv run python -m scripts.check_all` once more.
3. Make the terminal text bigger (Ctrl and +). Close `.env` and anything private.

## What to show

| Step | Show | Say |
| --- | --- | --- |
| 1 | http://localhost:8000/docs | "This is the backend. The web app talks to it through these addresses." |
| 2 | `uv run python -m scripts.check_all` | "This acts like a real user: account, match, upload, analysis, scores." |
| 3 | The lines of the check, one by one | "Another user cannot see this match. The official score stays separate from the AI." |
| 4 | `uv run python -m scripts.analyze` | "A worker does the analysis in 16 stages, and we can follow the progress." |
| 5 | GitHub, **Actions** tab | "Every change is tested automatically." |

Two extra things that people remember:

- **The ring map is real.** Load it with `uv run python -m scripts.import_ring_map examples/ring-map.json --match MATCH_ID`, then open `/results/ring-map`. These are real positions from a real match clip. `/results/moments` then lists the key moments, and `POST /clips` cuts a video of one. The example fits our test clip only.
- **The coach teaches the AI.** Correct one punch in `/docs`. The AI result stays, and the correction can become training data if the user allows it.

## Say this clearly

**The analysis results are not real yet.** The punches and scores are generated sample data, so that the web app can be built before the AI is ready. Every answer says so with `"is_placeholder": true`.

What is real: accounts, security, video upload, the job queue, progress, crash recovery, calculating the statistics from the punches, and keeping AI, judge and official scores apart.

## Questions you may get

- **Why a separate worker?** Analyzing a video takes minutes. The server must keep answering other users meanwhile.
- **What if the worker crashes?** Finished stages are saved. The job continues after the last one.
- **Can the AI change the official score?** No. The worker has its own database user, and the database refuses it.
- **Where are the videos?** In our own storage service. The browser sends them there directly, in parts, and can continue after a lost connection.
- **What comes next?** Connecting the real AI stages in `worker/stages.py`. The format of the results is already agreed in `contracts.py`.

## If something fails

- Stop with Ctrl + C and run `uv run python -m scripts.start` again. No data is lost.
- "Docker services" fails: open Docker Desktop and wait for "Engine running".
- Never run `docker compose down -v`. It deletes everything.
