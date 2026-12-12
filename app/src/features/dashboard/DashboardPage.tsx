import { useEffect, useState } from "react";
import { api, ApiError, type HealthResponse, type HardwareReport, type DiskReport, type Project } from "@/lib/api";
import { Card, CardTitle, StatusDot, Button, EmptyState } from "@/components/ui";

type LoadState<T> =
  | { status: "loading" }
  | { status: "ok"; data: T }
  | { status: "error"; message: string };

function formatBytes(n: number): string {
  if (n >= 1e12) return `${(n / 1e12).toFixed(1)} TB`;
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)} MB`;
  return `${n} B`;
}

export function DashboardPage() {
  const [health, setHealth] = useState<LoadState<HealthResponse>>({ status: "loading" });
  const [hardware, setHardware] = useState<LoadState<HardwareReport>>({ status: "loading" });
  const [disk, setDisk] = useState<LoadState<DiskReport>>({ status: "loading" });
  const [projects, setProjects] = useState<LoadState<Project[]>>({ status: "loading" });

  const load = () => {
    setHealth({ status: "loading" });
    setHardware({ status: "loading" });
    setDisk({ status: "loading" });
    setProjects({ status: "loading" });

    api
      .health()
      .then((data) => setHealth({ status: "ok", data }))
      .catch((err) =>
        setHealth({
          status: "error",
          message: err instanceof ApiError ? err.message : "Failed to reach backend",
        }),
      );

    api
      .hardware()
      .then((data) => setHardware({ status: "ok", data }))
      .catch((err) =>
        setHardware({
          status: "error",
          message: err instanceof ApiError ? err.message : "Hardware probe failed",
        }),
      );

    api
      .disk()
      .then((data) => setDisk({ status: "ok", data }))
      .catch((err) =>
        setDisk({
          status: "error",
          message: err instanceof ApiError ? err.message : "Disk probe failed",
        }),
      );

    api
      .listProjects("active")
      .then((data) => setProjects({ status: "ok", data }))
      .catch((err) =>
        setProjects({
          status: "error",
          message: err instanceof ApiError ? err.message : "Projects failed",
        }),
      );
  };

  useEffect(() => {
    load();
  }, []);

  const offline = health.status === "error";

  return (
    <div className="space-y-5 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <p className="text-sm text-text-secondary mt-1">
          Live status from the local sidecar. No fabricated metrics.
        </p>
      </div>

      {offline && (
        <Card className="border-primary/40">
          <p className="font-medium text-primary">Backend offline</p>
          <p className="text-sm text-text-secondary mt-1">
            {health.status === "error" ? health.message : "Cannot reach the local API."}
          </p>
          <Button className="mt-3" size="sm" onClick={load}>
            Retry
          </Button>
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <CardTitle>Backend</CardTitle>
          {health.status === "loading" && (
            <p className="text-sm text-text-secondary">Loading…</p>
          )}
          {health.status === "error" && (
            <StatusDot status="offline" label="Unreachable" />
          )}
          {health.status === "ok" && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-text-secondary">Status</dt>
              <dd className="flex items-center gap-2">
                <StatusDot
                  status={health.data.status === "ok" ? "online" : "warning"}
                />
                {health.data.status}
              </dd>
              <dt className="text-text-secondary">Version</dt>
              <dd>{health.data.version}</dd>
              <dt className="text-text-secondary">Database</dt>
              <dd>{health.data.db}</dd>
            </dl>
          )}
        </Card>

        <Card>
          <CardTitle>Disk</CardTitle>
          {disk.status === "loading" && (
            <p className="text-sm text-text-secondary">Loading…</p>
          )}
          {disk.status === "error" && (
            <p className="text-sm text-primary">{disk.message}</p>
          )}
          {disk.status === "ok" && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-text-secondary">Path</dt>
              <dd className="truncate" title={disk.data.path}>
                {disk.data.path}
              </dd>
              <dt className="text-text-secondary">Free</dt>
              <dd>
                {formatBytes(disk.data.free_bytes)} ({disk.data.free_pct}%)
              </dd>
              <dt className="text-text-secondary">Total</dt>
              <dd>{formatBytes(disk.data.total_bytes)}</dd>
            </dl>
          )}
        </Card>
      </div>

      <Card>
        <CardTitle>Hardware</CardTitle>
        {hardware.status === "loading" && (
          <p className="text-sm text-text-secondary">Loading…</p>
        )}
        {hardware.status === "error" && (
          <p className="text-sm text-primary">{hardware.message}</p>
        )}
        {hardware.status === "ok" && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
            <dt className="text-text-secondary">CPU</dt>
            <dd>
              {hardware.data.cpu_count} cores
              {hardware.data.cpu_name ? ` · ${hardware.data.cpu_name}` : ""}
            </dd>
            <dt className="text-text-secondary">RAM</dt>
            <dd>
              {hardware.data.ram_available_mb} / {hardware.data.ram_total_mb} MB available
            </dd>
            <dt className="text-text-secondary">GPU</dt>
            <dd>
              {hardware.data.gpus.length === 0
                ? "none detected"
                : hardware.data.gpus
                    .map((g) => g.name ?? g.vendor ?? "unknown")
                    .join(", ")}
            </dd>
            <dt className="text-text-secondary">Encoders</dt>
            <dd>
              {hardware.data.encoders
                .filter((e) => e.available)
                .map((e) => e.name)
                .join(", ") || "none reported"}
            </dd>
            <dt className="text-text-secondary">Platform</dt>
            <dd className="truncate" title={hardware.data.platform}>
              {hardware.data.platform}
            </dd>
          </dl>
        )}
      </Card>

      <Card>
        <CardTitle>Library</CardTitle>
        {projects.status === "loading" && (
          <p className="text-sm text-text-secondary">Loading…</p>
        )}
        {projects.status === "error" && (
          <p className="text-sm text-primary">{projects.message}</p>
        )}
        {projects.status === "ok" && projects.data.length === 0 && (
          <EmptyState
            title="No projects yet"
            description="Create a project from the Projects page. Nothing is fabricated here."
          />
        )}
        {projects.status === "ok" && projects.data.length > 0 && (
          <p className="text-sm text-text">
            {projects.data.length} active project{projects.data.length === 1 ? "" : "s"}
          </p>
        )}
      </Card>
    </div>
  );
}
