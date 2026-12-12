import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Job, type Project } from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Progress,
} from "@/components/ui";

type LoadState =
  | { status: "loading" }
  | { status: "ok"; jobs: Job[]; projects: Project[]; stages: Record<string, { stage: string; progress: number; phase?: string }> }
  | { status: "error"; message: string };

export function ProcessingPage() {
  const [state, setState] = useState<LoadState>({ status: "loading" });

  const load = useCallback(() => {
    Promise.all([api.listJobs(), api.listProjects("active")])
      .then(async ([jobs, projects]) => {
        const stages: Record<string, { stage: string; progress: number; phase?: string }> = {};
        await Promise.all(
          jobs
            .filter((j) => j.status === "running")
            .map(async (j) => {
              try {
                const st = await api.getJobStages(j.id);
                const cur = st.find((x) => x.status === "running") ?? st[st.length - 1];
                if (cur) {
                  let phase: string | undefined;
                  try {
                    phase = JSON.parse(cur.checkpoint_json || "{}").phase;
                  } catch {
                    /* ignore */
                  }
                  stages[j.id] = { stage: cur.stage, progress: cur.progress, phase };
                }
              } catch {
                /* ignore */
              }
            }),
        );
        setState({ status: "ok", jobs, projects, stages });
      })
      .catch((err) =>
        setState({
          status: "error",
          message: err instanceof ApiError ? err.message : "Failed to load",
        }),
      );
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);

  async function act(fn: () => Promise<unknown>) {
    try {
      await fn();
    } catch {
      /* the list refresh below shows the real state */
    }
    load();
  }

  const isActive = (st: string) => st === "queued" || st === "running";

  function projectTitle(id: string | null, projects: Project[]): string {
    if (!id) return "—";
    return projects.find((p) => p.id === id)?.title ?? id.slice(0, 8);
  }

  function toneFor(status: string): "neutral" | "primary" | "success" | "warning" {
    if (status === "succeeded") return "success";
    if (status === "failed" || status === "cancelled") return "primary";
    if (status === "running") return "warning";
    return "neutral";
  }

  return (
    <div className="space-y-5 max-w-4xl">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Processing</h1>
          <p className="text-sm text-text-secondary mt-1">
            Live job queue from the local worker. Progress is real, not estimated.
          </p>
        </div>
        <div className="flex gap-2">
          {state.status === "ok" &&
            state.jobs.some((j) => !isActive(j.status)) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  act(() =>
                    Promise.all(
                      state.jobs
                        .filter((j) => !isActive(j.status))
                        .map((j) => api.deleteJob(j.id)),
                    ),
                  )
                }
              >
                Clear finished
              </Button>
            )}
          <Button variant="ghost" size="sm" onClick={load}>
            Refresh
          </Button>
        </div>
      </div>

      {state.status === "error" && (
        <Card className="border-primary/40">
          <p className="font-medium text-primary">Backend unreachable</p>
          <p className="text-sm text-text-secondary mt-1">{state.message}</p>
          <Button className="mt-3" size="sm" onClick={load}>
            Retry
          </Button>
        </Card>
      )}

      {state.status === "loading" && (
        <p className="text-sm text-text-secondary">Loading jobs…</p>
      )}

      {state.status === "ok" && state.jobs.length === 0 && (
        <EmptyState
          title="No jobs yet"
          description="Start ingest from a project source (API or later UI). Nothing is fabricated here."
        />
      )}

      {state.status === "ok" && state.jobs.length > 0 && (
        <ul className="space-y-2">
          {state.jobs.map((job) => (
            <li key={job.id}>
              <Card>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="font-medium">
                    {job.kind}{" "}
                    <span className="text-text-secondary font-normal text-sm">
                      · {projectTitle(job.project_id, state.projects)}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge tone={toneFor(job.status)}>{job.status}</Badge>
                    {isActive(job.status) ? (
                      <Button
                        size="sm"
                        variant="danger"
                        onClick={() => act(() => api.cancelJob(job.id))}
                      >
                        Cancel
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => act(() => api.deleteJob(job.id))}
                      >
                        Remove
                      </Button>
                    )}
                  </div>
                </div>
                <div className="text-xs text-text-secondary space-y-1">
                  <div>Job {job.id.slice(0, 8)}… · attempt {job.attempts}/{job.max_attempts}</div>
                  {job.last_error && (
                    <div className="text-primary">{job.last_error}</div>
                  )}
                  {job.status === "running" && (
                    <Progress
                      value={Math.round((state.stages[job.id]?.progress ?? 0) * 100)}
                      label={`${state.stages[job.id]?.phase ?? state.stages[job.id]?.stage ?? "working"} · ${Math.round((state.stages[job.id]?.progress ?? 0) * 100)}%`}
                    />
                  )}
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
