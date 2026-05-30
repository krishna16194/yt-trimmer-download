# 🎬 YouTube Trimmer & Downloader

Paste a YouTube link, pick a **From / To** time window, and download just that
slice as **MP4 video** or **MP3 audio**. Cuts are **exact** (re-encoded at the
boundaries via `--force-keyframes-at-cuts`).

## Architecture

This is a **two-part** app:

| Part | What | Where it can run |
|------|------|------------------|
| **Front-end** | static `index.html` + `config.js` | Cloudflare Pages/Workers, or any static host |
| **Backend** | Flask + `yt-dlp` + `ffmpeg` | a host that allows native binaries & subprocesses (Render, Railway, Fly.io, a VPS, Docker) |

> ⚠️ **The backend cannot run on Cloudflare Workers.** Workers can't spawn
> subprocesses, run the native `ffmpeg` binary, run `yt-dlp`, or use a
> filesystem. Cloudflare only serves the static front-end; the trimming work
> must happen on a real server. That's why a Cloudflare-only deploy shows the
> "ffmpeg wasn't found" warning — there's no backend behind it.

The front-end reads `window.API_BASE` from `config.js` and sends all API
requests (`/info`, `/start`, `/progress`, `/file`) there.

## How it works
- **yt-dlp** downloads only the selected section of the video.
- **ffmpeg** trims/converts it (yt-dlp calls ffmpeg internally).
- **Flask** exposes the API and (locally) serves the one-page UI.

## Run locally
Requirements: Python 3, `ffmpeg`, and (optionally) `deno`.

```powershell
pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:5000>. Locally `config.js` has `API_BASE = ""`, so
the page talks to the same Flask server — no extra setup.

## Deploy (split front-end + backend)

### 1. Deploy the backend
Use the included `Dockerfile` (installs ffmpeg + deno + the Python deps) on any
container host:

- **Render / Railway / Fly.io**: point the service at this repo; they build the
  `Dockerfile` automatically. The platform injects `$PORT`; gunicorn binds to it.
- **Local Docker test**:
  ```bash
  docker build -t yt-trimmer .
  docker run -p 8080:8080 yt-trimmer
  ```

Optional env vars:
- `ALLOWED_ORIGIN` — restrict CORS to your front-end URL (default `*`).
- `PORT` — port to bind (most platforms set this for you).

Confirm it's healthy: `GET https://<your-backend>/health` →
`{"ok": true, "ffmpeg_ok": true, ...}`.

### 2. Point the front-end at the backend
Edit [`templates/config.js`](templates/config.js):

```js
window.API_BASE = "https://your-backend.onrender.com"; // no trailing slash
```

### 3. Deploy the front-end to Cloudflare
The static assets live in `templates/` (see `wrangler.jsonc`):

```bash
npx wrangler deploy
```

Open the Cloudflare URL. The page checks `/health` on your backend; if it's
reachable and ffmpeg is present, no warning shows and trimming works.

> **CORS note:** the front-end and backend are now on different origins, so the
> backend sends CORS headers. Set `ALLOWED_ORIGIN` to your Cloudflare URL in
> production to lock it down.

## Using it
1. Paste a YouTube URL.
2. (Optional) The title, thumbnail and length load automatically; **To**
   auto-fills with the full duration.
3. Set **From** and **To** (`mm:ss` or `h:mm:ss`, e.g. `1:30` or `0:01:30`).
4. Choose **MP4 video** or **MP3 audio**.
5. Click **Download clip** — the file saves through your browser.

## Notes
- Finished clips are kept under `downloads/` on the backend and auto-cleaned
  after 2 hours.
- Backend job state is in memory, so the Docker image runs a **single** gunicorn
  worker (multiple threads). Don't scale it to multiple workers/instances.
- Only download content you have the rights to. Respect YouTube's Terms of Service.
