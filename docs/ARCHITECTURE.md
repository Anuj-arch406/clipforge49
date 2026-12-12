# CLIPFORGE AI — Architecture v2 (Local-First Desktop)

*From hours to highlights.*

This document **replaces** the Supabase/Next.js/Celery architecture (v1). It reflects the finalized decisions: local-first processing, all creator types, low budget (open-source and free tools), Windows desktop first, with macOS, Linux, a mobile companion and cloud-connected features later.

**Status legend used throughout the repo:** `IMPLEMENTED`, `PARTIAL`, `NOT STARTED`, `MOCKED`. Live status is tracked in `docs/FEATURE_STATUS.md`.

---

## 1. Principles

1. **Local by default.** Source videos never leave the machine without explicit, per-action user permission. No telemetry containing media or transcripts.
2. **No paid infrastructure for the MVP.** No Supabase, Redis, Celery or cloud accounts required.
3. **Real or labeled.** No fabricated progress, AI results or estimates. Progress comes from the worker; estimates come from measured throughput on this machine and are shown as ranges.
4. **Crash-safe.** All job state lives in SQLite. Killing the app or rebooting the PC never loses completed work.
5. **Milliseconds are canonical.** Every time value is an integer millisecond offset into the original file.
6. **Optional, interchangeable AI.** The app works end to end with only FFmpeg + faster-whisper + Librosa heuristics. LLM and vision providers (Ollama first) improve ranking and explanations but are never required.
7. **GPU if available, CPU always works.**
8. **Cloud features are separate modules** that are off by default and clearly state what they need.

---

## 2. System overview

```
┌────────────────────────── Windows desktop app ──────────────────────────┐
│                                                                          │
│  Tauri 2 shell (Rust)                                                    │
│   ├─ WebView2: React + TS + Vite + Tailwind UI                           │
│   ├─ Native: file dialogs, drag-drop paths, open-in-Explorer, tray       │
│   └─ Sidecar supervisor: spawns / health-checks / restarts Python        │
│            │                                                             │
│            │ HTTP + WebSocket on 127.0.0.1:<random port>, bearer token   │
│            ▼                                                             │
│  Python sidecar (one process, PyInstaller-bundled in release)            │
│   ├─ FastAPI app           (API, validation, reads/writes SQLite)        │
│   └─ Worker loop           (claims jobs, runs pipeline stages)           │
│            │                                                             │
│            ├─ SQLite (WAL)           app.db: projects, jobs, transcripts…│
│            ├─ FFmpeg / ffprobe       subprocess, arg lists, no shell     │
│            ├─ faster-whisper         CPU or CUDA                         │
│            ├─ Librosa                audio features                      │
│            └─ Ollama (optional)      http://127.0.0.1:11434              │
│                                                                          │
│  Local filesystem: originals (referenced in place), proxies, audio,      │
│  frames, exports, logs                                                   │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Tauri ↔ Python integration

### 3.1 Why a sidecar over HTTP
- The FFmpeg/Whisper/Librosa ecosystem is Python; Tauri's Rust side stays thin and rarely changes.
- The frontend talks to a normal local REST API, which is easy to test without Tauri (browser + pytest).
- The same API later serves a mobile companion on the LAN, if the user opts in.

### 3.2 Lifecycle
1. Tauri starts. The Rust supervisor picks a **free port on 127.0.0.1** and generates a **random 256-bit session token**.
2. It spawns the Python sidecar with `--port`, `--data-dir`, and the token passed via an **environment variable** (not command line, so it does not show in process listings).
3. It polls `GET /health` until ready (timeout, then a visible error screen with the log path).
4. The frontend asks Tauri for `{baseUrl, token}` through a Tauri command (`get_backend_info`). The token is never written to disk.
5. If the sidecar dies, the supervisor restarts it with backoff and tells the UI (event `backend://status`). Jobs resume automatically (section 6).
6. On quit, the supervisor sends `POST /shutdown` (graceful: worker finishes or checkpoints its current unit), then kills after a timeout. On Windows the sidecar is placed in a **Job Object** so FFmpeg children die with it if the app is force-killed.

