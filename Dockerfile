# Backend for the YouTube Trimmer: Flask + yt-dlp + ffmpeg.
# This runs on any host that allows native binaries and subprocesses
# (Render, Railway, Fly.io, a VPS, ...). It CANNOT run on Cloudflare Workers.
FROM python:3.12-slim

# ffmpeg: the actual trim/convert engine yt-dlp shells out to.
# deno:   a JS runtime yt-dlp uses for reliable (un-throttled) extraction.
# curl/ca-certificates/unzip: needed to fetch and install deno.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg curl ca-certificates unzip \
    && rm -rf /var/lib/apt/lists/*

# Install deno into a system-wide location that's on PATH.
ENV DENO_INSTALL=/usr/local
RUN curl -fsSL https://deno.land/install.sh | sh \
    && deno --version

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Most platforms inject $PORT; default to 8080 for local `docker run`.
ENV PORT=8080
EXPOSE 8080

# Single worker because job state (JOBS dict) lives in memory; gthread + a
# disabled timeout keep the SSE progress streams alive.
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 8 --worker-class gthread --timeout 0 app:app"]
