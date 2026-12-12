/**
 * Typed API client for the CLIPFORGE local sidecar.
 */

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public body?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type HealthResponse = {
  status: string;
  version: string;
  db: string;
};

export type HardwareReport = {
  cpu_count: number;
  cpu_name: string | null;
  ram_total_mb: number;
  ram_available_mb: number;
  platform: string;
  gpus: Array<{
    name: string | null;
    vendor: string | null;
    vram_mb: number | null;
    detected_by: string | null;
  }>;
  encoders: Array<{
    name: string;
    available: boolean;
    verified: boolean;
    notes: string | null;
  }>;
  notes: string[];
};

export type DiskReport = {
  path: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  free_pct: number;
};

export type Job = {
  id: string;
  project_id: string | null;
  kind: string;
  status: string;
  priority: number;
  attempts: number;
  max_attempts: number;
  run_after: string;
  lease_owner: string | null;
  lease_expires_at: string | null;
  last_error: string | null;
  params_json: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
};

export type ContentProfile = {
  id: string;
  name: string;
  builtin: boolean;
  weights_json: string;
  clip_length_min_ms: number;
  clip_length_max_ms: number;
  signals_json: string;
  created_at: string;
  updated_at: string;
};

export type Project = {
  id: string;
  title: string;
  profile_id: string | null;
  status: string;
  settings_json: string;
  created_at: string;
  updated_at: string;
};

export type BackendInfo = {
  baseUrl: string;
  token: string;
};

let backendInfo: BackendInfo | null = null;

export function setBackendInfo(info: BackendInfo): void {
  backendInfo = info;
}

export function getBackendInfo(): BackendInfo | null {
  return backendInfo;
}