### 3.3 Security
- Bind to loopback only. Every request requires `Authorization: Bearer <token>`; CORS allows only the Tauri origin (and `http://localhost:5173` in dev).
- Tauri capabilities are minimal (dialog, shell sidecar spawn, fs scoped to the user-chosen data directory).
- File paths from the UI are validated server-side (exists, is a regular file, extension/probe allow-list). Paths are never interpolated into shell strings.
- Source videos are **referenced in place** by default (no copy), with an option to copy into the library.

### 3.4 Dev mode
`npm run dev` (web only, uses `VITE_API_URL` + a dev token) and `npm run tauri dev` (full shell). Backend runs standalone via `python -m clipforge` so frontend and backend are developed and tested independently.

---

## 4. Data & storage layout

User data directory (default `%LOCALAPPDATA%\ClipForge`, configurable; the app warns if it is on a nearly full drive):

```
ClipForge/
├─ app.db                    # SQLite (WAL)
├─ logs/clipforge.log        # rotating
├─ models/                   # downloaded whisper models (user-approved download)
├─ projects/<project_id>/
│  ├─ proxy.mp4              # low-res editing/analysis proxy
│  ├─ audio/chunk_0000.flac  # extracted audio chunks
│  ├─ frames/<ts_ms>.jpg     # sampled frames
│  ├─ renders/               # in-progress renders (*.part)
│  └─ exports/               # finished exports
└─ tmp/                      # scratch, cleaned on start
```

Originals stay where the user keeps them; the DB stores absolute path, size, mtime and a quick fingerprint (size + hash of first/last 1 MB) so we can detect a moved or modified file instead of silently reprocessing the wrong data.

---

## 5. Database schema (SQLite)

Conventions: `id` is a UUID text key; timestamps are UTC ISO-8601 text; all media times are `*_ms INTEGER`; `PRAGMA journal_mode=WAL; foreign_keys=ON; busy_timeout=5000`. Schema is versioned by numbered SQL migrations in `backend/clipforge/db/migrations/`, tracked in `schema_migrations`.

### M0 tables (implemented in this milestone)
- `schema_migrations(version, applied_at)`
- `settings(key, value_json)` — user preferences (data dir, hardware overrides, provider choices)
- `jobs` — see section 6
- `job_stages` — see section 6
- `job_events(id, job_id, ts, level, message, data_json)` — append-only log shown in the UI

### Later-milestone tables (designed now, created in the milestone that needs them)
- `projects(id, title, profile_id, status, settings_json, created_at, updated_at)`
- `content_profiles(id, name, builtin, weights_json, clip_length_min_ms, clip_length_max_ms, signals_json)` — gaming, podcast, interview, education, reaction, entertainment, general
- `source_videos(id, project_id, path, size_bytes, mtime_ns, fingerprint, duration_ms, width, height, fps, video_codec, audio_streams_json, proxy_path, rights_confirmed_at)`
- `media_chunks(id, source_video_id, idx, start_ms, end_ms, audio_path, status)`
- `transcript_segments(id, source_video_id, chunk_id, start_ms, end_ms, text, words_json, confidence)` — index `(source_video_id, start_ms)`
- `audio_events(id, source_video_id, start_ms, end_ms, kind, intensity)` — index `(source_video_id, start_ms)`
- `frame_samples(id, source_video_id, ts_ms, path, reason, vision_json)`
- `candidates(id, source_video_id, start_ms, end_ms, category, signals_json, merged_from_json)`
- `clips(id, project_id, candidate_id, start_ms, end_ms, score, score_breakdown_json, explanation, explanation_source, title, description, hashtags_json, status, edit_state_json)`
- `caption_templates(id, name, builtin, style_json)` and `clip_captions(clip_id, template_id, segments_json)`
- `exports(id, clip_id, aspect_ratio, width, height, format, path, status, error, job_id)`
- `brand_kits(id, name, colors_json, fonts_json, logo_path, watermark_json)`
- `throughput_samples(id, stage, hardware_key, media_ms, wall_ms, created_at)` — feeds honest processing estimates

### Future cloud tables (not created until the cloud module exists)
`connected_accounts`, `publish_targets`, `scheduled_posts`, `post_metrics`, `subscriptions`.

---

## 6. Local job management & crash recovery

### 6.1 Model
- `jobs(id, project_id, kind, status, priority, attempts, max_attempts, run_after, lease_owner, lease_expires_at, last_error, params_json, created_at, updated_at, finished_at)`
  status: `queued | running | paused | succeeded | failed | cancelled`
