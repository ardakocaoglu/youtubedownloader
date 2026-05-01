# YTGRAB

A simple, retro-styled web UI for downloading YouTube videos and audio. It uses `yt-dlp` under the hood to handle the downloads.

The project is split into two simple files:
- `server.py`: A lightweight Flask backend that runs the yt-dlp processes.
- `index.html`: The frontend interface. No build steps required, just open it in a browser.

## Requirements

Before running the app, you need to have **Python** and **FFmpeg** installed. FFmpeg is necessary because yt-dlp needs it to merge high-quality video and audio streams together.

- **Windows**: `choco install ffmpeg`
- **Mac**: `brew install ffmpeg`
- **Linux**: `sudo apt install ffmpeg`

## How to run

1. Install the Python dependencies:
   ```bash
   pip install yt-dlp flask flask-cors
Start the backend server:

Bash
python server.py
The server will start running on http://localhost:5000.

Open index.html in your web browser. (If you are using VS Code Live Server, you can serve it on a different port, like 5533, to avoid conflicting with the backend).

Check the top right corner of the page to make sure the server status says "Connected". Paste a YouTube link, preview it, and add it to your queue to start downloading.
