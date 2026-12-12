import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@/lib/api";
import { Button, Input } from "@/components/ui";
import {
  canPickFile,
  pickVideoFile,
  runDiscoverOnly,
  runPipeline,
  type PipelineStep,
} from "@/lib/pipeline";

const STEP_LABEL: Record<PipelineStep, string> = {
  ingest: "1/3 Preparing video…",
  transcribe: "2/3 Transcribing speech (first run downloads a model)…",
  discover: "3/3 Finding the best clips…",
  done: "Done! Open the Clips page to review your clips.",
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function ImportPanel({ projectId }: { projectId: string }) {
  const [path, setPath] = useState("");
  const [url, setUrl] = useState("");
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [offerFull, setOfferFull] = useState(false);

  async function browse() {
    const picked = await pickVideoFile();
    if (picked) setPath(picked);
  }

  async function process(sourceId: string) {
    await runPipeline(sourceId, (step) => {
      setMessage(STEP_LABEL[step]);
      if (step === "done") setDone(true);
    });
  }

  async function importFile() {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      setMessage("Adding video…");
      const src = await api.addSource(projectId, { path: path.trim(), rights_confirmed: rights });
      await process(src.id);
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Import failed");
      setMessage(null);
    } finally {
      setBusy(false);
    }
  }

  async function importYoutubeFast() {
    setBusy(true);
    setError(null);
    setDone(false);
    setOfferFull(false);
    try {
      const { id } = await api.startYoutubeFast(projectId, {
        url: url.trim(),
        rights_confirmed: rights,
      });
      let sourceId: string | null = null;
      while (!sourceId) {
        const d = await api.getDownload(id);
        if (d.status === "failed") throw new Error(d.error ?? "Could not read the video");
        if (d.status === "done" && d.source_id) {
          sourceId = d.source_id;
          break;
        }
        setMessage("Reading the video's captions (no download needed)…");
        await sleep(1000);
      }
      await runDiscoverOnly(sourceId, (step) => {
        setMessage(step === "done" ? STEP_LABEL.done : "Finding the best clips…");
        if (step === "done") setDone(true);
      });
    } catch (err) {
      const text = err instanceof Error ? err.message : "Fast mode failed";
      if (text.startsWith("RATE_LIMITED")) {
        setError(text.replace(/^RATE_LIMITED:\s*/, ""));
        setOfferFull(true);
      } else if (text.startsWith("NO_CAPTIONS")) {
        setError("This video has no captions I can read, so fast mode can't be used.");
        setOfferFull(true);
      } else {
        setError(text);
      }
      setMessage(null);
    } finally {
      setBusy(false);
    }
  }

  async function importYoutube() {
    setBusy(true);
    setError(null);
    setDone(false);
    setOfferFull(false);
    try {
      const { id } = await api.startYoutubeDownload(projectId, {
        url: url.trim(),
        rights_confirmed: rights,
      });
      let sourceId: string | null = null;
      while (!sourceId) {
        const d = await api.getDownload(id);
        if (d.status === "failed") throw new Error(d.error ?? "Download failed");
        if (d.status === "done" && d.source_id) {
          sourceId = d.source_id;
          break;
        }
        setMessage(`Downloading from YouTube… ${Math.round(d.progress * 100)}%`);
        await sleep(1500);
      }
      await process(sourceId);
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Download failed");
      setMessage(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 pt-3 border-t border-elevated/50 space-y-3">
      <div className="text-sm font-medium">Add a video</div>

      <div className="flex flex-col sm:flex-row gap-2 items-end">
        <div className="flex-1 w-full">
          <Input
            label="Video file on this PC"
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="C:\Videos\my-video.mp4"
          />
        </div>
        {canPickFile() && (
          <Button variant="secondary" disabled={busy} onClick={browse}>
            Browse…
          </Button>
        )}
        <Button disabled={busy || !path.trim() || !rights} onClick={importFile}>
          Import & process
        </Button>
      </div>

      <div className="flex flex-col sm:flex-row gap-2 items-end">
        <div className="flex-1 w-full">
          <Input
            label="…or a YouTube link"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://www.youtube.com/watch?v=…"
          />
        </div>
        <Button disabled={busy || !url.trim() || !rights} onClick={importYoutubeFast}>
          Fast clip (recommended)
        </Button>
        <Button
          variant="secondary"
          disabled={busy || !url.trim() || !rights}
          onClick={importYoutube}
        >
          Download full video
        </Button>
      </div>
      <p className="text-xs text-text-secondary">
        Fast clip reads the video&apos;s captions and downloads only the parts you export, so
        even very long videos are quick. It needs the video to have captions.
      </p>

      <label className="flex items-start gap-2 text-sm text-text-secondary">
        <input
          type="checkbox"
          className="mt-1"
          checked={rights}
          onChange={(e) => setRights(e.target.checked)}
        />
        <span>I own this video or have permission to use it.</span>
      </label>

      {message && (
        <p className="text-sm text-text" role="status">
          {message}
        </p>
      )}
      {done && (
        <Link className="text-sm text-primary underline" to="/clips">
          Go to Clips
        </Link>
      )}
      {error && (
        <p className="text-sm text-primary" role="alert">
          {error}
        </p>
      )}
      {offerFull && (
        <Button variant="secondary" size="sm" disabled={busy} onClick={importYoutube}>
          Download the full video instead
        </Button>
      )}
    </div>
  );
}