- `job_stages(id, job_id, stage, ordinal, status, progress, units_done, units_total, attempts, checkpoint_json, error, started_at, finished_at)`
  status: `pending | running | done | failed | skipped`
- `progress` and `units_done/total` are written by the stage itself from real work (e.g. chunks transcribed, ms of audio extracted).

### 6.2 Claiming & leases
A single persistent worker loop (inside the sidecar process, in a dedicated thread/process pool) claims work atomically:

```sql
UPDATE jobs SET status='running', lease_owner=:me, lease_expires_at=:now+30s, attempts=attempts+1
WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after<=:now
            ORDER BY priority DESC, created_at LIMIT 1)
RETURNING *;
```
The worker renews its lease every few seconds (heartbeat). Heavy stages (FFmpeg, Whisper) run in **child processes** so a native crash cannot corrupt the API process, and so they can be killed on cancel.

### 6.3 Recovery
- **On every sidecar start** (after crash, force-quit or reboot): any job in `running` whose lease has expired is returned to `queued`; its stages in `running` return to `pending` with their `checkpoint_json` intact. Leftover `*.part` files and `tmp/` are cleaned.
- **Checkpoints are per unit of work**, not per stage: e.g. transcription checkpoints after every chunk, so an 8-hour file resumes at the next unfinished chunk. Outputs are written to `*.part` then atomically renamed; a stage is only `done` after the rename and DB commit.
- **Idempotent stages:** re-running a stage on an already-complete unit is a no-op (verified by file existence + size/duration check, not trust).
- **Source changed?** Before resuming, the fingerprint is rechecked; if the original moved or changed, the job pauses with a clear "file changed/missing, relink?" state instead of producing wrong timestamps.

### 6.4 Retries
- Transient failures (I/O hiccup, FFmpeg non-zero exit, OOM kill) retry with exponential backoff up to `max_attempts` (default 3), per stage.
- Deterministic failures (corrupt file, no audio stream, unsupported codec) fail fast with a human-readable cause and no retries.
- Failed jobs stay inspectable (events + stderr tail) and can be retried from the failed stage.

### 6.5 Controls
Pause, resume, cancel (kills child process, removes partials), reprioritize. Computer sleep/shutdown simply looks like a crash and is recovered by 6.3.

---

## 7. Processing pipeline (local)

Stages are fixed in order; each is a module implementing `Stage.run(ctx)` with checkpoint support. **M0 builds the engine only; stages arrive in later milestones.**

| # | Stage | Tool | Milestone |
|---|---|---|---|
| 1 | Probe + validate | ffprobe | M3 |
| 2 | Proxy (e.g. 540p, keyframe-friendly, faststart) | FFmpeg (NVENC/QSV/AMF if present, else libx264) | M3 |
| 3 | Audio extract (mono 16 kHz FLAC, chunked ~10 min, small overlap) | FFmpeg | M3 |
| 4 | Transcribe (word timestamps, per chunk, overlap de-dup) | faster-whisper | M4 |
| 5 | Audio analysis (loudness peaks, silence, energy, laughter-like heuristics) | Librosa | M5 |
| 6 | Adaptive frame sampling (baseline + denser around audio/speech spikes, scene changes) | FFmpeg | M5 |
| 7 | Candidate discovery (windowed, profile-driven) | heuristics; optional Ollama | M5 |
| 8 | Boundary refinement (sentence / silence snap) | rules | M5 |
| 9 | Duplicate removal + merge (overlap and near-duplicate text) | rules | M5 |
| 10 | Rank + explain (configurable weights per content profile) | rules; optional Ollama | M5 |
| 11 | Render (trim, crop, 4 aspect ratios, burned subtitles) | FFmpeg + ASS | M7–M8 |

**AI never sees the whole video.** Optional LLM/vision providers receive one bounded window at a time (transcript excerpt + signals, or a handful of frames). Without a provider, ranking uses measurable signals and explanations are template-generated from those signals and labelled `explanation_source = "rules"`, never presented as AI.

**Content profiles** (gaming, podcast, interview, education, reaction, entertainment, general) are data, not code: signal weights, preferred clip lengths, sensitivity to laughter/loudness/silence, and whether visual signals matter. Users can duplicate and edit them. We do not claim any clip will perform well.

