import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type ClipCandidate, type Project } from "@/lib/api";
import { Badge, Button, Card, CardTitle, EmptyState, Select, Timecode } from "@/components/ui";

type LoadState =
  | { status: "loading" }
  | { status: "ok"; clips: ClipCandidate[]; projects: Project[] }
  | { status: "error"; message: string };

export function ClipsPage() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [projectId, setProjectId] = useState("");
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(() => {
    setState({ status: "loading" });
    api.listProjects("active").then(async (projects) => {
      const pid = projectId || projects[0]?.id || "";
      if (pid && !projectId) setProjectId(pid);
      const clips = pid ? await api.listProjectClips(pid, filter || undefined) : [];
      setState({ status: "ok", clips, projects });
    }).catch((err) => setState({ status: "error", message: err instanceof ApiError ? err.message : "Failed" }));
  }, [projectId, filter]);

  useEffect(() => { load(); }, [load]);

  const setStatus = async (clip: ClipCandidate, status: string) => {
    setBusy(clip.id);
    try { await api.updateClip(clip.id, { status }); load(); }
    catch (e) { setMsg(e instanceof ApiError ? e.message : "Update failed"); }
    finally { setBusy(null); }
  };

  const exportClip = async (clip: ClipCandidate) => {
    setBusy(clip.id);
    try {
      const res = await api.startExport({
        source_video_id: clip.source_video_id, candidate_id: clip.id,
        start_ms: clip.start_ms, end_ms: clip.end_ms, aspect_ratio: "9:16",
      });
      setMsg(`Export started (${res.job_id.slice(0, 8)}…)`);
      await api.updateClip(clip.id, { status: "accepted" });
      load();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Export failed"); }
    finally { setBusy(null); }
  };

  if (state.status === "loading") return <div className="p-6 text-sm text-[var(--text-secondary)]">Loading clips…</div>;
  if (state.status === "error") return <div className="p-6 space-y-3"><p className="text-sm text-red-400">{state.message}</p><Button onClick={load}>Retry</Button></div>;

  const { clips, projects } = state;
  return (
    <div className="p-6 space-y-6 max-w-5xl">
      <div className="flex flex-wrap items-end gap-4 justify-between">
        <div>
          <h1 className="text-xl font-semibold text-[var(--text-primary)]">Clips</h1>
          <p className="text-sm text-[var(--text-secondary)] mt-1">Review, accept, reject, favourite, or export candidates.</p>
        </div>
        <div className="flex gap-2">
          <Select value={projectId} onChange={(e) => setProjectId(e.target.value)} aria-label="Project"
            options={projects.map((p) => ({ value: p.id, label: p.title }))} />
          <Select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter"
            options={[{value:"",label:"All"},{value:"proposed",label:"Proposed"},{value:"accepted",label:"Accepted"},{value:"favourite",label:"Favourite"},{value:"rejected",label:"Rejected"}]} />
          <Button variant="secondary" onClick={load}>Refresh</Button>
        </div>
      </div>
      {msg && <p className="text-sm text-[var(--text-secondary)]">{msg}</p>}
      {clips.length === 0 ? (
        <EmptyState title="No clip candidates yet" description="Run ingest → transcribe → discover. Empty means no suitable moments were found." />
      ) : (
        <div className="grid gap-3">
          {clips.map((c) => (
            <Card key={c.id} className="p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <CardTitle className="truncate">{c.title || `Clip ${c.rank ?? ""}`}</CardTitle>
                  <p className="text-xs text-[var(--text-secondary)] mt-1">
                    <Timecode ms={c.start_ms} /> → <Timecode ms={c.end_ms} /> · score {c.score.toFixed(2)}
                    {c.rank != null ? ` · #${c.rank}` : ""}
                  </p>
                  {c.explanation && <p className="text-sm text-[var(--text-secondary)] mt-2">{c.explanation}</p>}
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <Badge>{c.status}</Badge>
                  {c.status !== "accepted" && <Button size="sm" disabled={busy===c.id} onClick={() => setStatus(c,"accepted")}>Accept</Button>}
                  {c.status !== "favourite" && <Button size="sm" variant="secondary" disabled={busy===c.id} onClick={() => setStatus(c,"favourite")}>Favourite</Button>}
                  {c.status !== "rejected" && <Button size="sm" variant="ghost" disabled={busy===c.id} onClick={() => setStatus(c,"rejected")}>Reject</Button>}
                  <Button size="sm" variant="secondary" disabled={busy===c.id} onClick={() => exportClip(c)}>Export 9:16</Button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
