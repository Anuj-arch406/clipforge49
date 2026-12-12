import { cn } from "@/lib/cn";

type Status = "online" | "offline" | "connecting" | "warning";

const colors: Record<Status, string> = {
  online: "bg-emerald-400",
  offline: "bg-primary",
  connecting: "bg-text-secondary animate-pulse",
  warning: "bg-amber-400",
};

export interface StatusDotProps {
  status: Status;
  label?: string;
  className?: string;
}

export function StatusDot({ status, label, className }: StatusDotProps) {
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm", className)}>
      <span
        className={cn("h-2 w-2 rounded-full shrink-0", colors[status])}
        aria-hidden
      />
      {label && <span className="text-text-secondary">{label}</span>}
    </span>
  );
}
