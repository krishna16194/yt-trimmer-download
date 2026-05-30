# 🎬 YouTube Trimmer & Downloader

A small local web app: paste a YouTube link, pick a **From / To** time window,
and download just that slice as **MP4 video** or **MP3 audio**.

Cuts are **exact** (re-encoded at the boundaries via `--force-keyframes-at-cuts`).

## How it works
- **yt-dlp** downloads only the selected section of the video.
- **ffmpeg** trims/converts it (yt-dlp calls ffmpeg internally).
- **Flask** serves a one-page UI on your machine.

## Requirements (already installed on this machine)
- Python 3
- `pip install flask yt-dlp`
- `ffmpeg` (installed via `winget install Gyan.FFmpeg`)

## Run
Double-click **`run.bat`**, or from a terminal:

```powershell
cd yt-trimmer
python app.py
```

Then open <http://127.0.0.1:5000>.

## Using it
1. Paste a YouTube URL.
2. (Optional) Click **Fetch info** to see the title, thumbnail and length —
   the **To** field auto-fills with the full duration.
3. Set **From** and **To** (`mm:ss` or `h:mm:ss`, e.g. `1:30` or `0:01:30`).
4. Choose **MP4 video** or **MP3 audio**.
5. Click **Download clip** — the file saves through your browser.

## Notes
- Finished clips are also kept under `downloads/` and auto-cleaned after 2 hours.
- Only download content you have the rights to. Respect YouTube's Terms of Service.
- If `ffmpeg` shows as "not found", open a **new** terminal (so the updated PATH
  loads) and run again — the app also auto-detects the winget install location.
```