### Provider abstraction
`TranscriptionProvider`, `LLMProvider`, `VisionProvider` interfaces with a registry and per-capability selection in settings. Defaults: faster-whisper (transcription), `none` (LLM/vision). Ollama is an opt-in adapter. A cloud provider could be added later behind the same interface, requiring explicit consent and a visible "this sends data off your machine" warning.

---

## 8. Hardware & disk limits (be honest in the UI)

### Disk
- A 5–8 h 1080p60 recording is commonly **15–60 GB** (bitrate dependent). Originals are referenced in place, not copied.
- Per-project working set (estimates, validated against real files in M3):
  - Proxy 540p: roughly 0.5–1.5 GB per 8 h depending on settings
  - Audio chunks (FLAC, mono 16 kHz): roughly 0.3–0.6 GB per 8 h
  - Frames (JPEG, adaptive): about 0.1–2 GB depending on density
  - Each export: a few MB to a few hundred MB
- **Preflight checks** before every job: required free space (estimated, +20% margin) on the data drive and export drive; refuse to start rather than fail at hour 5. Re-check between stages; pause (not fail) if space drops below a floor.
- Cleanup tools: delete proxies/frames/audio for a project while keeping transcripts and clips.

### CPU / RAM
- FFmpeg audio extraction and proxy encoding are I/O and CPU bound; Whisper dominates compute.
- Whisper memory use depends on model: roughly `tiny/base` ~1 GB, `small` ~2 GB, `medium` ~5 GB, `large-v3` ~10 GB (CPU fp32); GPU int8/fp16 uses less VRAM (`large-v3` needs around 4–6 GB VRAM in int8/fp16). Treat these as approximate; the app measures at runtime.
- Realistic speeds vary hugely: CPU-only `small` can run near or below real time on weak laptops, meaning an 8 h video could take many hours. NVIDIA GPU with CUDA is typically many times faster than real time.

### GPU
- **Transcription:** CUDA (NVIDIA) via CTranslate2 only. AMD/Intel GPUs fall back to CPU for faster-whisper.
- **Encoding:** NVENC (NVIDIA), QSV (Intel), AMF (AMD) used for proxy/render when FFmpeg reports them working, with a verified test encode, else libx264.
- Detection on startup: `nvidia-smi`, FFmpeg encoder probe, CTranslate2 CUDA device count. A "Hardware" panel shows what was detected and what was actually verified.

### Honest processing estimates
- First run: show **ranges** with a "based on your hardware class, not measured yet" label, or no number.
- After the first real chunks complete, estimates use **measured throughput** (`throughput_samples`), shown as "~X–Y remaining" and updated live. We never display a precise ETA we cannot justify.
- Presets: Fast (small model, sparse frames), Balanced, Thorough, with the estimated time and disk cost per preset on the new-project screen.

### Other limits to state in the app
- Laptops throttle; sleeping the PC pauses work (recovered on wake/restart).
- Variable-frame-rate screen recordings can drift; we normalize on proxy/audio extraction and keep timestamps tied to the original's stream timestamps.
- Very large files require NTFS (not FAT32) for the data directory.

---

## 9. Future modules: what needs the internet or a running PC

| Feature | Needs | Works with PC off? |
|---|---|---|
| Local processing, editing, export | Nothing | N/A |
| Manual upload via YouTube/Instagram **while app is open** | OAuth + official APIs, internet | No |
| **Scheduled publishing** | A server that stays online (cloud scheduler) holding the user's OAuth tokens and **the uploaded video file** | **Only if the file is uploaded to the cloud service**. A desktop-only scheduler publishes only while the app is running and the PC is awake |
| Analytics & posting-time suggestions | Account APIs + internet; suggestions only as good as the account data returned | No (data fetched when online) |
| Subscription / licensing | Payment provider + server | Offline grace period, if designed |
| Mobile companion | LAN pairing (local) or cloud relay (remote) | LAN mode needs the PC on |
| Cloud-connected processing | Hosted workers, storage cost | Yes, but not "local" and not free |

