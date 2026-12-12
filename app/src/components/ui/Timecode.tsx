import { cn } from "@/lib/cn";

export interface TimecodeProps {
  ms: number;
  className?: string;
}

/** Display integer milliseconds as a monospace timecode. */
export function Timecode({ ms, className }: TimecodeProps) {
  const totalSec = Math.floor(Math.max(0, ms) / 1000);
  const millis = Math.max(0, ms) % 1000;
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const text =
    h > 0
      ? `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(millis).padStart(3, "0")}`
      : `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(millis).padStart(3, "0")}`;

  return (
    <time className={cn("font-mono text-sm tabular-nums text-text", className)} dateTime={`PT${totalSec}S`}>
      {text}
    </time>
  );
}
