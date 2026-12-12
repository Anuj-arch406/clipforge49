# CLIPFORGE AI — Milestones & Acceptance Tests

## M0 — Local foundation

**Outcome:** Repo, FastAPI sidecar, SQLite + migrations, token auth, persistent worker with leases/checkpoints/retries/recovery (tested), hardware & disk probes, Tauri shell + sidecar supervisor, Vite/React/Tailwind scaffold, CI-style scripts.

### Acceptance tests (from Architecture §13)

**Backend**
- **M0-B1**: Fresh data dir → app creates `app.db`, applies migrations, sets WAL + foreign keys; running migrations twice is a no-op.
- **M0-B2**: `GET /health` is reachable **without** a token and returns version + db status; every other route returns 401 without/with a wrong token and 200 with the right one.
- **M0-B3**: Job enqueue → worker claims → stages run in order → job `succeeded`; progress values written are those reported by the stage (test stage reports known units).
- **M0-B4**: **Crash recovery:** a worker killed mid-stage (process terminated) leaves a `running` job; after restart and lease expiry the job is requeued and **resumes from its checkpoint** (earlier units are not redone; verified via a counter file).
- **M0-B5**: **Retry:** a stage failing transiently N-1 times then succeeding ends `succeeded` with the correct attempt count; a deterministic failure fails immediately with no retry; exceeding `max_attempts` ends `failed` with `last_error` stored.
- **M0-B6**: Cancel: a running job is stopped, state is `cancelled`, partial `*.part` files are removed.
- **M0-B7**: Two workers cannot claim the same job (atomic claim test).
- **M0-B8**: Disk preflight: with a requirement larger than free space, the check fails with a clear message and the job is not started; with enough space it passes.
- **M0-B9**: Hardware probe returns CPU count, RAM, detected encoders list, and GPU info or an explicit "none detected"; it never raises when `nvidia-smi`/FFmpeg are missing.
- **M0-B10**: Millisecond time helpers round-trip exactly (no float drift) over 8 h ranges.

**Desktop shell / frontend scaffold**
- **M0-F1**: `npm run typecheck`, `npm run lint`, `npm run build` pass.
- **M0-F2**: Typed API client attaches the bearer token and surfaces backend errors as typed errors.
- **M0-T1** *(manual, Windows)*: `npm run tauri dev` launches the window, the sidecar starts on a random port, UI shows backend "connected"; closing the window leaves no orphan Python/FFmpeg process.
- **M0-T2** *(manual, Windows)*: Force-killing the Python process makes the supervisor restart it and the UI reflects reconnecting → connected.

### Current status
- Backend acceptance tests (M0-B1–B10): **20/20 passed**.
- Frontend scaffold: present. Tauri shell: PARTIAL (Windows manual).

---

## M1 — Crimson Studio UI

**Outcome:** Design tokens, primitives, app shell, honest pages for all designed screens, live backend status, hardware/disk panel.

### Acceptance tests (from Architecture §14)

- **M1-1**: Tokens match the specified palette exactly (test reads `tokens.css` and compares hex values).
- **M1-2**: Contrast test: primary text and secondary text on background/card/elevated meet WCAG AA (≥ 4.5:1); the primary accent on its button text pair is checked and the result recorded.
- **M1-3**: Every primitive (Button, IconButton, Input, Select, Dialog, Tabs, Toast, Progress, Badge, Tooltip, Card, EmptyState, StatusDot, Timecode) renders, is keyboard operable, and has accessible names (component tests).
- **M1-4**: App shell renders sidebar with all designed destinations; route navigation works; active item has `aria-current`.
- **M1-5**: Every not-yet-built page shows an explicit "Not available yet — planned for M#" state, and **no page displays fabricated data**.
- **M1-6**: Dashboard shows real backend status, real hardware/disk info from the API, and a truthful empty library.
- **M1-7**: Backend-offline state shows a clear error with retry, not a spinner forever.
- **M1-8**: Focus rings visible; `prefers-reduced-motion` disables non-essential transitions (CSS test).
- **M1-9**: Layout works at 1024×640 minimum window and scales to 1920×1080 (visual check via screenshot).
- **M1-10** *(manual, Windows)*: Inter and Geist Mono load from bundled files with the network disabled.

### Current status
- Tokens, contrast fix (primary-solid #DA3946 @ 4.511:1), primitives, shell, honest pages, live dashboard: **implemented**.
- Inter + Geist Mono bundled locally under `public/fonts`.
- Structural M1 checks: **50 passed, 0 failed**.
- Component RTL tests written (`m1_components.test.tsx`) but **not executed** in sandbox (npm install unreliable).
- typecheck / production build / visual layout / offline font render: **must be verified locally / on Windows**.
- M1 is **not claimed complete** until those run successfully.

---

## Later milestones

See Architecture §12. Not started.
