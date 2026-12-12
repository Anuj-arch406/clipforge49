import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type CaptionStyle,
  type Project,
  type SourceVideo,
  type SubtitleTrack,
  type SubtitleTrackDetail,
} from "@/lib/api";
import {
  Button,
  Card,
  CardTitle,
  EmptyState,
  Input,
  Select,
} from "@/components/ui";

type LoadState =
  | { status: "loading" }
  | { status: "ok" }
  | { status: "error"; message: string };

function msLabel(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(s / 60);
  const sec = s % 60;
  const milli = Math.abs(ms) % 1000;
  return `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}.${String(milli).padStart(3, "0")}`;
}

export function CaptionsPage() {
  const [boot, setBoot] = useState<LoadState>({ status: "loading" });
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [sources, setSources] = useState<SourceVideo[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [tracks, setTracks] = useState<SubtitleTrack[]>([]);
  const [track, setTrack] = useState<SubtitleTrackDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [editId, setEditId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editStart, setEditStart] = useState(0);
  const [editEnd, setEditEnd] = useState(0);
  const [style, setStyle] = useState<CaptionStyle>({});
  const [currentMs, setCurrentMs] = useState(0);

  const loadProjects = useCallback(async () => {
    setBoot({ status: "loading" });
    try {
      const ps = await api.listProjects("active");
      setProjects(ps);
      const pid = projectId || ps[0]?.id || "";
      if (pid && !projectId) setProjectId(pid);
      setBoot({ status: "ok" });
    } catch (e) {
      setBoot({
        status: "error",
        message: e instanceof ApiError ? e.message : "Failed to load",
      });
    }
  }, [projectId]);

  useEffect(() => {
    loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (!projectId) {
      setSources([]);
      setSourceId("");
      return;
    }
    api
      .listSources(projectId)
      .then((list) => {
        setSources(list);
        if (!list.find((s) => s.id === sourceId)) {
          setSourceId(list[0]?.id || "");
        }
      })
      .catch(() => setSources([]));
  }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadTracks = useCallback(async () => {
    if (!sourceId) {
      setTracks([]);
      setTrack(null);
      return;
    }
    try {
      const list = await api.listSubtitleTracks(sourceId);
      setTracks(list);
      if (list.length && (!track || track.source_video_id !== sourceId)) {
        const detail = await api.getSubtitleTrack(list[0].id);
        setTrack(detail);
        setStyle(detail.style || {});
      } else if (!list.length) {
        setTrack(null);
      }
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Failed to load tracks");
    }
  }, [sourceId, track]);

  useEffect(() => {
    loadTracks();
  }, [sourceId]); // eslint-disable-line react-hooks/exhaustive-deps

  const selectTrack = async (id: string) => {
    try {
      const detail = await api.getSubtitleTrack(id);
      setTrack(detail);
      setStyle(detail.style || {});
      setEditId(null);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Load track failed");
    }
  };

  const generate = async () => {
    if (!sourceId) return;
    setBusy(true);
    setMsg(null);
    try {
      const detail = await api.generateSubtitles(sourceId, {
        format: "srt",
        title: "Auto-generated",
      });
      setTrack(detail);
      setStyle(detail.style || {});
      await loadTracks();
      setMsg(`Generated ${detail.caption_count} captions`);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Generate failed");
    } finally {
      setBusy(false);
    }
  };

  const saveCaption = async () => {
    if (!editId) return;
    setBusy(true);
    try {
      await api.updateCaption(editId, {
        text: editText,
        start_ms: editStart,
        end_ms: editEnd,
      });
      if (track) {
        const detail = await api.getSubtitleTrack(track.id);
        setTrack(detail);
      }
      setEditId(null);
      setMsg("Caption saved");
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Save failed");
    } finally {
      setBusy(false);
    }
  };

  const addCaption = async () => {
    if (!track) return;
    setBusy(true);
    try {
      const start = currentMs;
      const end = start + 2000;
      await api.addCaption(track.id, {
        start_ms: start,
        end_ms: end,
        text: "New caption",
      });
      const detail = await api.getSubtitleTrack(track.id);
      setTrack(detail);
      setMsg("Caption added");
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Add failed");
    } finally {
      setBusy(false);
    }
  };

  const removeCaption = async (id: string) => {
    setBusy(true);
    try {
      await api.deleteCaption(id);
      if (track) {
        const detail = await api.getSubtitleTrack(track.id);
        setTrack(detail);
      }
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  };

  const saveStyle = async () => {
    if (!track) return;
    setBusy(true);
    try {
      const updated = await api.updateSubtitleStyle(track.id, style);
      setStyle(updated.style || style);
      setMsg("Style saved");
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Style save failed");
    } finally {
      setBusy(false);
    }
  };

  const exportFile = async (format: "srt" | "vtt") => {
    if (!track) return;
    try {
      const text = await api.exportSubtitleFile(track.id, format);
      const blob = new Blob([text], {
        type: format === "vtt" ? "text/vtt" : "application/x-subrip",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${track.id}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      setMsg(`Exported ${format.toUpperCase()}`);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Export failed");
    }
  };

  const source = sources.find((s) => s.id === sourceId);

  const activeCaption = useMemo(() => {
    if (!track) return null;
    return (
      track.captions.find(
        (c) => c.start_ms <= currentMs && currentMs < c.end_ms,
      ) || null
    );
  }, [track, currentMs]);

  if (boot.status === "loading") {
    return (
      <div className="p-6 text-sm text-[var(--color-text-secondary)]">
        Loading captions…
      </div>
    );
  }
  if (boot.status === "error") {
    return (
      <div className="p-6 space-y-3">
        <p className="text-sm text-[var(--color-primary)]">{boot.message}</p>
        <Button onClick={loadProjects}>Retry</Button>
      </div>
    );
  }

  return (
    <div className="p-6 space-y-5 max-w-6xl">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-[var(--color-text)]">
            Captions
          </h1>
          <p className="text-sm text-[var(--color-text-secondary)] mt-1">
            Generate, edit, style, and export subtitles from transcripts.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Select
            aria-label="Project"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            options={projects.map((p) => ({ value: p.id, label: p.title }))}
          />
          <Select
            aria-label="Source"
            value={sourceId}
            onChange={(e) => setSourceId(e.target.value)}
            options={
              sources.length
                ? sources.map((s) => ({
                    value: s.id,
                    label: s.path.split(/[\\/]/).pop() || s.id.slice(0, 8),
                  }))
                : [{ value: "", label: "No sources" }]
            }
          />
          <Button onClick={generate} disabled={!sourceId || busy}>
            {busy ? "Working…" : "Generate from transcript"}
          </Button>
        </div>
      </div>

      {msg && (
        <p className="text-sm text-[var(--color-text-secondary)]" role="status">
          {msg}
        </p>
      )}

      {!sourceId && (
        <EmptyState
          title="Select a source"
          description="Choose a project and source video that has a completed transcript."
        />
      )}

      {sourceId && tracks.length === 0 && !track && (
        <EmptyState
          title="No subtitle tracks"
          description="Generate captions from a completed transcript, or import later."
        />
      )}

      {sourceId && (
        <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
          <Card className="p-4 space-y-3">
            <CardTitle>Preview</CardTitle>
            <div className="relative aspect-video bg-[var(--color-elevated)] rounded-[var(--radius-md)] overflow-hidden flex items-center justify-center">
              {source ? (
                <div className="text-center p-4 space-y-2">
                  <p className="text-xs text-[var(--color-text-secondary)] font-mono break-all">
                    {source.path}
                  </p>
                  <p className="text-sm text-[var(--color-text-secondary)]">
                    Duration{" "}
                    {source.duration_ms != null
                      ? msLabel(source.duration_ms)
                      : "—"}
                    {source.width && source.height
                      ? ` · ${source.width}×${source.height}`
                      : ""}
                  </p>
                  <p className="text-xs text-[var(--color-text-secondary)]">
                    Browser cannot play local filesystem paths. Use export burn-in
                    to verify on-video placement.
                  </p>
                  {activeCaption && (
                    <div
                      className="mt-4 mx-auto max-w-[90%] px-3 py-2 rounded text-sm"
                      style={{
                        color: style.text_color || "#fff",
                        backgroundColor: style.background_color
                          ? style.background_color +
                            Math.round(
                              (style.background_opacity ?? 0.6) * 255,
                            )
                              .toString(16)
                              .padStart(2, "0")
                          : "rgba(0,0,0,0.6)",
                        fontWeight: style.bold ? 700 : 400,
                        fontSize: (style.font_size || 24) * 0.5,
                      }}
                    >
                      {activeCaption.text}
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-sm text-[var(--color-text-secondary)]">
                  No source selected
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs text-[var(--color-text-secondary)]">
                Scrub (ms)
              </label>
              <input
                type="range"
                min={0}
                max={source?.duration_ms || 10000}
                value={currentMs}
                onChange={(e) => setCurrentMs(Number(e.target.value))}
                className="flex-1"
              />
              <span className="text-xs font-mono text-[var(--color-text-secondary)]">
                {msLabel(currentMs)}
              </span>
            </div>
            {tracks.length > 0 && (
              <Select
                aria-label="Track"
                value={track?.id || ""}
                onChange={(e) => selectTrack(e.target.value)}
                options={tracks.map((t) => ({
                  value: t.id,
                  label: `${t.title || t.id.slice(0, 8)} (${t.caption_count})`,
                }))}
              />
            )}
          </Card>

          <Card className="p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>Captions</CardTitle>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={addCaption}
                  disabled={!track || busy}
                >
                  Add
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => exportFile("srt")}
                  disabled={!track}
                >
                  SRT
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => exportFile("vtt")}
                  disabled={!track}
                >
                  VTT
                </Button>
              </div>
            </div>
            {!track ? (
              <p className="text-sm text-[var(--color-text-secondary)]">
                No track selected.
              </p>
            ) : track.captions.length === 0 ? (
              <EmptyState
                title="Empty track"
                description="Add captions or regenerate from transcript."
              />
            ) : (
              <ul className="space-y-2 max-h-[420px] overflow-y-auto">
                {track.captions.map((c) => (
                  <li
                    key={c.id}
                    className={`rounded-[var(--radius-md)] border border-[var(--color-elevated)] p-3 ${
                      activeCaption?.id === c.id
                        ? "ring-1 ring-[var(--color-primary)]"
                        : ""
                    }`}
                  >
                    {editId === c.id ? (
                      <div className="space-y-2">
                        <Input
                          label="Text"
                          value={editText}
                          onChange={(e) => setEditText(e.target.value)}
                        />
                        <div className="flex gap-2">
                          <Input
                            label="Start ms"
                            type="number"
                            value={String(editStart)}
                            onChange={(e) =>
                              setEditStart(Number(e.target.value) || 0)
                            }
                          />
                          <Input
                            label="End ms"
                            type="number"
                            value={String(editEnd)}
                            onChange={(e) =>
                              setEditEnd(Number(e.target.value) || 0)
                            }
                          />
                        </div>
                        <div className="flex gap-2">
                          <Button size="sm" onClick={saveCaption} disabled={busy}>
                            Save
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => setEditId(null)}
                          >
                            Cancel
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          className="text-left flex-1 min-w-0"
                          onClick={() => setCurrentMs(c.start_ms)}
                        >
                          <p className="text-sm text-[var(--color-text)]">
                            {c.text || (
                              <span className="text-[var(--color-text-secondary)]">
                                (empty)
                              </span>
                            )}
                          </p>
                          <p className="text-xs font-mono text-[var(--color-text-secondary)] mt-1">
                            {msLabel(c.start_ms)} → {msLabel(c.end_ms)}
                          </p>
                        </button>
                        <div className="flex gap-1 shrink-0">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => {
                              setEditId(c.id);
                              setEditText(c.text);
                              setEditStart(c.start_ms);
                              setEditEnd(c.end_ms);
                            }}
                          >
                            Edit
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => removeCaption(c.id)}
                            disabled={busy}
                          >
                            Del
                          </Button>
                        </div>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {track && (
        <Card className="p-4 space-y-3">
          <CardTitle>Style</CardTitle>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Input
              label="Font family"
              value={style.font_family || "Arial"}
              onChange={(e) =>
                setStyle((s) => ({ ...s, font_family: e.target.value }))
              }
            />
            <Input
              label="Font size"
              type="number"
              value={String(style.font_size ?? 24)}
              onChange={(e) =>
                setStyle((s) => ({
                  ...s,
                  font_size: Number(e.target.value) || 24,
                }))
              }
            />
            <Input
              label="Text color"
              value={style.text_color || "#FFFFFF"}
              onChange={(e) =>
                setStyle((s) => ({ ...s, text_color: e.target.value }))
              }
            />
            <Input
              label="Background"
              value={style.background_color || "#000000"}
              onChange={(e) =>
                setStyle((s) => ({ ...s, background_color: e.target.value }))
              }
            />
            <Input
              label="BG opacity (0–1)"
              type="number"
              value={String(style.background_opacity ?? 0.6)}
              onChange={(e) =>
                setStyle((s) => ({
                  ...s,
                  background_opacity: Math.min(
                    1,
                    Math.max(0, Number(e.target.value) || 0),
                  ),
                }))
              }
            />
            <Select
              label="Position"
              value={style.position || "bottom"}
              onChange={(e) =>
                setStyle((s) => ({
                  ...s,
                  position: e.target.value as CaptionStyle["position"],
                }))
              }
              options={[
                { value: "top", label: "Top" },
                { value: "center", label: "Center" },
                { value: "bottom", label: "Bottom" },
              ]}
            />
            <label className="flex items-center gap-2 text-sm text-[var(--color-text-secondary)]">
              <input
                type="checkbox"
                checked={!!style.bold}
                onChange={(e) =>
                  setStyle((s) => ({ ...s, bold: e.target.checked }))
                }
              />
              Bold
            </label>
            <label className="flex items-center gap-2 text-sm text-[var(--color-text-secondary)]">
              <input
                type="checkbox"
                checked={style.outline !== false}
                onChange={(e) =>
                  setStyle((s) => ({ ...s, outline: e.target.checked }))
                }
              />
              Outline
            </label>
            <label className="flex items-center gap-2 text-sm text-[var(--color-text-secondary)]">
              <input
                type="checkbox"
                checked={style.shadow !== false}
                onChange={(e) =>
                  setStyle((s) => ({ ...s, shadow: e.target.checked }))
                }
              />
              Shadow
            </label>
          </div>
          <Button onClick={saveStyle} disabled={busy}>
            Save style
          </Button>
        </Card>
      )}
    </div>
  );
}
