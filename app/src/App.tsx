import { useEffect, useState } from "react";
import { Routes, Route } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { StatusDot, ToastProvider } from "@/components/ui";
import { initBackend } from "@/lib/backend";
import { api, ApiError } from "@/lib/api";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { ProjectsPage } from "@/features/projects/ProjectsPage";
import { ProcessingPage } from "@/features/processing/ProcessingPage";
import { ClipsPage } from "@/features/clips/ClipsPage";
import { EditorPage } from "@/features/editor/EditorPage";
import { CaptionsPage } from "@/features/captions/CaptionsPage";
import { BrandPage } from "@/features/brand/BrandPage";
import { CalendarPage } from "@/features/calendar/CalendarPage";
import { AccountsPage } from "@/features/accounts/AccountsPage";
import { AnalyticsPage } from "@/features/analytics/AnalyticsPage";
import { SettingsPage } from "@/features/settings/SettingsPage";

type Conn = "connecting" | "connected" | "offline";

export default function App() {
  const [conn, setConn] = useState<Conn>("connecting");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        await initBackend();
        await api.health();
        if (!cancelled) setConn("connected");
      } catch (err) {
        console.warn("Backend init failed", err instanceof ApiError ? err.message : err);
        if (!cancelled) setConn("offline");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const statusSlot =
    conn === "connecting" ? (
      <StatusDot status="connecting" label="Connecting" />
    ) : conn === "connected" ? (
      <StatusDot status="online" label="Connected" />
    ) : (
      <StatusDot status="offline" label="Offline" />
    );

  return (
    <ToastProvider>
      <AppShell statusSlot={statusSlot}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/processing" element={<ProcessingPage />} />
          <Route path="/clips" element={<ClipsPage />} />
          <Route path="/editor" element={<EditorPage />} />
          <Route path="/captions" element={<CaptionsPage />} />
          <Route path="/brand" element={<BrandPage />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/accounts" element={<AccountsPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </AppShell>
    </ToastProvider>
  );
}
