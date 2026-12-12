# CLIPFORGE AI

**From hours to highlights.**

Local-first desktop app that turns long-form videos into short clips.

- **Stack:** Tauri 2 · React + TypeScript + Vite · Tailwind · Python + FastAPI · SQLite · FFmpeg · faster-whisper · Librosa · optional Ollama
- **Platform (MVP):** Windows desktop
- **Processing:** Fully local. Source videos never leave the machine unless the user explicitly authorizes external processing.

## Windows: one-click launch

Double-click **`START_APP.bat`** in this folder.

- First run creates a Python venv, installs backend deps, and runs `npm install`.
- Opens two console windows: **CLIPFORGE Backend** and **CLIPFORGE Frontend**.
- Frontend: http://127.0.0.1:5173  
- Backend health: http://127.0.0.1:8741/health  
- Use **`STOP_APP.bat`** to close them.

## Quick start (development)

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m clipforge --data-dir /tmp/clipforge-dev --port 8741 --token dev-token-change-me
```

### Frontend (web only)

```bash
cd app
npm install
VITE_API_URL=http://127.0.0.1:8741 VITE_API_TOKEN=dev-token-change-me npm run dev
```

### Full Tauri shell

```bash
cd app
npm run tauri dev
```

## Documentation

- [Architecture v2](docs/ARCHITECTURE.md) — source of truth
- [Feature status](docs/FEATURE_STATUS.md)
- [Milestones & acceptance tests](docs/MILESTONES.md)

## Status

M0 (Local foundation) is in progress. See `docs/FEATURE_STATUS.md`.