Design consequences:
- Publishing is a **separate module** (`modules/publishing`) behind a feature flag, with its own tables and a clear "Requires cloud" or "Requires app running" badge on every related control.
- Two honest scheduling modes will be offered: **(a) "Publish while app is open"** (desktop scheduler, warns if the PC is off at the scheduled time and publishes late or marks missed, per user choice) and **(b) "Cloud scheduling"** (explicit opt-in: uploads that clip, and only that clip, to a service we operate or the user hosts).
- Platform review for YouTube/Instagram APIs takes time and has account-type requirements; start the application process before building the module.

---

## 10. Repository structure

```
clipforge/
├─ README.md
├─ docs/
│  ├─ ARCHITECTURE.md          # this file
│  ├─ FEATURE_STATUS.md        # IMPLEMENTED / PARTIAL / NOT STARTED
│  ├─ MILESTONES.md            # milestone plan + acceptance tests
│  └─ DECISIONS.md             # ADRs
├─ backend/                    # Python sidecar
│  ├─ pyproject.toml
│  ├─ clipforge/
│  │  ├─ __main__.py           # python -m clipforge
│  │  ├─ app.py                # FastAPI factory
│  │  ├─ config.py             # settings from env/args
│  │  ├─ logging_setup.py
│  │  ├─ security.py           # token auth
│  │  ├─ db/
│  │  │  ├─ connection.py
│  │  │  ├─ migrate.py
│  │  │  └─ migrations/0001_init.sql
│  │  ├─ api/                  # routers: health, system, jobs, settings
│  │  ├─ jobs/                 # repository, worker, leases, recovery, stages base
│  │  ├─ system/               # hardware + disk probes
│  │  ├─ pipeline/             # stages (later milestones)
│  │  ├─ providers/            # transcription/llm/vision interfaces (later)
│  │  └─ media/                # ffmpeg wrappers (later)
│  └─ tests/
├─ app/                        # frontend + Tauri
│  ├─ package.json
│  ├─ vite.config.ts
│  ├─ index.html
│  ├─ src/
│  │  ├─ main.tsx, App.tsx, router
│  │  ├─ styles/tokens.css, index.css
│  │  ├─ lib/{api,backend,format,cn}.ts
│  │  ├─ components/ui/        # design system primitives
│  │  ├─ components/layout/    # AppShell, Sidebar, Topbar
│  │  ├─ features/             # dashboard, new-project, processing, clips, editor, captions, brand, calendar, accounts, analytics, settings
│  │  └─ test/
│  └─ src-tauri/
│     ├─ Cargo.toml, tauri.conf.json, capabilities/
│     └─ src/{main.rs, sidecar.rs}
└─ scripts/                    # dev helpers
```

---

## 11. Frontend design system — CLIPFORGE Crimson Studio

| Token | Value |
|---|---|
| Background | `#101114` |
| Sidebar | `#141519` |
| Card | `#191B21` |
| Elevated | `#252831` |
| Primary | `#E63946` |
| Secondary | `#865DFF` |
| Text | `#FFFFFF` |
| Text secondary | `#A1A1AA` |
| UI font | Inter (variable) |
| Timecode font | Geist Mono |

Rules: crimson for primary actions and active states; purple only for AI/secondary affordances; no gradient washes; restrained motion honoring `prefers-reduced-motion`; visible focus rings; text/background pairs checked against WCAG AA (the secondary text `#A1A1AA` on `#191B21` passes AA for normal text; this is asserted in a test). Pages whose backing milestone has not shipped render an explicit **"Not available yet — planned for M#"** state, never sample data.

Fonts are bundled locally (no CDN) so the app works offline.

---

## 12. Milestones

| # | Milestone | Outcome |
|---|---|---|
| **M0** | Local foundation | Repo, FastAPI sidecar, SQLite + migrations, token auth, persistent worker with leases/checkpoints/retries/recovery (tested), hardware & disk probes, Tauri shell + sidecar supervisor, Vite/React/Tailwind scaffold, CI-style scripts |
| **M1** | Crimson Studio UI | Design tokens, primitives, app shell, honest pages for all designed screens, live backend status, hardware/disk panel |
| M2 | Projects & library | Content profiles, project CRUD, library UI, settings persistence |
| M3 | Ingest | File picker, rights confirmation, probe, proxy, audio extract/chunk, real processing screen, preflight disk checks |
| M4 | Transcription | faster-whisper (CPU/CUDA), per-chunk checkpoints, transcript viewer, measured ETAs |
| M5 | Discovery | Audio analysis, frame sampling, candidates, merge/dedup, ranking, explanations, optional Ollama |
| M6 | Clip review | Discovery screen, accept/reject, timestamp editing |
| M7 | Editor & render | Trim, crop positioning, 4 aspect ratios, render queue, local exports |
| M8 | Subtitles | Editable captions, multiple templates, burned-in rendering |
| M9 | Polish & packaging | Windows installer, PyInstaller sidecar, model download UX, cleanup tools |
| Later | Brand kits, cross-platform builds, mobile companion, cloud publishing/scheduling/analytics, subscriptions |

