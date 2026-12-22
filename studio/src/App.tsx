import {
  Activity,
  Cpu,
  Download,
  Film,
  FolderOpen,
  LayoutDashboard,
  Moon,
  Settings,
  Sun,
  Upload,
} from "lucide-react";
import { useState } from "react";
import { AssetsView } from "./components/AssetsView";
import { DashboardView } from "./components/DashboardView";
import { HardwareView } from "./components/HardwareView";
import { ImportView } from "./components/ImportView";
import { JobsView } from "./components/JobsView";
import { ExportView, SettingsView } from "./components/SettingsExportViews";
import { WorkspaceView } from "./components/WorkspaceView";
import { getSessionToken, setSessionToken } from "./lib/api";
import type { NavPage } from "./lib/types";
import { useStudioStore } from "./store/studioStore";

const NAV: Array<{ id: NavPage; label: string; icon: typeof LayoutDashboard }> = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "import", label: "Import", icon: Upload },
  { id: "jobs", label: "Jobs", icon: Activity },
  { id: "workspace", label: "Workspace", icon: Film },
  { id: "assets", label: "Assets", icon: FolderOpen },
  { id: "hardware", label: "Hardware", icon: Cpu },
  { id: "export", label: "Export", icon: Download },
  { id: "settings", label: "Settings", icon: Settings },
];

export default function App() {
  const { page, setPage, theme, toggleTheme } = useStudioStore();
  const [tokenInput, setTokenInput] = useState("");
  const [hasToken, setHasToken] = useState(() => Boolean(getSessionToken()));

  if (!hasToken) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[var(--rf-bg)] p-6">
        <div className="w-full max-w-md rounded-2xl border border-[var(--rf-border)] bg-[var(--rf-surface)] p-6">
          <h1 className="text-xl font-semibold">ReelForge Studio</h1>
          <p className="mt-2 text-sm text-[var(--rf-muted)]">
            Enter the ephemeral session token printed by <code>reelforge studio</code> to connect
            securely to the loopback API.
          </p>
          <form
            className="mt-4 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (tokenInput.trim()) {
                setSessionToken(tokenInput);
                setHasToken(true);
              }
            }}
          >
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Session token"
              className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
            />
            <button
              type="submit"
              className="h-9 w-full rounded-lg bg-[var(--rf-accent)] text-sm font-medium text-white hover:bg-[var(--rf-accent-hover)] cursor-pointer"
            >
              Connect
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-[var(--rf-bg)] text-[var(--rf-text)]">
      <nav
        aria-label="Primary navigation"
        className="flex w-52 shrink-0 flex-col border-r border-[var(--rf-border)] bg-[var(--rf-surface)]"
      >
        <div className="flex h-14 items-center gap-2 border-b border-[var(--rf-border)] px-4">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--rf-accent)] text-xs font-bold text-white">
            RF
          </div>
          <span className="font-semibold tracking-tight">ReelForge</span>
        </div>
        <div className="flex-1 space-y-0.5 p-2">
          {NAV.map(({ id, label, icon: Icon }) => {
            const active = page === id;
            return (
              <button
                key={id}
                onClick={() => setPage(id)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors cursor-pointer ${
                  active
                    ? "bg-[var(--rf-accent-soft)] font-medium text-[var(--rf-accent-hover)]"
                    : "text-[var(--rf-muted)] hover:bg-[var(--rf-hover)] hover:text-[var(--rf-text)]"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {label}
              </button>
            );
          })}
        </div>
        <div className="border-t border-[var(--rf-border)] p-2">
          <button
            onClick={toggleTheme}
            className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs text-[var(--rf-muted)] hover:bg-[var(--rf-hover)] cursor-pointer"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
        </div>
      </nav>

      <div className="min-w-0 flex-1 flex flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-[var(--rf-border)] bg-[var(--rf-surface)] px-5">
          <span className="text-sm font-medium capitalize text-[var(--rf-muted)]">{page}</span>
          <span className="text-[11px] text-[var(--rf-dim)]">
            Local-only · Loopback API · No auto-publish
          </span>
        </header>
        <div className="min-h-0 flex-1 overflow-auto">
          {page === "dashboard" && <DashboardView />}
          {page === "import" && <ImportView />}
          {page === "jobs" && <JobsView />}
          {page === "workspace" && <WorkspaceView />}
          {page === "assets" && <AssetsView />}
          {page === "hardware" && <HardwareView />}
          {page === "export" && <ExportView />}
          {page === "settings" && <SettingsView />}
        </div>
      </div>
    </div>
  );
}