function resolveInfo(): BackendInfo {
  if (backendInfo) return backendInfo;
  const baseUrl = import.meta.env.VITE_API_URL as string | undefined;
  const token = import.meta.env.VITE_API_TOKEN as string | undefined;
  if (baseUrl && token) {
    return { baseUrl, token };
  }
  throw new ApiError("Backend not configured", 0);
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  options: { auth?: boolean } = {},
): Promise<T> {
  const auth = options.auth !== false;
  const info = resolveInfo();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (auth) {
    headers.set("Authorization", `Bearer ${info.token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(`${info.baseUrl}${path}`, { ...init, headers });
  } catch (err) {
    throw new ApiError(
      err instanceof Error ? err.message : "Network error",
      0,
    );
  }

  if (!res.ok) {
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      body = await res.text().catch(() => undefined);
    }
    const detail =
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof (body as { detail: unknown }).detail === "string"
        ? (body as { detail: string }).detail
        : res.statusText;
    throw new ApiError(detail || `HTTP ${res.status}`, res.status, body);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}


export type SourceVideo = {
  id: string; project_id: string; path: string; size_bytes: number;
  duration_ms: number | null; width: number | null; height: number | null;
  fps: number | null; video_codec: string | null; proxy_path: string | null;
  rights_confirmed_at: string | null; status: string; last_error: string | null;
  created_at: string; updated_at: string;
};
export type TranscriptDetail = {
  id: string; source_video_id: string; language: string | null; language_prob: number | null;
  model: string; status: string; full_text: string | null; duration_ms: number | null;
  word_count: number; last_error: string | null;
  segments: Array<{ id: string; idx: number; start_ms: number; end_ms: number; text: string }>;
  words: Array<{ idx: number; start_ms: number; end_ms: number; word: string; probability: number | null }>;
  created_at: string; updated_at: string;
};
export type ClipCandidate = {
  id: string; source_video_id: string; project_id: string; start_ms: number; end_ms: number;
  score: number; rank: number | null; title: string | null; explanation: string | null;
  signals_json: string; status: string; profile_id: string | null; created_at: string; updated_at: string;
};
export type ExportJob = {
  id: string; candidate_id: string | null; source_video_id: string; project_id: string;
  output_path: string | null; aspect_ratio: string; start_ms: number; end_ms: number;
  width?: number | null; height?: number | null; status: string; burn_subtitles: boolean;
  last_error: string | null; created_at: string; updated_at: string; finished_at: string | null;
};


export type SocialAccount = {
  id: string; platform: "youtube" | "instagram"; display_name: string;
  external_id: string | null; created_at: string;
};
export type ReadyExport = {
  id: string; project_id: string; project_title: string; aspect_ratio: string;
  start_ms: number; end_ms: number; output_path: string; created_at: string;
};
export type ScheduledPost = {
  id: string; export_id: string; account_id: string; account_name: string | null;
  platform: string; title: string; description: string; privacy: string;
  scheduled_at: string; status: string; native_schedule?: number; result_url: string | null;
  last_error: string | null; created_at: string; updated_at: string;
};

export type CaptionEntry = {
  id: string; track_id: string; idx: number; start_ms: number; end_ms: number;
  text: string; created_at: string; updated_at: string;
};
export type CaptionStyle = {
  font_family?: string; font_size?: number; text_color?: string;
  background_color?: string; background_opacity?: number;
  bold?: boolean; outline?: boolean; shadow?: boolean;
  position?: "top" | "center" | "bottom";
};
export type SubtitleTrack = {
  id: string; source_video_id: string; candidate_id: string | null;
  format: string; path: string | null; style: CaptionStyle;
  language: string | null; status: string; title: string | null;
  caption_count: number; created_at: string; updated_at: string;
};
export type SubtitleTrackDetail = SubtitleTrack & { captions: CaptionEntry[] };

export const api = {
  health: () => request<HealthResponse>("/health", {}, { auth: false }),
  hardware: () => request<HardwareReport>("/system/hardware"),
  disk: (path?: string) =>
    request<DiskReport>(
      path ? `/system/disk?path=${encodeURIComponent(path)}` : "/system/disk",
    ),
  listJobs: (status?: string) =>
    request<Job[]>(
      status ? `/jobs?status_filter=${encodeURIComponent(status)}` : "/jobs",
    ),
  getJob: (id: string) => request<Job>(`/jobs/${id}`),
  getJobStages: (id: string) =>
    request<{ stage: string; status: string; progress: number; checkpoint_json: string }[]>(`/jobs/${id}/stages`),
  cancelJob: (id: string) => request<Job>(`/jobs/${id}/cancel`, { method: "POST" }),
  deleteJob: (id: string) => request<void>(`/jobs/${id}`, { method: "DELETE" }),
  deleteSource: (id: string) => request<void>(`/sources/${id}`, { method: "DELETE" }),

  // M2
  listProfiles: () => request<ContentProfile[]>("/profiles"),
  getProfile: (id: string) => request<ContentProfile>(`/profiles/${id}`),
  listProjects: (status?: string) =>
    request<Project[]>(
      status
        ? `/projects?status_filter=${encodeURIComponent(status)}`
        : "/projects",
    ),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (body: {
    title: string;
    profile_id?: string | null;
    settings?: Record<string, unknown>;
  }) =>
    request<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateProject: (
    id: string,
    body: {
      title?: string;
      profile_id?: string | null;
      status?: string;
      settings?: Record<string, unknown>;
    },
  ) =>
    request<Project>(`/projects/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteProject: (id: string) =>
    request<void>(`/projects/${id}`, { method: "DELETE" }),
  getSettings: () => request<Record<string, unknown>>("/settings"),
  getSetting: (key: string) =>
    request<{ key: string; value: unknown }>(`/settings/${encodeURIComponent(key)}`),
  putSetting: (key: string, value: unknown) =>
    request<{ key: string; value: unknown }>(`/settings/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),

  listSources: (projectId: string) => request<SourceVideo[]>(`/projects/${projectId}/sources`),
  addSource: (projectId: string, body: { path: string; rights_confirmed: boolean }) =>
    request<SourceVideo>(`/projects/${projectId}/sources`, { method: "POST", body: JSON.stringify(body) }),
  startYoutubeDownload: (projectId: string, body: { url: string; rights_confirmed: boolean }) =>
    request<{ id: string }>(`/projects/${projectId}/sources/youtube`, { method: "POST", body: JSON.stringify(body) }),
  startYoutubeFast: (projectId: string, body: { url: string; rights_confirmed: boolean }) =>
    request<{ id: string }>(`/projects/${projectId}/sources/youtube/fast`, { method: "POST", body: JSON.stringify(body) }),
  getDownload: (id: string) =>
    request<{ id: string; status: string; progress: number; source_id: string | null; error: string | null }>(`/downloads/${id}`),
  getSource: (id: string) => request<SourceVideo>(`/sources/${id}`),
  confirmRights: (id: string) => request<SourceVideo>(`/sources/${id}/confirm-rights`, { method: "POST" }),
  startIngest: (id: string, body?: { run_proxy?: boolean; run_audio?: boolean }) =>
    request<{ job_id: string; stages: string[]; duration_ms: number }>(`/sources/${id}/ingest`, { method: "POST", body: JSON.stringify(body ?? {}) }),
  startTranscribe: (sourceId: string, body?: { model?: string; language?: string | null }) =>
    request<{ job_id: string; model: string }>(`/sources/${sourceId}/transcribe`, { method: "POST", body: JSON.stringify(body ?? {}) }),
  getTranscript: (sourceId: string) => request<TranscriptDetail>(`/sources/${sourceId}/transcript`),
  searchTranscript: (sourceId: string, q: string) =>
    request<{ query: string; matches: Array<{ start_ms: number; end_ms: number; text: string }> }>(`/sources/${sourceId}/transcript/search?q=${encodeURIComponent(q)}`),
  startDiscover: (sourceId: string, body?: { max_candidates?: number; profile_id?: string }) =>
    request<{ job_id: string }>(`/sources/${sourceId}/discover`, { method: "POST", body: JSON.stringify(body ?? {}) }),
  listSourceClips: (sourceId: string, status?: string) =>
    request<ClipCandidate[]>(status ? `/sources/${sourceId}/clips?status=${encodeURIComponent(status)}` : `/sources/${sourceId}/clips`),
  listProjectClips: (projectId: string, status?: string) =>
    request<ClipCandidate[]>(status ? `/projects/${projectId}/clips?status=${encodeURIComponent(status)}` : `/projects/${projectId}/clips`),
  updateClip: (clipId: string, body: { status?: string; start_ms?: number; end_ms?: number; title?: string }) =>
    request<ClipCandidate>(`/clips/${clipId}`, { method: "PATCH", body: JSON.stringify(body) }),
  startExport: (body: { source_video_id: string; candidate_id?: string; start_ms: number; end_ms: number; aspect_ratio?: string; burn_subtitles?: boolean; subtitle_track_id?: string }) =>
    request<{ export_id: string; job_id: string }>("/exports", { method: "POST", body: JSON.stringify(body) }),
  getExport: (id: string) => request<ExportJob>(`/exports/${id}`),
  listExports: (projectId: string) => request<ExportJob[]>(`/projects/${projectId}/exports`),

  getYoutubeConfig: () =>
    request<{ configured: boolean; client_id: string | null; redirect_uri: string }>("/social/youtube/config"),
  saveYoutubeConfig: (body: { client_id: string; client_secret: string }) =>
    request<{ configured: boolean }>("/social/youtube/config", { method: "PUT", body: JSON.stringify(body) }),
  connectYoutube: () =>
    request<{ auth_url: string }>("/social/youtube/connect", { method: "POST" }),
  connectInstagram: (body: { ig_user_id: string; access_token: string; host: string }) =>
    request<{ id: string; display_name: string }>("/social/instagram/connect", { method: "POST", body: JSON.stringify(body) }),
  listAccounts: () => request<SocialAccount[]>("/social/accounts"),
  deleteAccount: (id: string) => request<void>(`/social/accounts/${id}`, { method: "DELETE" }),
  listReadyExports: () => request<ReadyExport[]>("/social/exports"),
  createPost: (body: { export_id: string; account_id: string; title: string; description: string; privacy: string; scheduled_at: string; native_schedule?: boolean }) =>
    request<{ id: string; scheduled_at: string }>("/posts", { method: "POST", body: JSON.stringify(body) }),
  listPosts: () => request<ScheduledPost[]>("/posts"),
  cancelPost: (id: string) => request<{ status: string }>(`/posts/${id}/cancel`, { method: "POST" }),
  publishNow: (id: string) => request<{ status: string }>(`/posts/${id}/publish-now`, { method: "POST" }),

  listSubtitleTracks: (sourceId: string) =>
    request<SubtitleTrack[]>(`/sources/${sourceId}/subtitles`),
  generateSubtitles: (sourceId: string, body?: { format?: string; language?: string | null; title?: string; style?: CaptionStyle }) =>
    request<SubtitleTrackDetail>(`/sources/${sourceId}/subtitles/generate`, { method: "POST", body: JSON.stringify(body ?? {}) }),
  getSubtitleTrack: (trackId: string) => request<SubtitleTrackDetail>(`/subtitles/${trackId}`),
  deleteSubtitleTrack: (trackId: string) =>
    request<void>(`/subtitles/${trackId}`, { method: "DELETE" }),
  updateSubtitleStyle: (trackId: string, style: CaptionStyle) =>
    request<SubtitleTrack>(`/subtitles/${trackId}/style`, { method: "PATCH", body: JSON.stringify(style) }),
  listCaptions: (trackId: string) => request<CaptionEntry[]>(`/subtitles/${trackId}/captions`),
  addCaption: (trackId: string, body: { start_ms: number; end_ms: number; text: string }) =>
    request<CaptionEntry>(`/subtitles/${trackId}/captions`, { method: "POST", body: JSON.stringify(body) }),
  updateCaption: (captionId: string, body: { start_ms?: number; end_ms?: number; text?: string }) =>
    request<CaptionEntry>(`/captions/${captionId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteCaption: (captionId: string) =>
    request<void>(`/captions/${captionId}`, { method: "DELETE" }),
  exportSubtitleFile: async (trackId: string, format: "srt" | "vtt" = "srt") => {
    const info = resolveInfo();
    const res = await fetch(`${info.baseUrl}/subtitles/${trackId}/export?format=${format}`, {
      headers: { Authorization: `Bearer ${info.token}`, Accept: "text/plain" },
    });
    if (!res.ok) throw new ApiError(`Export failed: ${res.status}`, res.status);
    return await res.text();
  },
};
