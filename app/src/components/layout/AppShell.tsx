import { ReactNode } from "react";
import { Sidebar } from "./Sidebar";

export function AppShell({
  children,
  statusSlot,
}: {
  children: ReactNode;
  statusSlot?: ReactNode;
}) {
  return (
    <div className="flex h-full min-h-0 bg-background text-text">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center justify-between border-b border-elevated/40 px-5">
          <div className="text-sm text-text-secondary">Local-first desktop</div>
          <div>{statusSlot}</div>
        </header>
        <main className="flex-1 overflow-y-auto p-5">{children}</main>
      </div>
    </div>
  );
}
