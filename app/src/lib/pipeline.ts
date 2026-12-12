import { api } from "@/lib/api";

export type PipelineStep = "ingest" | "transcribe" | "discover" | "done";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Poll a job until it finishes. Throws if it fails or is cancelled. */
async function waitForJob(jobId: string, label: string): Promise<void> {
  for (;;) {
    const job = await api.getJob(jobId);
    if (job.status === "succeeded") return;
    if (job.status === "failed" || job.status === "cancelled") {
      throw new Error(`${label} ${job.status}${job.last_error ? `: ${job.last_error}` : ""}`);
    }
    await sleep(1500);
  }
}

/** Run ingest -> transcribe -> clip discovery for one source video. */
export async function runPipeline(
  sourceId: string,
  onStep: (step: PipelineStep) => void,
): Promise<void> {
  onStep("ingest");
  const ingest = await api.startIngest(sourceId, { run_proxy: false });
  await waitForJob(ingest.job_id, "Preparing video");

  onStep("transcribe");
  const tr = await api.startTranscribe(sourceId, { model: "base" });
  await waitForJob(tr.job_id, "Transcription");

  onStep("discover");
  const dis = await api.startDiscover(sourceId, {});
  await waitForJob(dis.job_id, "Finding clips");

  onStep("done");
}

/** Find clips for a source that already has a transcript (fast YouTube mode). */
export async function runDiscoverOnly(
  sourceId: string,
  onStep: (step: PipelineStep) => void,
): Promise<void> {
  onStep("discover");
  const dis = await api.startDiscover(sourceId, {});
  await waitForJob(dis.job_id, "Finding clips");
  onStep("done");
}

/** Open the native file picker (desktop app only). Returns null if cancelled. */
export async function pickVideoFile(): Promise<string | null> {
  if (!("__TAURI_INTERNALS__" in window)) return null;
  const { open } = await import("@tauri-apps/plugin-dialog");
  const picked = await open({
    multiple: false,
    directory: false,
    filters: [
      { name: "Video", extensions: ["mp4", "mov", "mkv", "webm", "avi", "m4v", "ts", "mts"] },
    ],
  });
  return typeof picked === "string" ? picked : null;
}

export function canPickFile(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}