---

## 13. M0 acceptance tests

Automated unless marked **(manual, Windows)**.

**Backend**
- M0-B1: Fresh data dir → app creates `app.db`, applies migrations, sets WAL + foreign keys; running migrations twice is a no-op.
- M0-B2: `GET /health` is reachable **without** a token and returns version + db status; every other route returns 401 without/with a wrong token and 200 with the right one.
- M0-B3: Job enqueue → worker claims → stages run in order → job `succeeded`; progress values written are those reported by the stage (test stage reports known units).
- M0-B4: **Crash recovery:** a worker killed mid-stage (process terminated) leaves a `running` job; after restart and lease expiry the job is requeued and **resumes from its checkpoint** (earlier units are not redone; verified via a counter file).
- M0-B5: **Retry:** a stage failing transiently N-1 times then succeeding ends `succeeded` with the correct attempt count; a deterministic failure fails immediately with no retry; exceeding `max_attempts` ends `failed` with `last_error` stored.
- M0-B6: Cancel: a running job is stopped, state is `cancelled`, partial `*.part` files are removed.
- M0-B7: Two workers cannot claim the same job (atomic claim test).
- M0-B8: Disk preflight: with a requirement larger than free space, the check fails with a clear message and the job is not started; with enough space it passes.
- M0-B9: Hardware probe returns CPU count, RAM, detected encoders list, and GPU info or an explicit "none detected"; it never raises when `nvidia-smi`/FFmpeg are missing.
- M0-B10: Millisecond time helpers round-trip exactly (no float drift) over 8 h ranges.

**Desktop shell / frontend scaffold**
- M0-F1: `npm run typecheck`, `npm run lint`, `npm run build` pass.
- M0-F2: Typed API client attaches the bearer token and surfaces backend errors as typed errors.
- M0-T1 **(manual, Windows)**: `npm run tauri dev` launches the window, the sidecar starts on a random port, UI shows backend "connected"; closing the window leaves no orphan Python/FFmpeg process.
- M0-T2 **(manual, Windows)**: Force-killing the Python process makes the supervisor restart it and the UI reflects reconnecting → connected.

## 14. M1 acceptance tests

- M1-1: Tokens match the specified palette exactly (test reads `tokens.css` and compares hex values).
- M1-2: Contrast test: primary text and secondary text on background/card/elevated meet WCAG AA (≥ 4.5:1); the primary accent on its button text pair is checked and the result recorded.
- M1-3: Every primitive (Button, IconButton, Input, Select, Dialog, Tabs, Toast, Progress, Badge, Tooltip, Card, EmptyState, StatusDot, Timecode) renders, is keyboard operable, and has accessible names (component tests).
- M1-4: App shell renders sidebar with all designed destinations; route navigation works; active item has `aria-current`.
- M1-5: Every not-yet-built page shows an explicit "Not available yet — planned for M#" state, and **no page displays fabricated data** (test asserts no hard-coded numeric stats in feature pages).
- M1-6: Dashboard shows real backend status, real hardware/disk info from the API, and a truthful empty library.
- M1-7: Backend-offline state shows a clear error with retry, not a spinner forever.
- M1-8: Focus rings visible; `prefers-reduced-motion` disables non-essential transitions (CSS test).
- M1-9: Layout works at 1024×640 minimum window and scales to 1920×1080 (visual check via screenshot).
- M1-10 **(manual, Windows)**: Inter and Geist Mono load from bundled files with the network disabled.

## 15. Known verification limits in this sandbox
The development sandbox is Linux with 2 cores, no GPU, and no Windows. Python and frontend tests run here. The Tauri shell can be written and statically reviewed, but a **Windows build and run is not verifiable here**; those items are marked manual and must be run on your PC. GPU paths are likewise unverified until run on real hardware.
