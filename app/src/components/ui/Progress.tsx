import { cn } from "@/lib/cn";

export interface ProgressProps {
  value: number; // 0–100
  label?: string;
  className?: string;
}

export function Progress({ value, label, className }: ProgressProps) {
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <div className={cn("w-full", className)} role="progressbar" aria-valuenow={clamped} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      {label && <div className="mb-1 text-xs text-text-secondary">{label}</div>}
      <div className="h-1.5 w-full rounded-full bg-elevated overflow-hidden">
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-300"
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}
